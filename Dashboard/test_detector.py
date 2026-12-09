"""Kiểm tra luật phát hiện sự kiện. Chạy: python -m unittest test_detector"""
import time
import unittest

from detector import Detector
from store import Store

S, C = "Node1-Garden", "Node2-Control"


class DetectorTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.det = self.new_detector()
        self.now = int(time.time() * 1000)

    def new_detector(self):
        det = Detector(self.store, S, C, 60, {"soil_min": 30, "temp_max": 32})
        det.on_attributes(S, {})  # CoreIOT trả attribute rỗng: dùng ngưỡng mặc định
        return det

    def types(self):
        return [e["type"] for e in reversed(self.store.events(0, 2 ** 62))]

    def test_pump_on_off_only_on_change(self):
        for i, pump in enumerate([False, True, True, False, False]):
            self.det.on_telemetry(C, self.now + i, {"pump": pump, "fan": False})
        self.assertEqual(self.types(), ["node_online", "pump_off", "pump_on", "pump_off"])

    def test_soil_threshold_with_hysteresis(self):
        for i, soil in enumerate([40, 29, 25, 31, 33]):  # 31 < 30 + 2 nên chưa hết cảnh báo
            self.det.on_telemetry(S, self.now + i, {"soil": soil, "temperature": 25})
        self.assertEqual(self.types(), ["node_online", "soil_low", "soil_ok"])

    def test_temp_threshold_uses_shared_attribute(self):
        self.det.on_attributes(S, {"temp_max": 28})
        self.det.on_telemetry(S, self.now, {"soil": 50, "temperature": 29})
        self.det.on_telemetry(S, self.now + 1, {"soil": 50, "temperature": 27.5})
        self.assertEqual(self.types(), ["node_online", "temp_high", "temp_ok"])

    def test_wait_for_thresholds_before_checking(self):
        det = Detector(self.store, S, C, 60, {"soil_min": 30, "temp_max": 32})
        det.on_telemetry(S, self.now, {"soil": 22, "temperature": 33})  # tới trước ngưỡng
        det.on_attributes(S, {"soil_min": 10, "temp_max": 35})         # ngưỡng thật: không vượt
        det.on_attributes(S, {"temp_max": 30})                         # hạ ngưỡng: vượt ngay
        self.assertEqual(self.types(), ["node_online", "temp_high"])

    def test_missing_temperature_is_ignored(self):
        self.det.on_telemetry(S, self.now, {"soil": 50})  # SHT20 lỗi thì không có temperature
        self.assertEqual(self.types(), ["node_online"])

    def test_offline_then_online(self):
        self.det.on_telemetry(S, self.now, {"soil": 50})
        self.det.check_timeouts(self.now + 30_000)
        self.det.check_timeouts(self.now + 61_000)
        self.det.check_timeouts(self.now + 62_000)  # đã báo offline, không báo lại
        self.det.on_telemetry(S, self.now + 63_000, {"soil": 50})
        self.assertEqual(self.types(), ["node_online", "node_offline", "node_online"])

    def test_stale_snapshot_does_not_mark_online(self):
        self.det.on_telemetry(C, self.now - 3_600_000, {"pump": False})  # giá trị cũ 1 giờ
        self.det.check_timeouts(self.now)
        self.assertEqual(self.types(), ["pump_off", "node_offline"])

    def test_restart_keeps_state(self):
        self.det.on_telemetry(C, self.now, {"pump": True})
        self.det = self.new_detector()  # chạy lại dashboard, CoreIOT gửi lại giá trị mới nhất
        self.det.on_telemetry(C, self.now, {"pump": True})
        self.assertEqual(self.types(), ["node_online", "pump_on"])

    def test_events_filter_by_day_and_group(self):
        self.store.add_event(1000, C, "pump_on", "a")
        self.store.add_event(2000, S, "soil_low", "b")
        self.store.add_event(5000, C, "pump_off", "c")
        self.assertEqual([e["message"] for e in self.store.events(0, 3000, ("pump_on", "pump_off"))], ["a"])
        self.assertEqual([e["message"] for e in self.store.events(0, 9000)], ["c", "b", "a"])


if __name__ == "__main__":
    unittest.main()
