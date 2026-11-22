"""Phát hiện sự kiện từ telemetry và attribute của CoreIOT (N06).

| Sự kiện                    | Điều kiện                                                    |
|----------------------------|--------------------------------------------------------------|
| pump_on / pump_off         | telemetry `pump` của thiết bị điều khiển đổi giá trị         |
| soil_low / soil_ok         | `soil` < `soil_min` / trở lại >= `soil_min` + SOIL_HYST      |
| temp_high / temp_ok        | `temperature` > `temp_max` / trở lại <= `temp_max` - TEMP_HYST |
| node_offline / node_online | không có dữ liệu mới quá `node_timeout_s` / có dữ liệu lại   |

Ngưỡng lấy từ shared attribute `soil_min`, `temp_max` của thiết bị cảm biến (cùng giá trị
RuleChain và Gateway dùng). Chỉ ghi khi trạng thái đổi, nên số liệu dao động quanh ngưỡng
không sinh hàng loạt sự kiện (có thêm khoảng trễ HYST khi trở lại bình thường).
"""
import logging
import threading
import time
from datetime import datetime

log = logging.getLogger("detector")

SOIL_HYST = 2      # % độ ẩm đất
TEMP_HYST = 0.5    # °C

GROUPS = {
    "pump": ("pump_on", "pump_off"),
    "threshold": ("soil_low", "soil_ok", "temp_high", "temp_ok"),
    "node": ("node_offline", "node_online"),
}


def _clock(ts_ms):
    return datetime.fromtimestamp(ts_ms / 1000).strftime("%H:%M:%S %d/%m")


class Detector:
    def __init__(self, store, sensor_device, control_device, node_timeout_s, default_thresholds):
        self.store = store
        self.sensor = sensor_device
        self.control = control_device
        self.devices = (sensor_device, control_device)
        self.timeout_ms = node_timeout_s * 1000
        self.thresholds = dict(default_thresholds)   # bị ghi đè khi CoreIOT gửi shared attribute
        self.thresholds_ready = False                 # chưa nhận ngưỡng từ CoreIOT thì chưa xét vượt ngưỡng
        self.latest = {d: {} for d in self.devices}  # giá trị mới nhất, để hiển thị
        self.last_seen = {}                           # device -> ts (ms) của dữ liệu mới nhất
        self.lock = threading.Lock()

        state = store.load_state()                    # trạng thái lần chạy trước
        self.pump = state.get("pump")                 # True / False / None (chưa biết)
        self.alarm = {"soil": state.get("alarm/soil", False), "temp": state.get("alarm/temp", False)}
        self.online = {d: state.get(f"online/{d}") for d in self.devices}

    # ---------- Đầu vào ----------

    def on_telemetry(self, device, ts, values):
        """Một bản ghi telemetry (ts ms, dict giá trị) của `device`."""
        if device not in self.devices:
            return
        with self.lock:
            self.latest[device].update(values)
            self.last_seen[device] = max(ts, self.last_seen.get(device, 0))
            if self.online[device] is not True and time.time() * 1000 - ts < self.timeout_ms:
                self._set_online(device, True, ts, f"{device} có kết nối trở lại")

            if device == self.control and "pump" in values:
                self._check_pump(ts, bool(values["pump"]))
            if device == self.sensor:
                self._check_thresholds(ts, values)

    def on_attributes(self, device, values):
        """Shared attribute của `device` (lúc đăng ký, có thể rỗng, và mỗi khi đổi).
        Xét lại số liệu mới nhất theo ngưỡng vừa nhận."""
        if device != self.sensor:
            return
        with self.lock:
            for key in ("soil_min", "temp_max"):
                if key in values:
                    self.thresholds[key] = float(values[key])
                    log.info("threshold %s = %s", key, values[key])
            self.thresholds_ready = True
            if self.latest[self.sensor]:
                self._check_thresholds(int(time.time() * 1000), self.latest[self.sensor])

    def check_timeouts(self, now_ms=None):
        """Báo offline cho node không có dữ liệu mới quá node_timeout_s.
        Chỉ gọi khi đang kết nối CoreIOT, nếu không mọi node sẽ bị báo offline sai."""
        now_ms = now_ms or time.time() * 1000
        with self.lock:
            for device in self.devices:
                seen = self.last_seen.get(device)
                if seen is None or self.online[device] is False:
                    continue  # chưa từng có dữ liệu, hoặc đã báo offline rồi
                if now_ms - seen > self.timeout_ms:
                    self._set_online(device, False, int(now_ms),
                                     f"{device} mất kết nối (dữ liệu cuối lúc {_clock(seen)})")

    # ---------- Luật ----------

    def _check_pump(self, ts, on):
        if on == self.pump:
            return
        self.pump = on
        self.store.save_state("pump", on)
        self._emit(ts, self.control, "pump_on" if on else "pump_off", "Bơm bật" if on else "Bơm tắt")

    def _check_thresholds(self, ts, values):
        if not self.thresholds_ready:
            return
        soil, temp = values.get("soil"), values.get("temperature")
        soil_min, temp_max = self.thresholds.get("soil_min"), self.thresholds.get("temp_max")

        if soil is not None and soil_min is not None:
            if not self.alarm["soil"] and soil < soil_min:
                self._set_alarm("soil", True, ts, "soil_low",
                                f"Đất khô: độ ẩm đất {soil:g}% < ngưỡng {soil_min:g}%")
            elif self.alarm["soil"] and soil >= soil_min + SOIL_HYST:
                self._set_alarm("soil", False, ts, "soil_ok",
                                f"Độ ẩm đất trở lại bình thường: {soil:g}%")

        if temp is not None and temp_max is not None:
            if not self.alarm["temp"] and temp > temp_max:
                self._set_alarm("temp", True, ts, "temp_high",
                                f"Nóng: nhiệt độ {temp:g} °C > ngưỡng {temp_max:g} °C")
            elif self.alarm["temp"] and temp <= temp_max - TEMP_HYST:
                self._set_alarm("temp", False, ts, "temp_ok",
                                f"Nhiệt độ trở lại bình thường: {temp:g} °C")

    def _set_alarm(self, name, active, ts, kind, message):
        self.alarm[name] = active
        self.store.save_state(f"alarm/{name}", active)
        self._emit(ts, self.sensor, kind, message)

    def _set_online(self, device, online, ts, message):
        self.online[device] = online
        self.store.save_state(f"online/{device}", online)
        self._emit(ts, device, "node_online" if online else "node_offline", message)

    def _emit(self, ts, device, kind, message):
        self.store.add_event(int(ts), device, kind, message)
        log.info("event %s %s: %s", kind, device, message)

    # ---------- Hiển thị ----------

    def snapshot(self):
        """Trạng thái hiện tại cho trang web."""
        with self.lock:
            return {
                "devices": {d: {"values": dict(self.latest[d]), "last_seen": self.last_seen.get(d),
                                "online": self.online[d]} for d in self.devices},
                "sensor": self.sensor, "control": self.control,
                "thresholds": dict(self.thresholds),
                "alarm": dict(self.alarm),
            }
