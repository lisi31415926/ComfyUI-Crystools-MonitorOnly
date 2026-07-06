"""
Admin-elevated LHM sensor proxy for Windows (file-based IPC).

Problem: LHM needs admin to read CPU/motherboard/storage temperatures.
Solution: spawn an elevated subprocess that writes sensor JSON to a
temp file. Parent reads the file each poll cycle. One UAC prompt per
ComfyUI session.

Flow:
  Parent: write worker script → Start-Process -Verb RunAs (NO -Wait)
          → poll for output file → read on each getStatus() cycle
  Worker: init LHM → loop { read sensors → write JSON to file → sleep 1s }

The worker self-terminates when the output file is deleted by the parent.
"""
import json
import os
import random
import subprocess
import sys
import threading
import time
from glob import glob
from ..core import logger

# Worker script template. {output_file} and {node_dir} are filled at runtime.
_WORKER_TEMPLATE = r'''
import json, os, sys, time, ctypes

OUTPUT = r"{output_file}"
NODE_DIR = r"{node_dir}"
LIBS_DIR = os.path.join(NODE_DIR, "libs")
DLL = os.path.join(LIBS_DIR, "LibreHardwareMonitorLib.dll")

# Start-Process -Verb RunAs defaults cwd to C:\Windows\System32.
# LHM dependency DLLs are in LIBS_DIR — must set cwd so .NET can find them.
os.chdir(LIBS_DIR)

# Signal to parent: "I started successfully"
with open(OUTPUT, "w") as f:
    f.write("starting\n")

# Confirm admin elevation
is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
if not is_admin:
    with open(OUTPUT, "w") as f:
        json.dump({"error": "no_admin", "has_admin": False}, f)
    sys.exit(1)

try:
    import clr
    clr.AddReference(DLL)
    from LibreHardwareMonitor.Hardware import Computer

    c = Computer()
    c.IsCpuEnabled = True
    c.IsGpuEnabled = False
    c.IsMotherboardEnabled = True
    c.IsStorageEnabled = True
    c.Open()

    while True:
        if not os.path.exists(OUTPUT):
            break  # parent deleted the file → exit
        result = {{"has_admin": True}}
        for hw in c.Hardware:
            hw.Update()
            hwKey = f"{{hw.HardwareType}}.{{hw.Name}}"
            sensors = {{}}
            for s in hw.Sensors:
                sType = str(s.SensorType)
                if sType not in sensors:
                    sensors[sType] = {{}}
                v = s.Value
                sensors[sType][s.Name] = float(v) if v is not None else None
            if sensors:
                result[hwKey] = sensors
        try:
            with open(OUTPUT, "w") as f:
                json.dump(result, f)
        except Exception:
            pass
        time.sleep(1)

    c.Close()
except Exception as e:
    with open(OUTPUT, "w") as f:
        json.dump({{"error": str(e), "has_admin": is_admin}}, f)
'''


class LhmAdminProxy:
    """Auto-elevating LHM sensor reader. Spawns an admin worker that writes
    sensor JSON to a temp file. Parent reads the file each cycle.

    Usage:
      proxy = LhmAdminProxy(nodeDir)
      if proxy.start():       # triggers UAC once
          data = proxy.read() # returns parsed JSON or {}
      proxy.stop()
    """

    def __init__(self, nodeDir=None):
        if nodeDir is None:
            nodeDir = os.path.dirname(os.path.dirname(__file__))
        self._nodeDir = nodeDir
        # Use libs/ under the node directory — accessible from both admin and
        # non-admin contexts (avoids the %TEMP% mismatch between user profiles).
        self._outputFile = os.path.join(nodeDir, "libs", f"_lhm_sensors_{os.getpid()}.json")
        self._scriptPath = os.path.join(nodeDir, "libs", "_lhm_worker.py")
        self._started = False
        self._available = False
        self._lock = threading.Lock()
        self._lastError = None

    def start(self):
        """Spawn elevated worker. Returns True when connected.
        Shows UAC prompt once. Non-blocking — worker runs in background.
        """
        if self._started:
            return self._available

        self._started = True

        # Remove stale output files from previous runs
        try:
            os.remove(self._outputFile)
        except OSError:
            pass
        for f in glob(os.path.join(self._nodeDir, "libs", "_lhm_sensors_*.json")):
            try:
                os.remove(f)
            except OSError:
                pass

        # Write worker script
        os.makedirs(os.path.dirname(self._scriptPath), exist_ok=True)
        workerCode = _WORKER_TEMPLATE.format(
            output_file=self._outputFile,
            node_dir=self._nodeDir,
        )
        with open(self._scriptPath, "w", encoding="utf-8") as f:
            f.write(workerCode)

        pythonExe = sys.executable
        try:
            # NO -Wait — the worker is a persistent loop
            subprocess.Popen(
                [
                    "powershell", "-Command",
                    f'Start-Process -FilePath "{pythonExe}"'
                    f' -ArgumentList "{self._scriptPath}"'
                    f' -Verb RunAs -WindowStyle Hidden'
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            logger.error(f"LhmAdminProxy: Start-Process failed: {e}")
            self._lastError = str(e)
            return False

        # Poll for output file (worker writes "starting" immediately, then JSON)
        for _ in range(40):  # up to 20 seconds
            time.sleep(0.5)
            try:
                with open(self._outputFile, "r") as f:
                    content = f.read().strip()
                if content == "starting":
                    continue  # worker is still initializing LHM
                data = json.loads(content)
                if data.get("has_admin") and "error" not in data:
                    self._available = True
                    logger.info("LhmAdminProxy: elevated sensor worker connected")
                    return True
                elif "error" in data:
                    logger.warning(f"LhmAdminProxy worker error: {data['error']}")
                    self._lastError = data["error"]
                    return False
            except (FileNotFoundError, json.JSONDecodeError):
                continue
            except Exception:
                continue

        logger.warning("LhmAdminProxy: worker did not start within 20s (UAC declined or timeout)")
        self._lastError = "timeout"
        return False

    def read(self):
        """Read latest sensor JSON from the worker output file.
        Returns parsed dict or {} on failure.
        """
        if not self._available:
            return {}
        with self._lock:
            try:
                with open(self._outputFile, "r") as f:
                    return json.loads(f.read())
            except (FileNotFoundError, json.JSONDecodeError):
                return {}
            except Exception as e:
                logger.error(f"LhmAdminProxy read error: {e}")
                return {}

    def stop(self):
        """Delete output file → worker self-terminates on next loop iteration."""
        self._available = False
        self._started = False
        try:
            os.remove(self._outputFile)
        except OSError:
            pass
        try:
            os.remove(self._scriptPath)
        except OSError:
            pass

    @property
    def available(self):
        return self._available
