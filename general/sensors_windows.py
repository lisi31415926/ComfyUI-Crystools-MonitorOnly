"""
Windows hardware sensors via LibreHardwareMonitorLib.dll.
Requires: pip install pythonnet, LibreHardwareMonitorLib.dll in libs/

Key limitation: CPU temperature / motherboard / VRM sensors require
Administrator privileges (Ring0 MSR access). Without admin, these
return None. GPU sensors (NVML-based) work without elevation.

VRM discovery for laptops (OEM boards):
  Sensor names on OEM motherboards (Quanta, Compal, etc.) do NOT
  contain "VRM". They appear as TMPIN0, TMPIN1, System, Mainboard,
  Auxiliary, etc. To identify the VRM:
    1. Print all motherboard temperature sensors during idle
    2. Run a GPU-heavy workload
    3. The sensor that spikes to 75-85C is the VRM
    4. Map the discovered name in VRM_SENSOR_NAMES below
"""
import os

# Known VRM / motherboard temperature sensor name patterns.
# Laptops (HP Omen / Shadow Elf, Lenovo Legion, ASUS ROG, etc.)
# use OEM EC sensor names. Add discovered names here after calibration.
VRM_SENSOR_NAMES = [
    'vrm', 'vcore', 'voltage regulator',
    'tmpin0', 'tmpin1', 'tmpin2', 'tmpin3',
    'system', 'mainboard', 'motherboard',
    'auxiliary', 'aux', 'pch', 'chipset',
    'cpu vrm', 'mos', 'mosfet',
]


class CWindowsSensors:
    """LHM-based sensor reader — CPU temp/power, VRM, SSD temps."""

    def __init__(self):
        self._computer = None
        self._loaded = False
        self._hasAdmin = False
        self._initError = None

        # Probe admin rights: try to access a protected registry key
        try:
            import ctypes
            self._hasAdmin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            self._hasAdmin = False

        try:
            import clr  # noqa: F811  — pythonnet, pip install pythonnet
            _LIBS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'libs')
            _DLL_PATH = os.path.join(_LIBS_DIR, 'LibreHardwareMonitorLib.dll')
            clr.AddReference(_DLL_PATH)
            from LibreHardwareMonitor.Hardware import Computer
            self._computer = Computer()
            self._computer.IsCpuEnabled = True
            self._computer.IsGpuEnabled = True
            self._computer.IsMotherboardEnabled = True
            self._computer.IsStorageEnabled = True
            self._computer.Open()
            self._loaded = True
        except ImportError as e:
            self._initError = f'pythonnet missing: {e}'
        except Exception as e:
            self._initError = str(e)

    # -- internal --------------------------------------------------------

    def _update(self):
        if not self._loaded:
            return
        try:
            for hw in self._computer.Hardware:
                hw.Update()
        except Exception:
            pass

    def _getHardware(self, hwTypeStr):
        """Iterate hardware items matching hwType string name."""
        results = []
        if not self._loaded:
            return results
        try:
            for hw in self._computer.Hardware:
                if hwTypeStr in str(hw.HardwareType):
                    results.append(hw)
        except Exception:
            pass
        return results

    # -- public API ------------------------------------------------------

    def getCpuTemperature(self):
        """CPU Package temperature (C). Returns -1 if admin required."""
        self._update()
        for hw in self._getHardware('Cpu'):
            for s in hw.Sensors:
                if str(s.SensorType) == 'Temperature' and 'package' in s.Name.lower():
                    val = s.Value
                    if val is not None:
                        return float(val)
            # Fallback: highest per-core temperature
            coreTemps = []
            for s in hw.Sensors:
                if str(s.SensorType) == 'Temperature' and 'core' in s.Name.lower():
                    v = s.Value
                    if v is not None:
                        coreTemps.append(float(v))
            if coreTemps:
                return max(coreTemps)
        return -1.0

    def getCpuPower(self):
        """CPU Package Power (W). Returns -1 if unavailable."""
        self._update()
        for hw in self._getHardware('Cpu'):
            for s in hw.Sensors:
                if str(s.SensorType) == 'Power' and 'package' in s.Name.lower():
                    val = s.Value
                    if val is not None:
                        return float(val)
        return -1.0

    def getVrmTemperatures(self):
        """Return dict {sensor_name: C} for suspected VRM sensors.
        Raw sensor names on OEM boards — use VRM_SENSOR_NAMES to match.
        Run a GPU workload and watch which sensor spikes to identify VRM.
        """
        self._update()
        result = {}
        for hw in self._getHardware('Motherboard'):
            for s in hw.Sensors:
                if str(s.SensorType) != 'Temperature':
                    continue
                val = s.Value
                if val is None:
                    continue
                nameLower = s.Name.lower()
                matched = False
                for pattern in VRM_SENSOR_NAMES:
                    if pattern in nameLower:
                        matched = True
                        break
                if matched and float(val) > 0:
                    result[s.Name] = float(val)
        return result

    def getStorageTemperatures(self):
        """Return dict {drive_name: C} for NVMe/SSD drives with their serial/name.
        Keys are LHM drive names like 'SK hynix PCB01 HFS001TFM9X187N'.
        """
        self._update()
        result = {}
        for hw in self._getHardware('Storage'):
            maxTemp = -1.0
            for s in hw.Sensors:
                if str(s.SensorType) == 'Temperature':
                    val = s.Value
                    if val is not None:
                        # Prefer 'Composite Temperature' (NVMe standard), fallback to max
                        if 'composite' in s.Name.lower():
                            maxTemp = float(val)
                            break
                        maxTemp = max(maxTemp, float(val))
            if maxTemp >= 0:
                result[hw.Name] = maxTemp
        return result

    def getStorageModelMap(self):
        """Return {drive_name: model_string} mapping for mountpoint resolution.
        Also includes disk serial/unique ID for matching.
        """
        self._update()
        result = {}
        for hw in self._getHardware('Storage'):
            result[hw.Name] = {'name': hw.Name}
        return result

    def getAllSensors(self):
        """Discovery: return ALL sensors as a nested dict for debugging.
        Structure: {HardwareType.HardwareName: {SensorType: {SensorName: value}}}
        Call this once to discover OEM sensor names for VRM mapping.
        """
        self._update()
        result = {}
        if not self._loaded:
            return {'error': self._initError, 'has_admin': self._hasAdmin}
        for hw in self._computer.Hardware:
            hwKey = f'{hw.HardwareType}.{hw.Name}'
            sensors = {}
            for s in hw.Sensors:
                sType = str(s.SensorType)
                if sType not in sensors:
                    sensors[sType] = {}
                sensors[sType][s.Name] = s.Value
            if sensors:
                result[hwKey] = sensors
        return result

    def close(self):
        if self._computer and self._loaded:
            try:
                self._computer.Close()
            except Exception:
                pass

    @property
    def available(self):
        return self._loaded

    @property
    def hasAdmin(self):
        return self._hasAdmin
