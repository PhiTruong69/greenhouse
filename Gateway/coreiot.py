"""Kết nối CoreIOT bằng MQTT Gateway API (thư viện tb-mqtt-client).

Gateway là một device loại "gateway" trên CoreIOT. Mỗi node (Node1-Garden, ...) là một
sub-device, CoreIOT tự tạo khi gateway báo connect lần đầu.

Lưu ý: các hàm gửi của thư viện đứng chờ khi mất kết nối, nên chỉ gọi chúng khi
is_connected() là True (main.py đảm bảo điều này).
"""
import logging
import threading
import time

from tb_gateway_mqtt import TBGatewayMqttClient

log = logging.getLogger("coreiot")

KEEPALIVE_S = 30      # phát hiện mất mạng sau khoảng 1,5 x KEEPALIVE_S
PUBACK_TIMEOUT_S = 10  # chờ CoreIOT xác nhận đã nhận telemetry


class CoreIotGateway:
    def __init__(self, host, port, token, device_type, shared_keys, on_attributes):
        """on_attributes(device, dict): nhận giá trị shared attribute (lúc online và mỗi khi đổi)."""
        self.device_type = device_type
        self.shared_keys = list(shared_keys)
        self.on_attributes = on_attributes
        self._client = TBGatewayMqttClient(host, port, username=token)
        self._online = set()      # sub-device đã báo connect trong phiên MQTT hiện tại
        self._subscribed = set()  # sub-device đã đăng ký nhận thay đổi attribute
        self._lock = threading.Lock()
        self._host = host

    def start(self):
        """Kết nối MQTT (thử lại tới khi được). Sau đó thư viện tự kết nối lại khi rớt mạng."""
        while True:
            try:
                self._client.connect(callback=self._on_connect, keepalive=KEEPALIVE_S)
                log.info("connecting to %s", self._host)
                return
            except OSError as e:
                log.warning("connect failed: %s, retry in 5 s", e)
                time.sleep(5)

    def is_connected(self):
        return self._client.is_connected()

    def set_online(self, device, online):
        """Báo sub-device online (connect) hoặc offline (disconnect). Chỉ gửi khi trạng thái đổi.
        Khi online: đăng ký nhận thay đổi attribute (1 lần) và hỏi giá trị hiện tại."""
        with self._lock:
            if online == (device in self._online):
                return
            if not online:
                self._client.gw_disconnect_device(device)
                self._online.discard(device)
                log.info("%s offline", device)
                return
            self._client.gw_connect_device(device, self.device_type)
            self._online.add(device)
            if device not in self._subscribed:
                self._client.gw_subscribe_to_all_device_attributes(device, self._on_attr_update)
                self._subscribed.add(device)
        log.info("%s online", device)
        self._client.gw_request_shared_attributes(device, self.shared_keys, self._on_attr_response)

    def send_telemetry(self, device, entries):
        """Gửi list [{"ts": ms, "values": {...}}]. Trả về True khi CoreIOT đã xác nhận (PUBACK)."""
        info = self._client.gw_send_telemetry(device, entries)
        infos = info.message_info if isinstance(info.message_info, list) else [info.message_info]
        try:
            for mi in infos:
                mi.wait_for_publish(timeout=PUBACK_TIMEOUT_S)
            return all(mi.is_published() for mi in infos)
        except (RuntimeError, ValueError) as e:
            log.warning("publish failed: %s", e)
            return False

    def _on_connect(self, client, userdata, flags, result_code, *extra):
        """Mỗi lần (kết nối lại): xoá danh sách online để lần gửi kế tiếp báo connect lại."""
        log.info("mqtt connected (rc=%s)", result_code)
        with self._lock:
            self._online.clear()

    def _on_attr_response(self, content, error):
        """Phản hồi yêu cầu shared attribute: {"device":.., "values": {..}} hoặc {"device":.., "value": ..}."""
        if not content or error:
            log.warning("attribute request failed: %s", error)
            return
        values = content.get("values")
        if values is None and "value" in content:  # chỉ 1 key được trả về
            values = {self.shared_keys[0]: content["value"]} if len(self.shared_keys) == 1 else {}
        if values:
            self.on_attributes(content.get("device"), values)

    def _on_attr_update(self, content):
        """Shared attribute thay đổi trên CoreIOT: {"device": .., "data": {..}}."""
        self.on_attributes(content.get("device"), content.get("data", {}))
