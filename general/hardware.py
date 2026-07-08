import platform
import re
import psutil
from .gpu import CGPUInfo
from .hdd import getDrivesInfo

from ..core import logger


def _alertStatus(value, warnThreshold, critThreshold):
    """Return 'na' (not available), 'ok', 'warn', or 'crit' based on thresholds.
    value < 0 means sensor unavailable → 'na'.
    """
    if value < 0 or warnThreshold < 0:
        return 'na'
    if value >= critThreshold:
        return 'crit'
    if value >= warnThreshold:
        return 'warn'
    return 'ok'


# Lazy-init for Windows sensors.
# Priority chain: in-process LHM (if admin) → admin proxy subprocess → in-process (no admin, degraded) → None
_sensorsWin = None
_lhmFailed = False
_lhmProxyStarted = False     # only try admin proxy once per session
_lhmLoggedAdmin = False


class _LhmProxyWrapper:
    """Wraps LhmAdminProxy JSON output to match CWindowsSensors API."""

    def __init__(self, proxy):
        self._proxy = proxy

    def getCpuTemperature(self):
        d = self._proxy.read()
        for hwKey, sensors in d.items():
            if hwKey.startswith('Cpu'):
                temps = sensors.get('Temperature', {})
                pkg = temps.get('CPU Package')
                if pkg is not None:
                    return float(pkg)
                coreVals = [float(v) for k, v in temps.items()
                            if 'core' in k.lower() and v is not None]
                if coreVals:
                    return max(coreVals)
        return -1.0

    def getCpuPower(self):
        d = self._proxy.read()
        for hwKey, sensors in d.items():
            if hwKey.startswith('Cpu'):
                pwr = sensors.get('Power', {})
                pkg = pwr.get('CPU Package')
                if pkg is not None:
                    return float(pkg)
        return -1.0

    def getVrmTemperatures(self):
        d = self._proxy.read()
        result = {}
        for hwKey, sensors in d.items():
            if hwKey.startswith('Motherboard'):
                for sName, val in sensors.get('Temperature', {}).items():
                    if val is not None and float(val) > 0:
                        result[sName] = float(val)
        return result

    def getStorageTemperatures(self):
        d = self._proxy.read()
        result = {}
        for hwKey, sensors in d.items():
            if hwKey.startswith('Storage'):
                temps = sensors.get('Temperature', {})
                for sName, val in temps.items():
                    if val is not None and 'composite' in sName.lower():
                        result[hwKey.split('.', 1)[1]] = float(val)
                        break
                else:
                    maxT = -1.0
                    for sName, val in temps.items():
                        if val is not None:
                            maxT = max(maxT, float(val))
                    if maxT >= 0:
                        result[hwKey.split('.', 1)[1]] = maxT
        return result

    @property
    def available(self):
        return self._proxy.available

    @property
    def hasAdmin(self):
        return True  # proxy always runs elevated


def _tryAdminProxy():
    """Attempt to spawn an elevated LHM worker subprocess. Returns wrapper or None."""
    global _lhmProxyStarted
    if _lhmProxyStarted:
        return None
    _lhmProxyStarted = True
    try:
        from .lhm_admin_proxy import LhmAdminProxy
        proxy = LhmAdminProxy()
        logger.info('LHM: attempting admin-elevated sensor worker (UAC prompt may appear)...')
        if proxy.start():
            logger.info('LHM: admin proxy connected — CPU/SSD temperatures available.')
            return _LhmProxyWrapper(proxy)
        else:
            logger.warning('LHM: admin proxy failed (UAC declined or timeout). '
                           'Run ComfyUI as Administrator for full sensor data.')
    except ImportError:
        logger.warning('LHM: admin proxy unavailable (pythonnet not installed).')
    except Exception as e:
        logger.warning(f'LHM: admin proxy error: {e}')
    return None


