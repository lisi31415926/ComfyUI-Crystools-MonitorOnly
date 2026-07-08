"""
GPU/CPU monitor history recorder.
Persists per-poll time-series as JSONL with session metadata and auto-retention.
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

from ..core import logger


def _defaultHistoryDir():
    nodeDir = os.path.dirname(os.path.dirname(__file__))
    comfyRoot = os.path.abspath(os.path.join(nodeDir, '..', '..'))
    return os.path.join(comfyRoot, 'user', 'monitor_history')


_HISTORY_DIR = os.environ.get('CRYSTOOLS_HISTORY_DIR', _defaultHistoryDir())
_FLUSH_INTERVAL = int(os.environ.get('CRYSTOOLS_HISTORY_FLUSH', '10'))
_MAX_BUFFER = int(os.environ.get('CRYSTOOLS_HISTORY_BUFFER', '1000'))
_ENABLED = os.environ.get('CRYSTOOLS_HISTORY_ENABLED', '1') != '0'
_RETENTION_SESSIONS = int(os.environ.get('CRYSTOOLS_HISTORY_RETENTION', '30'))
_RETENTION_SIZE_MB = int(os.environ.get('CRYSTOOLS_HISTORY_RETENTION_MB', '512'))

# Session files are named: monitor_YYYYMMDD_HHMMSS.jsonl
_SESSION_FILE_RE = re.compile(r'^monitor_\d{8}_\d{6}\.jsonl$')

# Session marker: written as the first JSON object so readers can distinguish
# sessions from regular data rows without a separate metadata file.
_SESSION_START = '__session_start__'
_SESSION_END = '__session_end__'


def _enforceRetention():
    """Delete oldest session files if count or total size exceeds limits."""
    try:
        files = []
        for name in os.listdir(_HISTORY_DIR):
            if _SESSION_FILE_RE.match(name):
                p = os.path.join(_HISTORY_DIR, name)
                files.append((p, os.path.getmtime(p), os.path.getsize(p)))
        if not files:
            return
        files.sort(key=lambda x: x[1])  # oldest first

        totalSize = sum(f[2] for f in files)

        # Delete oldest until count and size are within limits
        while files and (len(files) > _RETENTION_SESSIONS or totalSize > _RETENTION_SIZE_MB * 1024 * 1024):
            oldest, _, size = files.pop(0)
            try:
                os.remove(oldest)
                totalSize -= size
                logger.info(f'History: auto-deleted {os.path.basename(oldest)} (retention: '
                            f'{_RETENTION_SESSIONS} sessions / {_RETENTION_SIZE_MB} MB)')
            except OSError:
                pass
    except Exception:
        pass  # best-effort, never crash the monitor


class CMonitorHistory:
    """Per-session metric recorder backed by JSONL.

    Each data point is written as one JSON object per line (JSON Lines format).
    Session metadata bookmarks the file with __session_start__ / __session_end__
    records.  Readable by pandas via ``pd.read_json(path, lines=True)``.

    Thread-safe: record() holds a lock only for list-append.  Disk writes
    happen in _flush() via a periodic timer — never in the hot path.
    """

    def __init__(self):
        self._path = None
        self._sessionStart = None
        self._startTime = 0.0
        self._gpuModel = ''
        self._driverVersion = ''
        self._buffer = []
        self._lock = threading.Lock()
        self._flushTimer = None
        self._active = False
        self._rowCount = 0

    # -- public ------------------------------------------------------------

    def start(self, gpuModel='', driverVersion=''):
        """Begin a new recording session.

        Args:
            gpuModel: e.g. 'NVIDIA GeForce RTX 5090 Laptop GPU'
            driverVersion: e.g. 'NVIDIA Driver: 610.62'
        """
        if self._active or not _ENABLED:
            return

        try:
            os.makedirs(_HISTORY_DIR, exist_ok=True)
        except OSError as e:
            logger.error(f'History: cannot create {_HISTORY_DIR}: {e}')
            return

        _enforceRetention()

        now = datetime.now(timezone.utc)
        ts = now.strftime('%Y%m%d_%H%M%S')
        self._path = os.path.join(_HISTORY_DIR, f'monitor_{ts}.jsonl')
        self._sessionStart = now
        self._startTime = time.monotonic()
        self._gpuModel = gpuModel
        self._driverVersion = driverVersion
        self._buffer = []
        self._rowCount = 0
        self._active = True

        # Write session-start marker as first JSON line
        self._writeLine({
            'type': _SESSION_START,
            'ts': now.isoformat(),
            'gpu_model': self._gpuModel,
            'driver_version': self._driverVersion,
        })

        self._flush()
        logger.info(f'History: recording -> {os.path.basename(self._path)}')
        self._scheduleFlush()

    def record(self, data):
        """Append one data point from ``CHardwareInfo.getStatus()``.

        Buffer-only — zero disk I/O in this call.
        """
        if not self._active:
            return

        relTime = time.monotonic() - self._startTime

        gpus = data.get('gpus', [])
        gpu = gpus[0] if gpus else {}

        vramUsed = gpu.get('vram_used', -1)
        vramTotal = gpu.get('vram_total', -1)

        point = {
            't': round(relTime, 1),
            'gpu':   gpu.get('gpu_utilization', -1),
            'gpuc':  gpu.get('gpu_temperature', -1),
            'gpum':  gpu.get('gpu_temperature_memory', -1),
            'gpuh':  gpu.get('gpu_temperature_hotspot', -1),
            'gpup':  round(gpu.get('gpu_power_usage', -1.0), 1),
            'pwr_lim': round(gpu.get('gpu_power_limit', -1.0), 1),
            'vram':  _toMiB(vramUsed),
            'vram_tot': _toMiB(vramTotal),
            'vram_pct': gpu.get('vram_used_percent', -1),
            'fan':   gpu.get('gpu_fan_speed', -1),
            'cpu':   data.get('cpu_utilization', -1),
            'cput':  round(data.get('cpu_temperature', -1.0), 1),
            'ram_pct': data.get('ram_used_percent', -1),
        }

        with self._lock:
            self._buffer.append(point)
            self._rowCount += 1

        if len(self._buffer) >= _MAX_BUFFER:
            self._flush()

    def stop(self):
        """End the session: flush remaining data, write footer, run retention."""
        if not self._active:
            return

        self._active = False
        if self._flushTimer:
            self._flushTimer.cancel()
            self._flushTimer = None
        self._flush()

        if not self._path or not os.path.exists(self._path):
            return

        # Compute summary from file (buffer is already flushed)
        peaks = self._scanPeaks()
        now = datetime.now(timezone.utc)

        footer = {
            'type': _SESSION_END,
            'ts': now.isoformat(),
            'session_start': self._sessionStart.isoformat(),
            'session_end': now.isoformat(),
            'gpu_model': self._gpuModel,
            'driver_version': self._driverVersion,
            'rows': self._rowCount,
            'peak_gpu': peaks['gpu'],
            'peak_vram_mib': peaks['vram'],
            'peak_gpuc': peaks['gpuc'],
            'peak_gpup_w': peaks['gpup'],
        }
        self._writeLine(footer)

        logger.info(
            f'History: session done ({self._rowCount} rows, '
            f'peak gpu={peaks["gpu"]}% vram={peaks["vram"]}MiB '
            f'temp={peaks["gpuc"]}C power={peaks["gpup"]}W) '
            f'-> {os.path.basename(self._path)}'
        )

        _enforceRetention()

    @property
    def active(self):
        return self._active

    # -- internal ----------------------------------------------------------

    def _writeLine(self, obj):
        try:
            with open(self._path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n')
        except OSError as e:
            logger.error(f'History: write error: {e}')

    def _flush(self):
        rows = None
        with self._lock:
            if not self._buffer:
                return
            rows = self._buffer
            self._buffer = []

        payload = ''.join(
            json.dumps(r, ensure_ascii=False, separators=(',', ':')) + '\n'
            for r in rows
        )
        try:
            with open(self._path, 'a', encoding='utf-8') as f:
                f.write(payload)
        except OSError as e:
            logger.error(f'History: flush error: {e}')
            with self._lock:
                self._buffer = rows + self._buffer

    def _scanPeaks(self):
        peaks = {'gpu': -1, 'vram': -1, 'gpuc': -1, 'gpup': -1.0}
        try:
            with open(self._path, 'r', encoding='utf-8') as f:
                for line in f:
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if obj.get('type'):
                        continue  # skip session markers
                    u = obj.get('gpu', -1)
                    v = obj.get('vram', -1)
                    c = obj.get('gpuc', -1)
                    p = obj.get('gpup', -1.0)
                    if u > peaks['gpu']:
                        peaks['gpu'] = u
                    if v > peaks['vram']:
                        peaks['vram'] = v
                    if c > peaks['gpuc']:
                        peaks['gpuc'] = c
                    if p > peaks['gpup']:
                        peaks['gpup'] = p
        except Exception as e:
            logger.error(f'History: peak-scan error: {e}')
        return peaks

    def _scheduleFlush(self):
        if not self._active:
            return

        def _timerCallback():
            self._flush()
            self._scheduleFlush()

        self._flushTimer = threading.Timer(_FLUSH_INTERVAL, _timerCallback)
        self._flushTimer.daemon = True
        self._flushTimer.start()


def _toMiB(v):
    """Convert bytes to MiB, returning -1 on invalid input."""
    if v is None or v < 0:
        return -1
    return int(v / (1024 * 1024))
