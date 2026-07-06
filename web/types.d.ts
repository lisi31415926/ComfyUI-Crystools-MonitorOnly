type TMonitorSettings = {
  id: string;
  name: string;
  category: string[];
  type: string;
  label: string;
  symbol: string;
  defaultValue: boolean | string | number;
  htmlMonitorRef: HTMLDivElement | undefined;
  htmlMonitorSliderRef: HTMLDivElement | undefined;
  htmlMonitorLabelRef: HTMLDivElement | undefined;
  cssColor: string;
  cssColorFinal?: string;
  monitorTitle?: string;
  tooltip?: string;
  attrs?: Record<string, number | string>;
  options?: string[];
  experimental?: boolean;
  title?: string;
  // Runtime cache fields — skip DOM writes when value unchanged
  _lastPercent?: number;
  _lastUsed?: number;
  _lastTotal?: number;
  _lastTempColor?: number;
}

type TStatsData = {
  cpu_utilization: number;
  cpu_temperature: number;
  cpu_power: number;
  vrm_temperatures: Record<string, number>;
  device_type: string;
  gpus: TGpuStats[];
  alerts: TGpuAlerts[];
  cpu_alert: TAlertItem;
  ssd_alerts: TAlertItem[];
  hdd_total: number;
  hdd_used: number;
  hdd_used_percent: number;
  disks: TDiskStats[];
  storage: TStorageInfo[];
  ram_total: number;
  ram_used: number;
  ram_used_percent: number;
  lhm_available: boolean;
  sources: TDataSources;
}

type TStorageInfo = {
  name: string;
  temperature: number;
}

type TDataSources = {
  cpu_utilization: string;
  cpu_temperature: string;
  cpu_power: string;
  gpu: string;
  vrm: string;
  storage_temp: string;
  ram: string;
  disk: string;
}

type TGpuStats = {
  gpu_utilization: number;
  gpu_temperature: number;
  gpu_temperature_memory: number;
  gpu_temperature_hotspot: number;
  gpu_power_usage: number;
  gpu_power_limit: number;
  gpu_power_percent: number;
  gpu_fan_speed: number;
  vram_total: number;
  vram_used: number;
  vram_used_percent: number;
  thermal_throttle: number;
  thermal_shutdown: number;
  thermal_gpu_max: number;
}

type TAlertStatus = 'ok' | 'warn' | 'crit' | 'na';

type TAlertItem = {
  status: TAlertStatus;
  value: number;
  warn: number;
  crit: number;
}

type TGpuAlerts = {
  gpu_temperature: TAlertItem;
  gpu_memory_temp: TAlertItem;
  gpu_hotspot: TAlertItem;
  gpu_power: TAlertItem;
  gpu_vram: TAlertItem;
  gpu_fan: TAlertItem;
}

type TDiskStats = {
  mountpoint: string;
  total: number;
  used: number;
  used_percent: number;
}

type TGpuName = {
  name: string;
  index: number;
}

type TStatsSettings = {
  rate?: number;
  switchCPU?: boolean;
  switchRAM?: boolean;
  switchHDD?: boolean;
  whichHDD?: string;
  switchPower?: boolean;
  switchFan?: boolean;
  switchMultiDisk?: boolean;
  switchCpuTemp?: boolean;
  switchVRM?: boolean;
}

type TGpuSettings = {
  utilization?: boolean;
  vram?: boolean;
  temperature?: boolean;
  power?: boolean;
  fan?: boolean;
}