def _getLhmSensors():
    global _sensorsWin, _lhmFailed, _lhmLoggedAdmin
    if _sensorsWin is None and not _lhmFailed and platform.system() == 'Windows':
        # Step 1: try in-process LHM
        try:
            from .sensors_windows import CWindowsSensors
            _sensorsWin = CWindowsSensors()
            if not _sensorsWin.available:
                logger.warning('LHM init failed: ' + str(_sensorsWin._initError if _sensorsWin._initError else 'unknown'))
                _lhmFailed = True
                _sensorsWin = None
        except ImportError as e:
            logger.warning('pythonnet not available, Windows extra sensors disabled: ' + str(e))
            _lhmFailed = True
            _sensorsWin = None
        except Exception as e:
            logger.warning('LHM init failed: ' + str(e))
            _lhmFailed = True
            _sensorsWin = None

        if _sensorsWin is not None:
            # Step 2: check if we have admin (CPU temps are readable)
            testTemp = _sensorsWin.getCpuTemperature()
            if testTemp > 0:
                logger.info('LHM: in-process with admin — full sensor data available.')
                return _sensorsWin

            # Step 3: no admin — try auto-elevation proxy
            if not _lhmLoggedAdmin:
                logger.warning('LHM: No admin rights — CPU/SSD temperatures unavailable in-process.')
                _lhmLoggedAdmin = True

            proxyWrapper = _tryAdminProxy()
            if proxyWrapper is not None:
                _sensorsWin = proxyWrapper
                return _sensorsWin

            # Step 4: use in-process (GPU data still works, CPU/SSD = -1)
            logger.info('LHM: using in-process degraded mode (GPU only via NVML).')
    return _sensorsWin


