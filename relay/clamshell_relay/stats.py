"""PC stats for the Status panel: CPU, GPU, memory, network, disks and temperatures.

psutil gives memory, network, disks and uptime on any PC. CPU use comes from the
same Windows counter Task Manager reads, so the two agree. Temperatures and the
GPU come from LibreHardwareMonitor, if it's running with its web server on:
Windows itself has no simple way to read them. Without it those tiles say so and
everything else still works.
"""

import json
import logging
import sys
import time
import urllib.request

import psutil

log = logging.getLogger("stats")

DEFAULT_SENSORS_URL = "http://localhost:8085/data.json"   # LibreHardwareMonitor's web server
SENSOR_TIMEOUT = 0.5     # seconds to wait for LibreHardwareMonitor before giving up
SENSOR_RETRY = 15.0      # after a failure, wait this long before asking it again
MAX_DISKS = 3            # the Disks tile has room for three drives
GB = 1024 ** 3           # Windows shows sizes in binary gigabytes, so we do too

# Sensor names worth showing, best first. LibreHardwareMonitor names them per
# vendor: Intel CPUs have "CPU Package", AMD ones "Core (Tctl/Tdie)".
CPU_TEMPS = ["CPU Package", "Core (Tctl/Tdie)", "Core (Tctl)", "Core (Tdie)", "Core Average", "Core Max"]
GPU_LOADS = ["GPU Core", "D3D 3D"]
GPU_TEMPS = ["GPU Core", "GPU Hot Spot"]
GPU_RANK = {"nvidia": 0, "amd": 1, "ati": 1, "intel": 2}   # a graphics card beats built-in graphics


# ---- CPU use, the Task Manager way ----

class ProcessorUtility:
    """Reads Windows' "% Processor Utility" counter, the number Task Manager shows.

    psutil.cpu_percent() reads "% Processor Time" instead: the share of time the
    CPU was busy. Utility also counts how fast it was running, so a CPU boosting
    above its base clock reads higher. That's why the two can differ by 10% or
    more, and why we ask Windows' Performance Data Helper (pdh.dll) directly.
    """

    COUNTER = r"\Processor Information(_Total)\% Processor Utility"
    PDH_FMT_DOUBLE = 0x00000200
    PDH_FMT_NOCAP100 = 0x00008000   # don't stop at 100; we cap it ourselves, like Task Manager

    def __init__(self):
        import ctypes   # only here: these names exist on Windows only
        from ctypes import wintypes

        class CounterValue(ctypes.Structure):
            # PDH_FMT_COUNTERVALUE: a status, then the value (a union in C; we only want the double).
            _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]

        self._ctypes = ctypes
        self._value = CounterValue()
        self._pdh = ctypes.WinDLL("pdh")
        self._query = wintypes.HANDLE()
        self._counter = wintypes.HANDLE()
        self._check(self._pdh.PdhOpenQueryW(None, None, ctypes.byref(self._query)))
        # "English" means the name works on any Windows language.
        self._check(self._pdh.PdhAddEnglishCounterW(self._query, self.COUNTER, None,
                                                    ctypes.byref(self._counter)))
        # A rate needs two readings: take the first one now.
        self._check(self._pdh.PdhCollectQueryData(self._query))

    @staticmethod
    def _check(status):
        if status != 0:
            raise OSError(f"pdh.dll error 0x{status & 0xFFFFFFFF:08X}")

    def read(self) -> float:
        """CPU use since the last read, 0 to 100."""
        self._check(self._pdh.PdhCollectQueryData(self._query))
        self._check(self._pdh.PdhGetFormattedCounterValue(
            self._counter, self.PDH_FMT_DOUBLE | self.PDH_FMT_NOCAP100, None,
            self._ctypes.byref(self._value)))
        return max(0.0, min(self._value.value, 100.0))


# ---- LibreHardwareMonitor ----

def fetch_sensors(url: str, timeout: float = SENSOR_TIMEOUT) -> dict:
    """Download LibreHardwareMonitor's sensor tree. Raises OSError or ValueError if it isn't there."""
    # No proxy: LibreHardwareMonitor is on this PC, and a proxy set in Windows would only get in the way.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as reply:
        return json.loads(reply.read().decode("utf-8"))


