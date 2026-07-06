import { ProgressBarUIBase } from './progressBarUIBase.js';
import { createStyleSheet, formatBytes } from './utils.js';
export class MonitorUI extends ProgressBarUIBase {
    rootElement;
    monitorCPUElement;
    monitorRAMElement;
    monitorHDDElement;
    monitorGPUSettings;
    monitorVRAMSettings;
    monitorTemperatureSettings;
    monitorPowerSettings;
    monitorFanSettings;
    monitorMemoryTempSettings;
    currentRate;
    lastMonitor = 1; // just for order on monitors section
    styleSheet;
    maxVRAMUsed = {}; // Add this to track max VRAM per GPU
    _disableSmooth = false;
    _numbersOnly = false;
    _numbersOnlySheet;
    _disableSmoothSheet;
    _pendingData = null;
    _rafId = 0;
    constructor(rootElement, monitorCPUElement, monitorRAMElement, monitorHDDElement, monitorGPUSettings, monitorVRAMSettings, monitorTemperatureSettings, monitorPowerSettings, monitorFanSettings, monitorMemoryTempSettings, currentRate, disableSmooth = false, numbersOnly = false) {
        super('crysmonitor-monitors-root', rootElement);
        this.rootElement = rootElement;
        this.monitorCPUElement = monitorCPUElement;
        this.monitorRAMElement = monitorRAMElement;
        this.monitorHDDElement = monitorHDDElement;
        this.monitorGPUSettings = monitorGPUSettings;
        this.monitorVRAMSettings = monitorVRAMSettings;
        this.monitorTemperatureSettings = monitorTemperatureSettings;
        this.monitorPowerSettings = monitorPowerSettings;
        this.monitorFanSettings = monitorFanSettings;
        this.monitorMemoryTempSettings = monitorMemoryTempSettings;
        this.currentRate = currentRate;
        this._disableSmooth = disableSmooth;
        this._numbersOnly = numbersOnly;
        this._numbersOnlySheet = createStyleSheet('crysmonitor-numbers-only');
        this._disableSmoothSheet = createStyleSheet('crysmonitor-disable-smooth');
        this.createDOM();
        this.styleSheet = createStyleSheet('crysmonitor-monitors-size');
        // Apply initial states
        this._applyNumbersOnlyCSS();
        this._applyDisableSmoothCSS();
    }
    createDOM = () => {
        if (!this.rootElement) {
            throw Error('CrysMonitor: MonitorUI - Container not found');
        }
        // this.container.style.order = '2';
        this.rootElement.appendChild(this.createMonitor(this.monitorCPUElement));
        this.rootElement.appendChild(this.createMonitor(this.monitorRAMElement));
        this.rootElement.appendChild(this.createMonitor(this.monitorHDDElement));
        this.updateAllAnimationDuration(this.currentRate);
    };
    createDOMGPUMonitor = (monitorSettings) => {
        if (!(monitorSettings && this.rootElement)) {
            return;
        }
        this.rootElement.appendChild(this.createMonitor(monitorSettings));
        this.updateAllAnimationDuration(this.currentRate);
    };
    orderMonitors = () => {
        try {
            // @ts-ignore
            this.monitorCPUElement.htmlMonitorRef.style.order = '' + this.lastMonitor++;
            // @ts-ignore
            this.monitorRAMElement.htmlMonitorRef.style.order = '' + this.lastMonitor++;
            // @ts-ignore
            this.monitorGPUSettings.forEach((_monitorSettings, index) => {
                // @ts-ignore
                this.monitorGPUSettings[index].htmlMonitorRef.style.order = '' + this.lastMonitor++;
                // @ts-ignore
                this.monitorVRAMSettings[index].htmlMonitorRef.style.order = '' + this.lastMonitor++;
                // @ts-ignore
                this.monitorTemperatureSettings[index].htmlMonitorRef.style.order = '' + this.lastMonitor++;
                // @ts-ignore
                if (this.monitorPowerSettings[index])
                    this.monitorPowerSettings[index].htmlMonitorRef.style.order = '' + this.lastMonitor++;
                // @ts-ignore
                if (this.monitorFanSettings[index])
                    this.monitorFanSettings[index].htmlMonitorRef.style.order = '' + this.lastMonitor++;
                // @ts-ignore
                if (this.monitorMemoryTempSettings[index])
                    this.monitorMemoryTempSettings[index].htmlMonitorRef.style.order = '' + this.lastMonitor++;
            });
            // @ts-ignore
            this.monitorHDDElement.htmlMonitorRef.style.order = '' + this.lastMonitor++;
        }
        catch (error) {
            console.error('orderMonitors', error);
        }
    };
    updateDisplay = (data) => {
        // Store latest data; if multiple messages arrive before next frame, only the last one is rendered
        this._pendingData = data;
        if (!this._rafId) {
            this._rafId = requestAnimationFrame(this._flushDisplay);
        }
    };
    _flushDisplay = () => {
        // If tab hidden, re-queue for next frame — keep _rafId alive so the
        // event loop resumes rendering when the tab becomes visible again.
        if (document.hidden) {
            this._rafId = requestAnimationFrame(this._flushDisplay);
            return;
        }
        this._rafId = 0;
        const data = this._pendingData;
        if (!data)
            return;
        this._pendingData = null;
        this._doUpdateDisplay(data);
    };
    _doUpdateDisplay = (data) => {
        this.updateMonitor(this.monitorCPUElement, data.cpu_utilization);
        this.updateMonitor(this.monitorRAMElement, data.ram_used_percent, data.ram_used, data.ram_total);
        this.updateMonitor(this.monitorHDDElement, data.hdd_used_percent, data.hdd_used, data.hdd_total);
        if (data.gpus === undefined || data.gpus.length === 0) {
            console.warn('UpdateAllMonitors: no GPU data');
            return;
        }
        this.monitorGPUSettings.forEach((monitorSettings, index) => {
            if (data.gpus[index]) {
                const gpu = data.gpus[index];
                if (gpu === undefined)
                    return;
                const alert = data.alerts?.[index];
                this.updateMonitor(monitorSettings, gpu.gpu_utilization);
                this._applyAlert(monitorSettings, alert?.gpu_temperature?.status); // no dedicated gpu_util alert
            }
        });
        this.monitorVRAMSettings.forEach((monitorSettings, index) => {
            if (data.gpus[index]) {
                const gpu = data.gpus[index];
                if (gpu === undefined)
                    return;
                const alert = data.alerts?.[index];
                this.updateMonitor(monitorSettings, gpu.vram_used_percent, gpu.vram_used, gpu.vram_total);
                this._applyAlert(monitorSettings, alert?.gpu_vram?.status);
            }
        });
        this.monitorTemperatureSettings.forEach((monitorSettings, index) => {
            if (data.gpus[index]) {
                const gpu = data.gpus[index];
                if (gpu === undefined)
                    return;
                const alert = data.alerts?.[index];
                // Display the highest temperature among core/memory/hotspot for safety.
                // Use ?? instead of || — a legitimate 0C reading must not become -1.
                const maxTemp = Math.max(gpu.gpu_temperature, gpu.gpu_temperature_memory ?? -1, gpu.gpu_temperature_hotspot ?? -1);
                this.updateMonitor(monitorSettings, maxTemp, undefined, undefined, '°');
                this._applyAlert(monitorSettings, alert?.gpu_temperature?.status);
                // Tooltip: show all three sensor values so user knows what's hottest
                if (monitorSettings.htmlMonitorRef) {
                    const det = [`Core:${gpu.gpu_temperature}°`, `Mem:${gpu.gpu_temperature_memory}°`, `Hot:${gpu.gpu_temperature_hotspot}°`];
                    monitorSettings.htmlMonitorRef.title = `${monitorSettings.monitorTitle || 'GPU'} Temp ${det.join(' / ')}`;
                }
                if (!this._numbersOnly && monitorSettings.cssColorFinal && monitorSettings.htmlMonitorSliderRef) {
                    const tempFloored = Math.floor(maxTemp);
                    if (monitorSettings._lastTempColor !== tempFloored) {
                        monitorSettings._lastTempColor = tempFloored;
                        monitorSettings.htmlMonitorSliderRef.style.backgroundColor =
                            `color-mix(in srgb, ${monitorSettings.cssColorFinal} ${Math.min(tempFloored, 100)}%, ${monitorSettings.cssColor})`;
                    }
                }
            }
        });
        this.monitorMemoryTempSettings.forEach((monitorSettings, index) => {
            if (data.gpus[index]) {
                const gpu = data.gpus[index];
                if (gpu === undefined)
                    return;
                const alert = data.alerts?.[index];
                this.updateMonitor(monitorSettings, gpu.gpu_temperature_memory, undefined, undefined, '°');
                this._applyAlert(monitorSettings, alert?.gpu_memory_temp?.status);
                if (!this._numbersOnly && monitorSettings.htmlMonitorSliderRef && gpu.gpu_temperature_memory >= 0) {
                    const t = Math.floor(gpu.gpu_temperature_memory);
                    const endColor = monitorSettings.cssColorFinal || '#ff0000';
                    const startColor = monitorSettings.cssColor || '#ff4500';
                    monitorSettings.htmlMonitorSliderRef.style.backgroundColor =
                        `color-mix(in srgb, ${endColor} ${Math.min(t, 100)}%, ${startColor})`;
                }
            }
        });
        this.monitorPowerSettings.forEach((monitorSettings, index) => {
            if (data.gpus[index]) {
                const gpu = data.gpus[index];
                if (gpu === undefined)
                    return;
                const alert = data.alerts?.[index];
                const pp = gpu.gpu_power_percent >= 0 ? gpu.gpu_power_percent : 0;
                this.updateMonitor(monitorSettings, pp);
                // Tooltip: show real wattage (formatBytes only works for VRAM)
                if (monitorSettings.htmlMonitorRef && gpu.gpu_power_usage > 0) {
                    monitorSettings.htmlMonitorRef.title = `${monitorSettings.monitorTitle || 'GPU'} Power: ${gpu.gpu_power_usage.toFixed(1)}W / ${gpu.gpu_power_limit.toFixed(0)}W`;
                }
                this._applyAlert(monitorSettings, alert?.gpu_power?.status);
            }
        });
        this.monitorFanSettings.forEach((monitorSettings, index) => {
            if (data.gpus[index]) {
                const gpu = data.gpus[index];
                if (gpu === undefined)
                    return;
                const alert = data.alerts?.[index];
                this.updateMonitor(monitorSettings, gpu.gpu_fan_speed);
                this._applyAlert(monitorSettings, alert?.gpu_fan?.status);
            }
        });
    };
    // eslint-disable-next-line complexity
    updateMonitor = (monitorSettings, percent, used, total, symbolOverride) => {
        if (!(monitorSettings.htmlMonitorSliderRef && monitorSettings.htmlMonitorLabelRef)) {
            return;
        }
        if (percent < 0) {
            // Sensor unavailable: show '--' text, zero-width bar
            if (monitorSettings.htmlMonitorLabelRef) {
                monitorSettings.htmlMonitorLabelRef.textContent = '--';
            }
            if (monitorSettings.htmlMonitorRef) {
                monitorSettings.htmlMonitorRef.title = monitorSettings.monitorTitle
                    ? monitorSettings.monitorTitle + ' — sensor unavailable (admin required)'
                    : 'Sensor unavailable (admin required)';
            }
            if (!this._numbersOnly && monitorSettings.htmlMonitorSliderRef) {
                monitorSettings.htmlMonitorSliderRef.style.transform = 'scaleX(0)';
            }
            monitorSettings._lastPercent = undefined;
            monitorSettings._lastUsed = undefined;
            monitorSettings._lastTotal = undefined;
            return;
        }
        const flooredPercent = Math.floor(percent);
        const sym = symbolOverride || monitorSettings.symbol;
        // Skip all DOM writes if nothing has changed
        if (monitorSettings._lastPercent === flooredPercent &&
            monitorSettings._lastUsed === used &&
            monitorSettings._lastTotal === total) {
            return;
        }
        monitorSettings._lastPercent = flooredPercent;
        monitorSettings._lastUsed = used;
        monitorSettings._lastTotal = total;
        const prefix = monitorSettings.monitorTitle ? monitorSettings.monitorTitle + ' - ' : '';
        let title = `${flooredPercent}${sym}`;
        let postfix = '';
        // Add max VRAM tracking for VRAM monitors
        // Use monitorSettings.id as key — avoids RAM/HDD data polluting GPU 0's max
        if (used !== undefined && total !== undefined) {
            const key = monitorSettings.id;
            if (!this.maxVRAMUsed[key] || this.maxVRAMUsed[key] > total) {
                this.maxVRAMUsed[key] = 0;
            }
            if (used > this.maxVRAMUsed[key]) {
                this.maxVRAMUsed[key] = used;
            }
            postfix = ` - ${formatBytes(used)} / ${formatBytes(total)}`;
            postfix += ` Max: ${formatBytes(this.maxVRAMUsed[key])}`;
        }
        title = `${prefix}${title}${postfix}`;
        if (monitorSettings.htmlMonitorRef) {
            monitorSettings.htmlMonitorRef.title = title;
        }
        monitorSettings.htmlMonitorLabelRef.textContent = `${flooredPercent}${sym}`;
        // Skip slider transform when in numbers-only mode — no compositor work for hidden elements
        if (!this._numbersOnly) {
            monitorSettings.htmlMonitorSliderRef.style.transform = `scaleX(${Math.min(flooredPercent / 100, 1).toFixed(4)})`;
        }
    };
    updateAllAnimationDuration = (value) => {
        this.currentRate = value;
        this.updatedAnimationDuration(this.monitorCPUElement, value);
        this.updatedAnimationDuration(this.monitorRAMElement, value);
        this.updatedAnimationDuration(this.monitorHDDElement, value);
        this.monitorGPUSettings.forEach((monitorSettings) => {
            monitorSettings && this.updatedAnimationDuration(monitorSettings, value);
        });
        this.monitorVRAMSettings.forEach((monitorSettings) => {
            monitorSettings && this.updatedAnimationDuration(monitorSettings, value);
        });
        this.monitorTemperatureSettings.forEach((monitorSettings) => {
            monitorSettings && this.updatedAnimationDuration(monitorSettings, value);
        });
        this.monitorPowerSettings.forEach((monitorSettings) => {
            monitorSettings && this.updatedAnimationDuration(monitorSettings, value);
        });
        this.monitorFanSettings.forEach((monitorSettings) => {
            monitorSettings && this.updatedAnimationDuration(monitorSettings, value);
        });
        this.monitorMemoryTempSettings.forEach((monitorSettings) => {
            monitorSettings && this.updatedAnimationDuration(monitorSettings, value);
        });
    };
    updatedAnimationDuration = (monitorSettings, value) => {
        const slider = monitorSettings.htmlMonitorSliderRef;
        if (!slider) {
            return;
        }
        // When smooth is disabled, the stylesheet handles transition:none globally.
        // Only set inline transition when smooth is enabled.
        if (!this._disableSmooth) {
            slider.style.transition = `transform ${value.toFixed(1)}s linear`;
        }
        else {
            slider.style.transition = '';
        }
    };
    setDisableSmooth = (value) => {
        this._disableSmooth = value;
        this._applyDisableSmoothCSS();
        this.updateAllAnimationDuration(this.currentRate);
    };
    _applyDisableSmoothCSS = () => {
        if (this._disableSmooth) {
            this._disableSmoothSheet.innerText =
                '#crysmonitor-monitors-root .crysmonitor-slider { transition: none !important; }';
        }
        else {
            this._disableSmoothSheet.innerText = '';
        }
    };
    setNumbersOnly = (value) => {
        const wasNumbersOnly = this._numbersOnly;
        this._numbersOnly = value;
        this._applyNumbersOnlyCSS();
        // When switching from numbers-only back to bars, invalidate cached values
        // so the next updateMonitor() call writes fresh slider transforms.
        if (wasNumbersOnly && !value) {
            this._invalidateMonitorCaches();
        }
    };
    _invalidateMonitorCaches = () => {
        const allSettings = [
            this.monitorCPUElement,
            this.monitorRAMElement,
            this.monitorHDDElement,
            ...this.monitorGPUSettings,
            ...this.monitorVRAMSettings,
            ...this.monitorTemperatureSettings,
            ...this.monitorPowerSettings,
            ...this.monitorFanSettings,
            ...this.monitorMemoryTempSettings,
        ];
        for (const s of allSettings) {
            if (s) {
                s._lastPercent = undefined;
                s._lastUsed = undefined;
                s._lastTotal = undefined;
                s._lastTempColor = undefined;
            }
        }
    };
    _applyNumbersOnlyCSS = () => {
        if (this._numbersOnly) {
            this._numbersOnlySheet.innerText =
                '#crysmonitor-monitors-root .crysmonitor-slider { display: none !important; }' +
                    '#crysmonitor-monitors-root .crysmonitor-content { background-color: transparent !important; }';
        }
        else {
            this._numbersOnlySheet.innerText = '';
        }
    };
    createMonitor = (monitorSettings) => {
        if (!monitorSettings) {
            // just for typescript
            return document.createElement('div');
        }
        const htmlMain = document.createElement('div');
        htmlMain.classList.add(monitorSettings.id);
        htmlMain.classList.add('crysmonitor-monitor');
        monitorSettings.htmlMonitorRef = htmlMain;
        if (monitorSettings.title) {
            htmlMain.title = monitorSettings.title;
        }
        const htmlMonitorText = document.createElement('div');
        htmlMonitorText.classList.add('crysmonitor-text');
        htmlMonitorText.innerHTML = monitorSettings.label;
        htmlMain.append(htmlMonitorText);
        const htmlMonitorContent = document.createElement('div');
        htmlMonitorContent.classList.add('crysmonitor-content');
        htmlMain.append(htmlMonitorContent);
        const htmlMonitorSlider = document.createElement('div');
        htmlMonitorSlider.classList.add('crysmonitor-slider');
        if (monitorSettings.cssColorFinal) {
            htmlMonitorSlider.style.backgroundColor =
                `color-mix(in srgb, ${monitorSettings.cssColorFinal} 0%, ${monitorSettings.cssColor})`;
        }
        else {
            htmlMonitorSlider.style.backgroundColor = monitorSettings.cssColor;
        }
        monitorSettings.htmlMonitorSliderRef = htmlMonitorSlider;
        htmlMonitorContent.append(htmlMonitorSlider);
        const htmlMonitorLabel = document.createElement('div');
        htmlMonitorLabel.classList.add('crysmonitor-label');
        monitorSettings.htmlMonitorLabelRef = htmlMonitorLabel;
        htmlMonitorContent.append(htmlMonitorLabel);
        htmlMonitorLabel.textContent = '0%';
        return monitorSettings.htmlMonitorRef;
    };
    updateMonitorSize = (width, height) => {
        // eslint-disable-next-line max-len
        this.styleSheet.innerText = `#crysmonitor-monitors-root .crysmonitor-monitor .crysmonitor-content {height: ${height}px; width: ${width}px;}`;
    };
    showMonitor = (monitorSettings, value) => {
        if (monitorSettings.htmlMonitorRef) {
            monitorSettings.htmlMonitorRef.style.display = value ? 'flex' : 'none';
        }
    };
    _applyAlert = (monitorSettings, status) => {
        const ref = monitorSettings.htmlMonitorRef;
        if (!ref)
            return;
        ref.classList.remove('crysmonitor-alert-warn', 'crysmonitor-alert-crit');
        if (status === 'warn') {
            ref.classList.add('crysmonitor-alert-warn');
        }
        else if (status === 'crit') {
            ref.classList.add('crysmonitor-alert-crit');
        }
    };
}
//# sourceMappingURL=monitorUI.js.map