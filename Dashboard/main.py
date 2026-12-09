"""Dashboard riêng (N06): ghi nhận sự kiện từ CoreIOT.

- Nhận telemetry và ngưỡng của Node1-Garden, Node2-Control qua WebSocket API của CoreIOT.
- Phát hiện sự kiện: bơm bật/tắt, vượt ngưỡng, node mất kết nối; ghi vào SQLite.
- Trang web hiển thị trạng thái hiện tại và dòng thời gian sự kiện, lọc theo ngày.

Chạy: python main.py  (cấu hình trong config.json), mở http://localhost:8080
"""
import json
import logging
import threading
import time
from pathlib import Path

from coreiot_ws import CoreIotWs
from detector import Detector
from store import Store
import web

log = logging.getLogger("dashboard")


CONNECT_GRACE_S = 5   # sau khi nối CoreIOT, chờ nhận giá trị mới nhất rồi mới kiểm tra offline


def watch_timeouts(detector, cloud):
    """Mỗi giây kiểm tra node offline. Bỏ qua khi mất kết nối CoreIOT, nếu không mọi node bị báo offline sai."""
    while True:
        time.sleep(1)
        since = cloud.connected_since
        if since is not None and time.time() - since > CONNECT_GRACE_S:
            detector.check_timeouts()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)-9s %(message)s")
    cfg = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))

    store = Store(Path(__file__).parent / cfg.get("db_path", "events.db"))
    sensor, control = cfg["sensor_device"], cfg["control_device"]
    detector = Detector(store, sensor, control, cfg["node_timeout_s"], cfg["default_thresholds"])

    ids = cfg.get("device_ids", {})
    cloud = CoreIotWs(cfg["coreiot_url"], cfg["username"], cfg["password"],
                      {sensor: ids.get(sensor, ""), control: ids.get(control, "")}, [sensor],
                      detector.on_telemetry, detector.on_attributes)
    cloud.start()
    threading.Thread(target=watch_timeouts, args=(detector, cloud),
                     name="timeouts", daemon=True).start()

    port = cfg.get("http_port", 8080)
    log.info("web at http://localhost:%d", port)
    try:
        web.serve(port, store, detector, cloud)
    except KeyboardInterrupt:
        log.info("stopped")


if __name__ == "__main__":
    main()
