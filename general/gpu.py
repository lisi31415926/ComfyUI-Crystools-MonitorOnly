import torch
import comfy.model_management
from ..core import logger
import os
import platform

class CGPUInfo:
    """
    This class is responsible for getting information from GPU (ONLY).
    Error recovery: per-metric fail counters replace permanent-disable booleans.
    After FAIL_DISABLE consecutive errors the metric is suppressed for this session.
    """
    cuda = False
    pynvmlLoaded = False
    cudaAvailable = False
    torchDevice = 'cpu'
    cudaDevice = 'cpu'
    cudaDevicesFound = 0
    switchGPU = True
    switchVRAM = True
    switchTemperature = True
    switchPower = True
    switchFan = True
    gpus = []
    gpusUtilization = []       # per-GPU user toggle
    gpusVRAM = []               # per-GPU user toggle
    gpusTemperature = []        # per-GPU user toggle
    gpusPower = []              # per-GPU user toggle
    gpusFan = []                # per-GPU user toggle
    FAIL_DISABLE = 10           # consecutive failures before suppressing a metric
    pollCount = 0

    def __init__(self):
        # Try to import pynvml for non-Jetson devices
        try:
            import pynvml
            self.pynvml = pynvml
            self.pynvml.nvmlInit()
            self.pynvmlLoaded = True
            logger.info('nvidia-ml-py (NVIDIA) initialized.')
        except ImportError as e:
            logger.error('pynvml is not installed. ' + str(e))
        except Exception as e:
            logger.error('Could not init pynvml (NVIDIA). ' + str(e))

        self.anygpuLoaded = self.pynvmlLoaded

        try:
            self.torchDevice = comfy.model_management.get_torch_device_name(comfy.model_management.get_torch_device())
        except Exception as e:
            logger.error('Could not pick default device. ' + str(e))

        if self.pynvmlLoaded and not self.deviceGetCount():
            logger.warning('No GPU detected, disabling GPU monitoring.')
            self.anygpuLoaded = False
            self.pynvmlLoaded = False

        # Cache device handles - they are stable for the driver lifetime
        self.gpuHandles = []

        # Per-GPU per-metric fail counters for error recovery
        self.gpuFail = {}  # populated after cudaDevicesFound is known

        if self.anygpuLoaded:
            if self.deviceGetCount() > 0:
                self.cudaDevicesFound = self.deviceGetCount()

                for deviceIndex in range(self.cudaDevicesFound):
                    deviceHandle = self.deviceGetHandleByIndex(deviceIndex)
                    self.gpuHandles.append(deviceHandle)

                    gpuName = self.deviceGetName(deviceHandle, deviceIndex)

                    self.gpus.append({
                        'index': deviceIndex,
                        'name': gpuName,
                    })

                    # Same index as gpus, with default values
                    self.gpusUtilization.append(True)
                    self.gpusVRAM.append(True)
                    self.gpusTemperature.append(True)
                    self.gpusPower.append(True)
                    self.gpusFan.append(True)

                self.cuda = True
            else:
                logger.warning('No GPU with CUDA detected.')
        else:
            logger.warning('No GPU monitoring libraries available.')

        self.cudaDevice = 'cpu' if self.torchDevice == 'cpu' else 'cuda'
        self.cudaAvailable = torch.cuda.is_available()

        # Initialise per-metric fail counters per GPU
        for i in range(self.cudaDevicesFound):
            self.gpuFail[i] = {
                'utilization': 0,
                'vram': 0,
                'temperature': 0,
                'power': 0,
                'fan': 0,
            }

        if self.cuda and self.cudaAvailable and self.torchDevice == 'cpu':
            logger.warning('CUDA is available, but torch is using CPU.')

    def getInfo(self):
        logger.debug('Getting GPUs info...')
        return self.gpus

    def _canQuery(self, idx, metric, userToggle):
        """True if user wants this metric AND fail count is below threshold."""
        return userToggle and self.gpuFail[idx][metric] < self.FAIL_DISABLE

    def _recordFail(self, idx, metric):
        self.gpuFail[idx][metric] += 1

    def _recordOK(self, idx, metric):
        self.gpuFail[idx][metric] = 0

    def getStatus(self):
        gpus = []
        self.pollCount += 1

        if self.cudaDevice == 'cpu':
            gpus.append({
                'gpu_utilization': -1,
                'gpu_temperature': -1,
                'gpu_temperature_memory': -1,
                'gpu_temperature_hotspot': -1,
                'gpu_power_usage': -1.0,
                'gpu_power_limit': -1.0,
                'gpu_power_percent': -1.0,
                'gpu_fan_speed': -1,
                'vram_total': -1,
                'vram_used': -1,
                'vram_used_percent': -1,
                'thermal_throttle': -1,
                'thermal_shutdown': -1,
                'thermal_gpu_max': -1,
            })
            return {
                'device_type': 'cpu',
                'gpus': gpus,
            }

        if self.anygpuLoaded and self.cuda and self.cudaAvailable:
            for deviceIndex in range(self.cudaDevicesFound):
                gpuUtilization = -1
                vramPercent = -1
                vramUsed = -1
                vramTotal = -1
                gpuTemperature = -1
                gpuTemperatureMemory = -1
                gpuTemperatureHotspot = -1
                gpuPowerUsage = -1.0
                gpuPowerLimit = -1.0
                gpuPowerPercent = -1.0
                gpuFanSpeed = -1

                deviceHandle = self.gpuHandles[deviceIndex]

                # Thermal thresholds from NVML (driver-reported limits)
                thresholds = self.deviceGetTemperatureThresholds(deviceHandle)

                # GPU Utilization
                if self._canQuery(deviceIndex, 'utilization', self.switchGPU and self.gpusUtilization[deviceIndex]):
                    try:
                        gpuUtilization = self.deviceGetUtilizationRates(deviceHandle)
                        self._recordOK(deviceIndex, 'utilization')
                    except Exception as e:
                        logger.error('Could not get GPU utilization. ' + str(e))
                        self._recordFail(deviceIndex, 'utilization')

                # VRAM
                if self._canQuery(deviceIndex, 'vram', self.switchVRAM and self.gpusVRAM[deviceIndex]):
                    try:
                        memory = self.deviceGetMemoryInfo(deviceHandle)
                        vramUsed = memory['used']
                        vramTotal = memory['total']
                        if vramTotal and vramTotal != 0:
                            vramPercent = round(vramUsed / vramTotal * 100, 1)
                        self._recordOK(deviceIndex, 'vram')
                    except Exception as e:
                        logger.error('Could not get GPU memory info. ' + str(e))
                        self._recordFail(deviceIndex, 'vram')

                # Temperature (multi-sensor: core edge + memory junction + hotspot)
                if self._canQuery(deviceIndex, 'temperature', self.switchTemperature and self.gpusTemperature[deviceIndex]):
                    try:
                        temps = self.deviceGetTemperatures(deviceHandle)
                        gpuTemperature = temps['gpu_core']
                        gpuTemperatureMemory = temps['gpu_memory']
                        gpuTemperatureHotspot = temps['gpu_hotspot']
                        self._recordOK(deviceIndex, 'temperature')
                    except Exception as e:
                        logger.error('Could not get GPU temperature. ' + str(e))
                        self._recordFail(deviceIndex, 'temperature')

                # Power
                if self._canQuery(deviceIndex, 'power', self.switchPower and self.gpusPower[deviceIndex]):
                    try:
                        gpuPowerUsage = self.deviceGetPowerUsage(deviceHandle)
                        gpuPowerLimit = self.deviceGetPowerLimit(deviceHandle)
                        if gpuPowerUsage > 0 and gpuPowerLimit > 0:
                            gpuPowerPercent = gpuPowerUsage / gpuPowerLimit * 100.0
                        self._recordOK(deviceIndex, 'power')
                    except Exception as e:
                        logger.error('Could not get GPU power. ' + str(e))
                        self._recordFail(deviceIndex, 'power')

                # Fan speed
                if self._canQuery(deviceIndex, 'fan', self.switchFan and self.gpusFan[deviceIndex]):
                    try:
                        gpuFanSpeed = self.deviceGetFanSpeed(deviceHandle)
                        self._recordOK(deviceIndex, 'fan')
                    except Exception as e:
                        logger.error('Could not get GPU fan speed. ' + str(e))
                        self._recordFail(deviceIndex, 'fan')

                gpus.append({
                    'gpu_utilization': gpuUtilization,
                    'gpu_temperature': gpuTemperature,
                    'gpu_temperature_memory': gpuTemperatureMemory,
                    'gpu_temperature_hotspot': gpuTemperatureHotspot,
                    'gpu_power_usage': gpuPowerUsage,
                    'gpu_power_limit': gpuPowerLimit,
                    'gpu_power_percent': gpuPowerPercent,
                    'gpu_fan_speed': gpuFanSpeed,
                    'vram_total': vramTotal,
                    'vram_used': vramUsed,
                    'vram_used_percent': vramPercent,
                    'thermal_throttle': thresholds['slowdown'],
                    'thermal_shutdown': thresholds['shutdown'],
                    'thermal_gpu_max': thresholds['gpu_max'],
                })

        return {
            'device_type': self.cudaDevice,
            'gpus': gpus,
        }

    def deviceGetCount(self):
        if self.pynvmlLoaded:
            return self.pynvml.nvmlDeviceGetCount()
        else:
            return 0

    def deviceGetHandleByIndex(self, index):
        if self.pynvmlLoaded:
            return self.pynvml.nvmlDeviceGetHandleByIndex(index)
        else:
            return 0

    def deviceGetName(self, deviceHandle, deviceIndex):
        if self.pynvmlLoaded:
            gpuName = 'Unknown GPU'

            try:
                gpuName = self.pynvml.nvmlDeviceGetName(deviceHandle)
                try:
                    gpuName = gpuName.decode('utf-8', errors='ignore')
                except AttributeError:
                    pass

            except UnicodeDecodeError as e:
                gpuName = 'Unknown GPU (decoding error)'
                logger.error(f"UnicodeDecodeError: {e}")

            return gpuName
        else:
            return ''

    def systemGetDriverVersion(self):
        if self.pynvmlLoaded:
            return f'NVIDIA Driver: {self.pynvml.nvmlSystemGetDriverVersion()}'
        else:
            return 'Driver unknown'

    @property
    def driverVersion(self):
        """Human-readable driver string for metadata/logging."""
        return self.systemGetDriverVersion()

    def deviceGetUtilizationRates(self, deviceHandle):
        if self.pynvmlLoaded:
            return self.pynvml.nvmlDeviceGetUtilizationRates(deviceHandle).gpu
        else:
            return 0

    def deviceGetMemoryInfo(self, deviceHandle):
        if self.pynvmlLoaded:
            mem = self.pynvml.nvmlDeviceGetMemoryInfo(deviceHandle)
            return {'total': mem.total, 'used': mem.used}
        else:
            return {'total': 1, 'used': 1}

    def deviceGetTemperatures(self, deviceHandle):
        """Return all available GPU thermal sensors.
        Sensor index 0 = core edge (always present on NVIDIA).
        Sensor index 1 = memory junction (Ampere+, e.g. RTX 30/40/50 series).
        Sensor index 2 = hotspot (Ada Lovelace+, e.g. RTX 40/50 series).
        Unavailable sensors remain -1.
        """
        result = {'gpu_core': -1, 'gpu_memory': -1, 'gpu_hotspot': -1}
        if not self.pynvmlLoaded:
            return result
        sensor_map = {0: 'gpu_core', 1: 'gpu_memory', 2: 'gpu_hotspot'}
        for idx, key in sensor_map.items():
            try:
                result[key] = self.pynvml.nvmlDeviceGetTemperature(deviceHandle, idx)
            except Exception:
                pass
        return result

    def deviceGetTemperature(self, deviceHandle):
        """Legacy: single core-edge sensor. Kept for backward compat."""
        temps = self.deviceGetTemperatures(deviceHandle)
        return temps['gpu_core']

    def deviceGetPowerUsage(self, deviceHandle):
        """Current power draw in watts. Returns -1 on failure."""
        if self.pynvmlLoaded:
            try:
                return self.pynvml.nvmlDeviceGetPowerUsage(deviceHandle) / 1000.0
            except Exception:
                return -1.0
        return -1.0

    def deviceGetPowerLimit(self, deviceHandle):
        """Power limit in watts. Fallback chain:
        1. nvmlDeviceGetPowerManagementLimit (driver limit, may change via OC tools)
        2. nvmlDeviceGetEnforcedPowerLimit (actual TGP, works on laptop GPUs)
        3. nvmlDeviceGetPowerManagementDefaultLimit (base power, least useful)
        """
        if self.pynvmlLoaded:
            try:
                return self.pynvml.nvmlDeviceGetPowerManagementLimit(deviceHandle) / 1000.0
            except Exception:
                pass
            try:
                return self.pynvml.nvmlDeviceGetEnforcedPowerLimit(deviceHandle) / 1000.0
            except Exception:
                pass
            try:
                return self.pynvml.nvmlDeviceGetPowerManagementDefaultLimit(deviceHandle) / 1000.0
            except Exception:
                return -1.0
        return -1.0

    def deviceGetFanSpeed(self, deviceHandle):
        """Fan speed in percent (0-100). Returns -1 on failure
        or if the GPU has no fan (water-cooled / passive)."""
        if self.pynvmlLoaded:
            try:
                return self.pynvml.nvmlDeviceGetFanSpeed(deviceHandle)
            except Exception:
                return -1
        return -1

    def deviceGetTemperatureThresholds(self, deviceHandle):
        """Return NVML thermal limits in C. Unavailable thresholds = -1.
        slowdown  = throttling begins (NVML_TEMPERATURE_THRESHOLD_SLOWDOWN).
        shutdown  = GPU powers off (NVML_TEMPERATURE_THRESHOLD_SHUTDOWN).
        gpu_max   = maximum safe operating temperature (NVML_TEMPERATURE_THRESHOLD_GPU_MAX).
                    On laptop GPUs this is lower than slowdown and is the best alert threshold.
        mem_max   = memory junction limit (NVML_TEMPERATURE_THRESHOLD_MEM_MAX).
        """
        result = {'slowdown': -1, 'shutdown': -1, 'gpu_max': -1, 'mem_max': -1}
        if not self.pynvmlLoaded:
            return result
        threshold_map = {
            'slowdown': getattr(self.pynvml, 'NVML_TEMPERATURE_THRESHOLD_SLOWDOWN', 1),
            'shutdown': getattr(self.pynvml, 'NVML_TEMPERATURE_THRESHOLD_SHUTDOWN', 0),
            'gpu_max':  getattr(self.pynvml, 'NVML_TEMPERATURE_THRESHOLD_GPU_MAX', 3),
        }
        for key, threshType in threshold_map.items():
            try:
                val = self.pynvml.nvmlDeviceGetTemperatureThreshold(
                    deviceHandle, threshType)
                if val > 0:
                    result[key] = val
            except Exception:
                pass
        return result

    def close(self):
        pass