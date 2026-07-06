import psutil
from ..core import logger


def getDrivesInfo():
    """Return list of partition mountpoints available on the system.
    On Windows these look like 'C:\\', 'D:\\', etc.
    On Linux/macOS these are paths like '/', '/home', etc.
    """
    hdds = []
    logger.debug('Getting HDDs info...')
    for partition in psutil.disk_partitions():
        hdds.append(partition.mountpoint)
    return hdds


def getDrivesInfoDetailed():
    """Return detailed info for every partition: mountpoint, total, used, percent.
    Unreadable partitions are included with -1 values.
    """
    result = []
    logger.debug('Getting detailed HDDs info...')
    for partition in psutil.disk_partitions():
        try:
            usage = psutil.disk_usage(partition.mountpoint)
            result.append({
                'mountpoint': partition.mountpoint,
                'total': usage.total,
                'used': usage.used,
                'used_percent': usage.percent,
            })
        except Exception as e:
            logger.error(f"Error getting disk usage for {partition.mountpoint}: {e}")
            result.append({
                'mountpoint': partition.mountpoint,
                'total': -1,
                'used': -1,
                'used_percent': -1,
            })
    return result
