"""Gateway core (T08 + T15): Bridge (USB Serial) -> CoreIOT (MQTT Gateway API).

- Telemetry từ Bridge -> SQLite outbox -> thread uplink gửi lên CoreIOT dưới tên sub-device.
  Mất mạng thì dữ liệu nằm lại trong SQLite, có mạng gửi bù kèm ts gốc.
- Đồng bộ ngưỡng soil_min, temp_max (shared attribute của sub-device), lưu vào SQLite.
- Node không gửi dữ liệu quá node_timeout_s giây -> báo offline.
Điều khiển (quạt, bơm) nằm ở Node 2, nối thẳng CoreIOT, không đi qua gateway.

Chạy: python main.py  (cấu hình trong config.json)
"""
import json
import logging
import threading
import time
from pathlib import Path

from bridge_serial import BridgeSerial
from coreiot import CoreIotGateway
from store import Store

log = logging.getLogger("gateway")

TELEMETRY_KEYS = ("temperature", "humidity", "soil", "soil_raw")
THRESHOLD_KEYS = ("soil_min", "temp_max")
UPLINK_BATCH = 50     # số bản ghi gửi mỗi lượt khi gửi bù


class Gateway:
    def __init__(self, cfg):
        self.nodes = {int(k): v for k, v in cfg["nodes"].items()}       # node id -> tên sub-device
        self.node_timeout_s = cfg["node_timeout_s"]

        self.store = Store(Path(__file__).parent / cfg.get("db_path", "gateway.db"))
        self.thresholds = {}   # tên sub-device -> {"soil_min": .., "temp_max": ..}
        for key, value in self.store.load_settings().items():  # khoá dạng "Node1-Garden/soil_min"
            device, name = key.split("/", 1)
            self.thresholds.setdefault(device, {})[name] = value

        self.last_seen = {}    # tên sub-device -> thời điểm nhận telemetry gần nhất
        self.lock = threading.Lock()
        self.uplink_wake = threading.Event()

        self.bridge = BridgeSerial(cfg["serial_port"], cfg["serial_baud"], self.on_bridge_message)
        self.cloud = CoreIotGateway(cfg["coreiot_host"], cfg["coreiot_port"], cfg["gateway_token"],
                                    cfg["device_type"], THRESHOLD_KEYS, self.on_attributes)

    # ---------- Bridge -> CoreIOT ----------

    def on_bridge_message(self, msg):
        """Xử lý một bản tin JSON từ Bridge (chạy trong thread đọc Serial, không bao giờ chờ mạng)."""
        kind = msg.get("type")

        if kind == "boot":
            log.info("bridge boot, mac %s, channel %s", msg.get("mac"), msg.get("channel"))

        elif kind == "telemetry":
            device = self.nodes.get(msg.get("node"))
            if device is None:
                log.warning("telemetry from unknown node %s", msg.get("node"))
                return
            values = {k: msg[k] for k in TELEMETRY_KEYS if k in msg}
            with self.lock:
                self.last_seen[device] = time.time()
            self.store.add_telemetry(device, int(time.time() * 1000), values)
            self.uplink_wake.set()
            if not self.cloud.is_connected():
                log.info("offline, buffered %s %s (%d pending)", device, values, self.store.pending_count())

    def uplink_loop(self):
        """Thread uplink: khi có mạng, gửi outbox lên CoreIOT theo thứ tự, xoá bản ghi đã được xác nhận."""
        while True:
            self.uplink_wake.wait(1)
            self.uplink_wake.clear()
            while self.cloud.is_connected():
                rows = self.store.oldest_telemetry(UPLINK_BATCH)
                if not rows:
                    break
                by_device = {}
                for row_id, device, ts, values in rows:
                    by_device.setdefault(device, []).append((row_id, {"ts": ts, "values": values}))

                sent_ids = []
                for device, items in by_device.items():
                    self.cloud.set_online(device, True)
                    if self.cloud.send_telemetry(device, [entry for _, entry in items]):
                        sent_ids += [row_id for row_id, _ in items]
                        log.info("telemetry %s x%d (latest %s)", device, len(items), items[-1][1]["values"])
                if not sent_ids:
                    break  # gửi lỗi, thử lại ở vòng sau
                self.store.delete_telemetry(sent_ids)
                if len(rows) == UPLINK_BATCH:
                    log.info("backlog: %d left", self.store.pending_count())

    # ---------- Ngưỡng ----------

    def on_attributes(self, device, data):
        """Nhận shared attribute từ CoreIOT (chạy trong thread MQTT): lưu các ngưỡng vào RAM và SQLite."""
        for key in THRESHOLD_KEYS:
            if key in data and device:
                with self.lock:
                    self.thresholds.setdefault(device, {})[key] = data[key]
                self.store.save_setting(f"{device}/{key}", data[key])
                log.info("threshold %s %s = %s", device, key, data[key])

    # ---------- Theo dõi định kỳ ----------

    def check_timeouts(self):
        """Báo offline cho node im lặng quá lâu."""
        now = time.time()
        with self.lock:
            silent = [d for d, t in self.last_seen.items() if now - t > self.node_timeout_s]
        if not self.cloud.is_connected():  # gửi lúc mất mạng sẽ bị treo
            return
        for device in silent:
            self.cloud.set_online(device, False)

    def run(self):
        """Khởi động CoreIOT, thread đọc Bridge, thread uplink, rồi kiểm tra timeout mỗi giây."""
        log.info("thresholds from last run: %s, %d telemetry pending", self.thresholds, self.store.pending_count())
        self.cloud.start()
        self.bridge.start()
        threading.Thread(target=self.uplink_loop, name="uplink", daemon=True).start()
        while True:
            time.sleep(1)
            self.check_timeouts()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)-8s %(message)s")
    cfg = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))
    try:
        Gateway(cfg).run()
    except KeyboardInterrupt:
        log.info("stopped")


if __name__ == "__main__":
    main()
