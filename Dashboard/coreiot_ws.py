"""Đọc dữ liệu từ CoreIOT (nền ThingsBoard): đăng nhập REST, nhận telemetry qua WebSocket API.

1. POST /api/auth/login             -> JWT
2. Tìm id của device theo tên        -> POST /api/entitiesQuery/find (mọi loại tài khoản)
3. WebSocket /api/ws, bản tin đầu gồm authCmd (JWT) và cmds đăng ký:
   - LATEST_TELEMETRY của từng device
   - SHARED_SCOPE attribute của các device cần ngưỡng
   Bản tin trả về: {"subscriptionId": cmdId, "data": {"key": [[ts, "value"], ...]}}

Mất kết nối thì đăng nhập lại và đăng ký lại sau RETRY_S giây.
"""
import json
import logging
import threading
import time
import urllib.request

import websocket

log = logging.getLogger("coreiot")

RETRY_S = 5
HTTP_TIMEOUT_S = 10


def _parse(value):
    """WebSocket trả mọi giá trị dạng chuỗi: "true" -> True, "27.3" -> 27.3, chuỗi khác giữ nguyên."""
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


class CoreIotWs:
    def __init__(self, base_url, username, password, devices, attr_devices, on_telemetry, on_attributes):
        """devices: {tên: id hoặc ""} (id rỗng thì tự tìm theo tên).
        on_telemetry(device, ts, values) gọi một lần cho mỗi ts; on_attributes(device, values)."""
        self.base = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.ids = {name: dev_id for name, dev_id in devices.items() if dev_id}
        self.names = list(devices)
        self.attr_devices = set(attr_devices)
        self.on_telemetry = on_telemetry
        self.on_attributes = on_attributes
        self.connected_since = None   # time.time() lúc đăng ký xong, None khi mất kết nối
        self._subs = {}               # cmdId -> (device, "ts" | "attr")

    def start(self):
        threading.Thread(target=self._run, name="coreiot-ws", daemon=True).start()

    # ---------- REST ----------

    def _http(self, method, path, token=None, body=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Authorization"] = "Bearer " + token
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            return json.loads(resp.read())

    def _login(self):
        return self._http("POST", "/api/auth/login",
                          body={"username": self.username, "password": self.password})["token"]

    def _find_device(self, token, name):
        """Id của device theo tên, trong các device tài khoản được xem (sở hữu hoặc được chia sẻ)."""
        page = self._http("POST", "/api/entitiesQuery/find", token, body={
            "entityFilter": {"type": "entityName", "entityType": "DEVICE", "entityNameFilter": name},
            "entityFields": [{"type": "ENTITY_FIELD", "key": "name"}],
            "pageLink": {"page": 0, "pageSize": 20},
        })
        for row in page["data"]:  # entityNameFilter lọc theo "bắt đầu bằng", nên so khớp lại tên
            if row["latest"]["ENTITY_FIELD"]["name"]["value"] == name:
                return row["entityId"]["id"]
        raise LookupError(f"device {name} not found (tài khoản chưa được xem device này?)")

    # ---------- WebSocket ----------

    def _run(self):
        while True:
            try:
                token = self._login()
                for name in self.names:
                    if name not in self.ids:
                        self.ids[name] = self._find_device(token, name)
                        log.info("%s id %s", name, self.ids[name])
                ws_base = self.base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
                app = websocket.WebSocketApp(f"{ws_base}/api/ws",
                                             on_open=lambda ws: self._on_open(ws, token),
                                             on_message=self._on_message,
                                             on_error=lambda ws, e: log.warning("websocket error: %s", e),
                                             on_close=self._on_close)
                app.run_forever(ping_interval=30, ping_timeout=10)
            except Exception as e:  # mạng, sai mật khẩu, sai tên device...: thử lại
                log.warning("coreiot: %s, retry in %d s", e, RETRY_S)
            self.connected_since = None
            time.sleep(RETRY_S)

    def _on_open(self, ws, token):
        """Xác thực (authCmd) và đăng ký telemetry của mọi device, shared attribute của device cần ngưỡng."""
        cmds, self._subs = [], {}
        for name in self.names:
            cmd_id = len(self._subs) + 1
            self._subs[cmd_id] = (name, "ts")
            cmds.append({"type": "TIMESERIES", "entityType": "DEVICE", "entityId": self.ids[name],
                         "scope": "LATEST_TELEMETRY", "cmdId": cmd_id})
            if name in self.attr_devices:
                cmd_id = len(self._subs) + 1
                self._subs[cmd_id] = (name, "attr")
                cmds.append({"type": "ATTRIBUTES", "entityType": "DEVICE", "entityId": self.ids[name],
                             "scope": "SHARED_SCOPE", "cmdId": cmd_id})
        ws.send(json.dumps({"authCmd": {"cmdId": 0, "token": token}, "cmds": cmds}))
        self.connected_since = time.time()
        log.info("websocket connected, %d subscriptions", len(cmds))

    def _on_close(self, ws, code, reason):
        self.connected_since = None
        log.warning("websocket closed (%s %s)", code, reason)

    def _on_message(self, ws, text):
        msg = json.loads(text)
        sub = self._subs.get(msg.get("subscriptionId"))
        if msg.get("errorCode"):
            log.warning("subscription %s error: %s", sub, msg.get("errorMsg"))
            return
        if sub is None:
            return
        device, kind = sub

        if kind == "attr":  # gọi cả khi rỗng (device chưa có attribute) để detector biết đã nhận ngưỡng
            values = {k: _parse(points[0][1]) for k, points in (msg.get("data") or {}).items() if points}
            self.on_attributes(device, values)
            return
        if not msg.get("data"):
            return

        by_ts = {}  # gom các key cùng ts thành một bản ghi, xử lý theo thứ tự thời gian
        for key, points in msg["data"].items():
            for ts, value in points:
                by_ts.setdefault(int(ts), {})[key] = _parse(value)
        for ts in sorted(by_ts):
            self.on_telemetry(device, ts, by_ts[ts])
