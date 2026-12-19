"""Tests for stats.py: picking sensors out of LibreHardwareMonitor's tree, and network speeds.

Run from the relay folder:  py -m unittest discover -v tests
"""

import unittest
from collections import namedtuple
from unittest import mock

from clamshell_relay import stats

# A cut-down data.json from a recent LibreHardwareMonitor: an AMD CPU, built-in
# Intel graphics and an NVIDIA card. Only the fields we read are kept.
NEW_TREE = {"Text": "Sensor", "Children": [{"Text": "MY-PC", "Children": [
    {"Text": "AMD Ryzen 7 5800X", "HardwareId": "/amdcpu/0", "Children": [
        {"Text": "Temperatures", "Children": [
            {"Text": "Core (Tctl/Tdie)", "SensorId": "/amdcpu/0/temperature/2", "Type": "Temperature",
             "Value": "61,5 \u00b0C", "RawValue": 61.53, "Children": []},
            {"Text": "CCD1 (Tdie)", "SensorId": "/amdcpu/0/temperature/3", "Type": "Temperature",
             "Value": "58,0 \u00b0C", "RawValue": 58.0, "Children": []}]},
        {"Text": "Load", "Children": [
            {"Text": "CPU Total", "SensorId": "/amdcpu/0/load/0", "Type": "Load",
             "Value": "12,0 %", "RawValue": 12.0, "Children": []}]}]},
    {"Text": "Intel UHD Graphics", "HardwareId": "/gpu-intel-integrated/0", "Children": [
        {"Text": "Load", "Children": [
            {"Text": "D3D 3D", "SensorId": "/gpu-intel-integrated/0/load/0", "Type": "Load",
             "Value": "3,0 %", "RawValue": 3.0, "Children": []}]}]},
    {"Text": "NVIDIA GeForce RTX 3060", "HardwareId": "/gpu-nvidia/0", "Children": [
        {"Text": "Temperatures", "Children": [
            {"Text": "GPU Core", "SensorId": "/gpu-nvidia/0/temperature/0", "Type": "Temperature",
             "Value": "64,0 \u00b0C", "RawValue": 64.0, "Children": []}]},
        {"Text": "Load", "Children": [
            {"Text": "GPU Core", "SensorId": "/gpu-nvidia/0/load/0", "Type": "Load",
             "Value": "41,0 %", "RawValue": 41.0, "Children": []}]}]}]}]}

# The same idea in an older version's format: no ids, no types, numbers only as text.
OLD_TREE = {"Text": "Sensor", "Children": [{"Text": "MY-PC", "Children": [
    {"Text": "Intel Core i5-12400F", "ImageURL": "images_icon/cpu.png", "Children": [
        {"Text": "Temperatures", "Children": [
            {"Text": "CPU Core #1", "Value": "50.0 \u00b0C", "Children": []},
            {"Text": "CPU Package", "Value": "55.0 \u00b0C", "Children": []}]}]},
    {"Text": "AMD Radeon RX 6600", "ImageURL": "images_icon/ati.png", "Children": [
        {"Text": "Load", "Children": [{"Text": "GPU Core", "Value": "7.0 %", "Children": []}]},
        {"Text": "Temperatures", "Children": [{"Text": "GPU Core", "Value": "45.0 \u00b0C", "Children": []}]}]}]}]}

NetCounters = namedtuple("NetCounters", "bytes_sent bytes_recv")


class PickSensorTests(unittest.TestCase):
    def test_new_format(self):
        found = stats.pick_sensors(NEW_TREE)
        self.assertEqual(found["cpu_name"], "AMD Ryzen 7 5800X")
        self.assertEqual(found["cpu_temp"], 61.5)
        # The NVIDIA card wins over the built-in graphics.
        self.assertEqual(found["gpu_name"], "NVIDIA GeForce RTX 3060")
        self.assertEqual(found["gpu_use"], 41.0)
        self.assertEqual(found["gpu_temp"], 64.0)

    def test_old_format(self):
        found = stats.pick_sensors(OLD_TREE)
        self.assertEqual(found["cpu_temp"], 55.0)    # CPU Package beats Core #1
        self.assertEqual(found["gpu_name"], "AMD Radeon RX 6600")
        self.assertEqual(found["gpu_use"], 7.0)
        self.assertEqual(found["gpu_temp"], 45.0)

    def test_nothing_found(self):
        found = stats.pick_sensors({"Text": "Sensor", "Children": []})
        self.assertEqual(set(found.values()), {None})

    def test_sensor_value(self):
        self.assertEqual(stats.sensor_value({"RawValue": 12.5, "Value": "nonsense"}), 12.5)
        self.assertEqual(stats.sensor_value({"Value": "61,5 \u00b0C"}), 61.5)
        self.assertIsNone(stats.sensor_value({"Value": "-"}))


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.stats = stats.Stats(sensors_url=None, clock=lambda: self.now)

    def test_sample_has_every_tile(self):
        msg = self.stats.sample()
        self.assertEqual(msg["t"], "stats")
        for key in ("cpu", "ram", "net", "disks", "uptime"):
            self.assertIn(key, msg)
        self.assertIsNone(msg["gpu"])        # no LibreHardwareMonitor, no GPU tile data
        self.assertFalse(msg["sensors"])
        self.assertTrue(0 <= msg["cpu"]["use"] <= 100)
        self.assertLessEqual(msg["ram"]["used"], msg["ram"]["total"])

    def test_network_speed(self):
        counters = {"Ethernet": NetCounters(1000, 5000), "Loopback Pseudo-Interface 1": NetCounters(9, 9)}
        with mock.patch.object(stats.psutil, "net_io_counters", return_value=counters):
            self.assertEqual(self.stats.network(), {"up": 0, "down": 0})   # first reading: no speed yet
            self.now += 2
            counters["Ethernet"] = NetCounters(3000, 25000)
            counters["Loopback Pseudo-Interface 1"] = NetCounters(10 ** 9, 10 ** 9)   # ignored
            self.assertEqual(self.stats.network(), {"up": 1000, "down": 10000})
            self.now += 1
            counters["Ethernet"] = NetCounters(0, 0)   # adapter restarted: counts start again
            self.assertEqual(self.stats.network(), {"up": 0, "down": 0})

    def test_sensors_are_retried_later_not_every_time(self):
        s = stats.Stats(sensors_url="http://127.0.0.1:9/data.json", clock=lambda: self.now)
        with mock.patch.object(stats, "fetch_sensors", side_effect=OSError("refused")) as fetch:
            self.assertIsNone(s.read_sensors()["cpu_temp"])
            s.read_sensors()
            self.assertEqual(fetch.call_count, 1)      # the second call didn't even try
            self.now += stats.SENSOR_RETRY + 1
            s.read_sensors()
            self.assertEqual(fetch.call_count, 2)
        with mock.patch.object(stats, "fetch_sensors", return_value=NEW_TREE):
            self.now += stats.SENSOR_RETRY + 1
            self.assertEqual(s.read_sensors()["gpu_use"], 41.0)
            self.assertTrue(s.sensors_seen)


if __name__ == "__main__":
    unittest.main()