class CHardwareInfo:
    """
    This is only class to get information from hardware.
    Specially for share it to other software.
    """
    switchCPU = False
    switchHDD = False
    switchRAM = False
    switchMultiDisk = False
    switchCpuTemp = False
    switchVRM = False
    whichHDD = '/'
    _disk_cache = {}
    _DISK_CACHE_TTL = 30  # seconds — disk usage changes slowly, no need to poll every second

    @property
    def switchGPU(self):
        return self.GPUInfo.switchGPU
    @switchGPU.setter
    def switchGPU(self, value):
        self.GPUInfo.switchGPU = value

    @property
    def switchVRAM(self):
        return self.GPUInfo.switchVRAM
    @switchVRAM.setter
    def switchVRAM(self, value):
        self.GPUInfo.switchVRAM = value

    @property
    def switchPower(self):
        return self.GPUInfo.switchPower
    @switchPower.setter
    def switchPower(self, value):
        self.GPUInfo.switchPower = value

    @property
    def switchFan(self):
        return self.GPUInfo.switchFan
    @switchFan.setter
    def switchFan(self, value):
        self.GPUInfo.switchFan = value

    def __init__(self, switchCPU=False, switchGPU=False, switchHDD=False, switchRAM=False, switchVRAM=False,
                 switchPower=False, switchFan=False, switchMultiDisk=False,
                 switchCpuTemp=False, switchVRM=False):
        self.switchCPU = switchCPU
        self.switchHDD = switchHDD
        self.switchRAM = switchRAM
        self.switchMultiDisk = switchMultiDisk
        self.switchCpuTemp = switchCpuTemp
        self.switchVRM = switchVRM

        self.GPUInfo = CGPUInfo()
        self.switchGPU = switchGPU
        self.switchVRAM = switchVRAM
        self.switchPower = switchPower
        self.switchFan = switchFan

        # Auto-detect default disk path for current OS
        if self.whichHDD == '/':
            if platform.system() == 'Windows':
                self.whichHDD = 'C:\\'
                logger.info(f'Windows detected, default disk path set to {self.whichHDD}')

        # Establish psutil cpu_percent baseline (first call returns 0.0)
        if self.switchCPU:
            psutil.cpu_percent()

    def _cachedDiskUsage(self, path):
        """psutil.disk_usage with 30s TTL — avoids per-second I/O on HDD/NAS."""
        import time
        now = time.monotonic()
        entry = self._disk_cache.get(path)
        if entry and now - entry['ts'] < self._DISK_CACHE_TTL:
            return entry['data']
        try:
            usage = psutil.disk_usage(path)
        except Exception:
            usage = None
        self._disk_cache[path] = {'ts': now, 'data': usage}
        return usage

    def getHDDsInfo(self):
        return getDrivesInfo()

    def getGPUInfo(self):
        return self.GPUInfo.getInfo()

    def getStatus(self):
        cpu = -1
        ramTotal = -1
        ramUsed = -1
        ramUsedPercent = -1
        hddTotal = -1
        hddUsed = -1
        hddUsedPercent = -1
        disks = []

        if self.switchCPU:
            cpu = psutil.cpu_percent()

        if self.switchRAM:
            ram = psutil.virtual_memory()
            ramTotal = ram.total
            ramUsed = ram.used
            ramUsedPercent = ram.percent

        if self.switchHDD:
            hdd = self._cachedDiskUsage(self.whichHDD)
            if hdd is not None:
                hddTotal = hdd.total
                hddUsed = hdd.used
                hddUsedPercent = hdd.percent
            else:
                hddTotal = -1
                hddUsed = -1
                hddUsedPercent = -1

        if self.switchMultiDisk:
            for partition in psutil.disk_partitions():
                usage = self._cachedDiskUsage(partition.mountpoint)
                if usage is not None:
                    disks.append({
                        'mountpoint': partition.mountpoint,
                        'total': usage.total,
                        'used': usage.used,
                        'used_percent': usage.percent,
                    })
                else:
                    disks.append({
                        'mountpoint': partition.mountpoint,
                        'total': -1,
                        'used': -1,
                        'used_percent': -1,
                    })

        # Windows LHM sensors: CPU temperature, VRM temperature, SSD temperature
        cpuTemperature = -1.0
        cpuPower = -1.0
        vrmTemperatures = {}
        storage = []
        lhmAvailable = False

        if platform.system() == 'Windows':
            lhm = _getLhmSensors()
            if lhm is not None:
                lhmAvailable = True
                if self.switchCpuTemp:
                    cpuTemperature = lhm.getCpuTemperature()
                    cpuPower = lhm.getCpuPower()
                if self.switchVRM:
                    vrmTemperatures = lhm.getVrmTemperatures()
                # Storage temps: keep as separate list (LHM names drives by model, not mountpoint)
                rawTemps = lhm.getStorageTemperatures()
                for driveName, temp in rawTemps.items():
                    storage.append({
                        'name': driveName,
                        'temperature': temp,
                    })

        getStatus = self.GPUInfo.getStatus()

        # -- Alert computation --------------------------------------------------
        # Thresholds: warn = yellow bar, crit = red pulsating bar.
        # NVML slowdown/shutdown thresholds used for GPU core where available.
        # GDDR7 spec for memory, industry norms for CPU/SSD.
        alerts = []

        for gpu in getStatus['gpus']:
            gpuAlerts = {}

            # GPU core temperature — prefer GPU_MAX (max safe operating temp) over
            # SLOWDOWN (throttling start). On this RTX 5090 Laptop: GPU_MAX=89C, SLOWDOWN=100C.
            gpuMax = gpu.get('thermal_gpu_max', -1)
            nvSlowdown = gpu.get('thermal_throttle', -1)
            if gpuMax > 0:
                coreCrit = gpuMax                   # 89C on this GPU — driver-reported max safe
                coreWarn = coreCrit - 10            # 79C — early warning for laptop cooling
            elif nvSlowdown > 0:
                coreCrit = min(nvSlowdown, 95)
                coreWarn = coreCrit - 10
            else:
                coreWarn, coreCrit = 85, 95

            coreAlert = _alertStatus(gpu['gpu_temperature'], coreWarn, coreCrit)
            # GDDR7 spec: throttle at ~95C, sensor 3 on this GPU = 89C potential mem limit
            memAlert = _alertStatus(gpu['gpu_temperature_memory'], 88, 93)
            hotspotAlert = _alertStatus(gpu['gpu_temperature_hotspot'], 85, 90)

            # Temp bar shows max(core, memory, hotspot) → alert is worst-case
            def _worst(a, b):
                order = {'na': 0, 'ok': 1, 'warn': 2, 'crit': 3}
                return a if order.get(a, 0) >= order.get(b, 0) else b
            combinedTempAlert = _worst(_worst(coreAlert, memAlert), hotspotAlert)

            gpuAlerts['gpu_temperature'] = {
                'status': combinedTempAlert,
                'value': max(gpu['gpu_temperature'],
                             gpu['gpu_temperature_memory'],
                             gpu['gpu_temperature_hotspot']),
                'warn': coreWarn, 'crit': coreCrit,
            }

            # GPU memory junction temp — GDDR7, NVML sensor 3 on this GPU = 89C
            gpuAlerts['gpu_memory_temp'] = {
                'status': memAlert,
                'value': gpu['gpu_temperature_memory'], 'warn': 88, 'crit': 93,
            }

            # GPU hotspot
            gpuAlerts['gpu_hotspot'] = {
                'status': hotspotAlert,
                'value': gpu['gpu_temperature_hotspot'], 'warn': 85, 'crit': 90,
            }

            # GPU power — warn at 90% of limit, crit at 98%
            gpuAlerts['gpu_power'] = {
                'status': _alertStatus(gpu['gpu_power_percent'], 90, 98),
                'value': gpu['gpu_power_percent'], 'warn': 90, 'crit': 98,
            }

            # VRAM usage — warn at 90%, crit at 98%
            gpuAlerts['gpu_vram'] = {
                'status': _alertStatus(gpu['vram_used_percent'], 90, 98),
                'value': gpu['vram_used_percent'], 'warn': 90, 'crit': 98,
            }

            # Fan — warn if 0 while GPU is under load (fan failure)
            if gpu['gpu_utilization'] > 30 and gpu['gpu_fan_speed'] <= 0:
                gpuAlerts['gpu_fan'] = {'status': 'warn', 'value': gpu['gpu_fan_speed'],
                                         'warn': 1, 'crit': 0}
            else:
                gpuAlerts['gpu_fan'] = {'status': 'ok', 'value': gpu['gpu_fan_speed'],
                                         'warn': -1, 'crit': -1}

            alerts.append(gpuAlerts)

        # CPU temperature alert
        cpuAlert = {'status': _alertStatus(cpuTemperature, 85, 95),
                     'value': cpuTemperature, 'warn': 85, 'crit': 95}

        # SSD temperature alerts
        ssdAlerts = []
        for s in storage:
            ssdAlerts.append({
                'name': s['name'],
                'status': _alertStatus(s['temperature'], 65, 70),
                'value': s['temperature'], 'warn': 65, 'crit': 70,
            })

        return {
            'cpu_utilization': cpu,
            'cpu_temperature': cpuTemperature,
            'cpu_power': cpuPower,
            'vrm_temperatures': vrmTemperatures,
            'ram_total': ramTotal,
            'ram_used': ramUsed,
            'ram_used_percent': ramUsedPercent,
            'hdd_total': hddTotal,
            'hdd_used': hddUsed,
            'hdd_used_percent': hddUsedPercent,
            'disks': disks,
            'storage': storage,
            'device_type': getStatus['device_type'],
            'gpus': getStatus['gpus'],
            'alerts': alerts,
            'cpu_alert': cpuAlert,
            'ssd_alerts': ssdAlerts,
            'lhm_available': lhmAvailable,
            'sources': {
                'cpu_utilization': 'psutil',
                'cpu_temperature': 'LHM' if lhmAvailable else 'none',
                'cpu_power': 'LHM' if lhmAvailable else 'none',
                'gpu': 'NVML' if getStatus['device_type'] == 'cuda' else 'none',
                'vrm': 'LHM' if lhmAvailable else 'none',
                'storage_temp': 'LHM' if lhmAvailable else 'none',
                'ram': 'psutil',
                'disk': 'psutil',
            },
        }