def sensor_value(node: dict):
    """A sensor's number. Newer versions send RawValue; older ones only text like "52,0 C"."""
    raw = node.get("RawValue")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    text = str(node.get("Value", "")).split(" ")[0].replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def hardware_kind(node: dict):
    """("cpu" or "gpu", vendor) for a hardware node, or None for anything else.

    Newer versions give a HardwareId like "/amdcpu/0" or "/gpu-nvidia/0"; older
    ones only an icon name like "images_icon/nvidia.png".
    """
    hardware_id = str(node.get("HardwareId", "")).lower()
    if hardware_id:
        first = hardware_id.strip("/").split("/")[0]       # "amdcpu", "gpu-nvidia"
        if first.endswith("cpu"):
            return "cpu", first[:-3]
        if "gpu" in first:
            return "gpu", first.replace("gpu", "").strip("-")
        return None
    icon = str(node.get("ImageURL", "")).lower().rsplit("/", 1)[-1]
    if icon == "cpu.png":
        return "cpu", ""
    if icon in ("nvidia.png", "ati.png", "intel.png"):
        return "gpu", icon[:-4]
    return None


def sensor_type(node: dict, group: str):
    """"Temperature", "Load" and so on. Older versions only say it in the group's name ("Temperatures")."""
    if node.get("Type"):
        return node["Type"]
    for kind in ("Temperature", "Load"):
        if group.startswith(kind):
            return kind
    return group


def pick_sensors(tree: dict) -> dict:
    """Find the CPU temperature and the GPU's load and temperature in the sensor tree.

    Returns {"cpu_name", "cpu_temp", "gpu_name", "gpu_use", "gpu_temp"}, with None
    for anything the PC doesn't have.
    """
    hardware = []   # [(kind, vendor, name, {(type, sensor name): value})]

    def walk(node, current, group):
        kind = hardware_kind(node)
        if kind:
            current = (kind[0], kind[1], node.get("Text", ""), {})
            hardware.append(current)
        children = node.get("Children") or []
        if not children and current and (node.get("SensorId") or node.get("Value")):
            value = sensor_value(node)
            if value is not None:
                current[3].setdefault((sensor_type(node, group), node.get("Text", "")), value)
        for child in children:
            walk(child, current, node.get("Text", "") if not kind else group)

    walk(tree, None, "")

    def first(sensors, kind, names):
        for name in names:
            if (kind, name) in sensors:
                return round(sensors[(kind, name)], 1)
        return next((round(v, 1) for (k, _), v in sensors.items() if k == kind), None)

    found = {"cpu_name": None, "cpu_temp": None, "gpu_name": None, "gpu_use": None, "gpu_temp": None}
    cpus = [h for h in hardware if h[0] == "cpu"]
    if cpus:
        found["cpu_name"] = cpus[0][2]
        found["cpu_temp"] = first(cpus[0][3], "Temperature", CPU_TEMPS)
    def rank(gpu):
        return min((r for vendor, r in GPU_RANK.items() if gpu[1].startswith(vendor)), default=9)

    gpus = sorted((h for h in hardware if h[0] == "gpu"), key=rank)
    if gpus:
        found["gpu_name"] = gpus[0][2]
        found["gpu_use"] = first(gpus[0][3], "Load", GPU_LOADS)
        found["gpu_temp"] = first(gpus[0][3], "Temperature", GPU_TEMPS)
    return found


# ---- Everything together ----

