from server import PromptServer
from aiohttp import web
from ..core import logger
from ..general import cmonitor
import os

@PromptServer.instance.routes.post("/crysmonitor/monitor")
async def newSettings(request):
    settings = await request.json()
    
    if 'rate' in settings:
        cmonitor.rate = settings['rate']
        if cmonitor.rate > 0:
            cmonitor.startMonitor()
        else:
            cmonitor.stopMonitor()

    if 'switchCPU' in settings:
        cmonitor.hardwareInfo.switchCPU = settings['switchCPU']

    if 'switchHDD' in settings:
        cmonitor.hardwareInfo.switchHDD = settings['switchHDD']

    if 'switchRAM' in settings:
        cmonitor.hardwareInfo.switchRAM = settings['switchRAM']

    if 'whichHDD' in settings:
        cmonitor.hardwareInfo.whichHDD = settings['whichHDD']

    if 'switchPower' in settings:
        cmonitor.hardwareInfo.switchPower = settings['switchPower']

    if 'switchFan' in settings:
        cmonitor.hardwareInfo.switchFan = settings['switchFan']

    if 'switchMultiDisk' in settings:
        cmonitor.hardwareInfo.switchMultiDisk = settings['switchMultiDisk']

    if 'switchCpuTemp' in settings:
        cmonitor.hardwareInfo.switchCpuTemp = settings['switchCpuTemp']

    if 'switchVRM' in settings:
        cmonitor.hardwareInfo.switchVRM = settings['switchVRM']

    return web.Response(status=200)

@PromptServer.instance.routes.post("/crysmonitor/monitor/switch")
async def monitorSwitch(request):
    try:
        switch = await request.json()

        if 'monitor' in switch:
            monitor = switch['monitor']
            if type(monitor) is not bool:
                raise Exception('monitor must be a boolean.')

            if monitor:
                cmonitor.startMonitor()
            else:
                cmonitor.stopMonitor()

        return web.Response(status=200)
    except Exception as e:
        logger.error(e)
        return web.Response(status=400, text=str(e))

@PromptServer.instance.routes.get("/crysmonitor/monitor/HDD")
async def getHDDs(request):
    try:
        return web.json_response(cmonitor.hardwareInfo.getHDDsInfo())
    except Exception as e:
        logger.error(f"[Crystools Monitor] HDD list error: {e}")
        return web.json_response([], status=200)

@PromptServer.instance.routes.get("/crysmonitor/monitor/GPU")
async def getGPUs(request):
    try:
        gpuInfo = cmonitor.hardwareInfo.getGPUInfo()
        return web.json_response(gpuInfo)
    except Exception as e:
        logger.error(f"[Crystools Monitor] GPU list error: {e}")
        return web.json_response([], status=200)

@PromptServer.instance.routes.post("/crysmonitor/monitor/GPU/{index}")
async def updateGPU(request):
  try:
    index = int(request.match_info["index"])
    settings = await request.json()

    gpuInfo = cmonitor.hardwareInfo.GPUInfo
    if index < 0 or index >= len(gpuInfo.gpusUtilization):
        return web.Response(status=400, text="GPU index out of bounds")

    if 'utilization' in settings:
        gpuInfo.gpusUtilization[index] = settings['utilization']

    if 'vram' in settings:
        gpuInfo.gpusVRAM[index] = settings['vram']

    if 'temperature' in settings:
        gpuInfo.gpusTemperature[index] = settings['temperature']

    if 'power' in settings:
        gpuInfo.gpusPower[index] = settings['power']

    if 'fan' in settings:
        gpuInfo.gpusFan[index] = settings['fan']

    return web.Response(status=200)
  except Exception as e:
    logger.error(f"[Crystools Monitor] GPU update error: {e}")
    return web.Response(status=400, text=str(e))

@PromptServer.instance.routes.get("/crysmonitor/folder_name")
def get_folder_name(request):
    folder_path = os.path.dirname(os.path.dirname(__file__))
    folder_name = os.path.basename(folder_path)
    return web.json_response(folder_name)