class Stats:
    """Takes one reading of everything for the Status panel. Call sample() every second or two.

    sample() can block for up to half a second (the sensor download), so the
    server runs it in a worker thread.
    """

    def __init__(self, sensors_url: str | None = DEFAULT_SENSORS_URL, clock=time.monotonic):
        self.sensors_url = sensors_url     # None: don't look for LibreHardwareMonitor
        self.clock = clock
        self.next_sensor_try = 0.0
        self.sensors_seen = None           # True/False once we know, so we log only changes
        self.last_net = None               # (time, bytes sent, bytes received) at the last sample
        self.cpu = None
        self.cpu_errors = 0                # failed reads of the CPU counter in a row
        if sys.platform == "win32":
            try:
                self.cpu = ProcessorUtility()
            except OSError as e:
                log.warning("Task Manager's CPU counter isn't available (%s), using psutil", e)
        psutil.cpu_percent(None)   # the first call only starts psutil's own measurement

    def sample(self) -> dict:
        sensors = self.read_sensors()
        msg = {
            "t": "stats",
            "cpu": {"use": round(self.cpu_use(), 1), "temp": sensors["cpu_temp"],
                    "name": sensors["cpu_name"]},
            "gpu": None,
            "ram": self.memory(),
            "net": self.network(),
            "disks": self.disks(),
            "uptime": int(time.time() - psutil.boot_time()),
            "sensors": self.sensors_seen is True,
        }
        if sensors["gpu_name"]:
            msg["gpu"] = {"use": sensors["gpu_use"], "temp": sensors["gpu_temp"], "name": sensors["gpu_name"]}
        return msg

    def cpu_use(self) -> float:
        if self.cpu:
            try:
                use = self.cpu.read()
                self.cpu_errors = 0
                return use
            except OSError as e:
                # One odd reading happens now and then; five in a row means it's broken.
                self.cpu_errors += 1
                if self.cpu_errors == 5:
                    log.warning("CPU counter keeps failing (%s), using psutil from now on", e)
                    self.cpu = None
        return psutil.cpu_percent(None)

    def memory(self) -> dict:
        mem = psutil.virtual_memory()
        # "In use" in Task Manager is everything that isn't available.
        return {"used": round((mem.total - mem.available) / GB, 1), "total": round(mem.total / GB, 1)}

    def network(self) -> dict:
        """Bytes per second sent and received since the last sample, over every real adapter."""
        sent = received = 0
        for name, counters in psutil.net_io_counters(pernic=True).items():
            if "loopback" in name.lower() or name == "lo":
                continue   # traffic from the PC to itself
            sent += counters.bytes_sent
            received += counters.bytes_recv
        now = self.clock()
        up = down = 0
        if self.last_net:
            then, sent_before, received_before = self.last_net
            seconds = max(now - then, 0.001)
            # max(0, ...) because the counts restart when an adapter is switched off and on.
            up = int(max(0, sent - sent_before) / seconds)
            down = int(max(0, received - received_before) / seconds)
        self.last_net = (now, sent, received)
        return {"up": up, "down": down}

    def disks(self) -> list:
        """Used and total space of the first few drives, like This PC in Explorer."""
        drives, seen = [], set()
        for part in psutil.disk_partitions(all=False):
            if len(drives) == MAX_DISKS:
                break
            if "cdrom" in part.opts or part.device in seen:
                continue
            if sys.platform == "win32" and "fixed" not in part.opts:
                continue   # skip USB sticks and card readers
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue   # a drive that isn't ready
            seen.add(part.device)
            drives.append({"name": part.mountpoint.rstrip("\\") or part.mountpoint,
                           "used": round(usage.used / GB, 1), "total": round(usage.total / GB, 1)})
        return drives

    def read_sensors(self) -> dict:
        """LibreHardwareMonitor's readings, or all None if it isn't running."""
        empty = {"cpu_name": None, "cpu_temp": None, "gpu_name": None, "gpu_use": None, "gpu_temp": None}
        if not self.sensors_url or self.clock() < self.next_sensor_try:
            return empty
        try:
            found = pick_sensors(fetch_sensors(self.sensors_url))
        except (OSError, ValueError) as e:
            # Not running: don't wait half a second on every sample, try again later.
            self.next_sensor_try = self.clock() + SENSOR_RETRY
            if self.sensors_seen is not False:
                log.info("No LibreHardwareMonitor at %s (%s): no temperatures or GPU for now",
                         self.sensors_url, e)
            self.sensors_seen = False
            return empty
        if self.sensors_seen is not True:
            log.info("Reading temperatures from LibreHardwareMonitor")
        self.sensors_seen = True
        return found
