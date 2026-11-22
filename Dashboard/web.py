"""HTTP server của dashboard (chỉ dùng thư viện chuẩn).

| Đường dẫn                                   | Trả về                                         |
|---------------------------------------------|------------------------------------------------|
| `/`                                         | static/index.html                              |
| `/api/status`                               | trạng thái hiện tại (giá trị, ngưỡng, online)  |
| `/api/events?date=YYYY-MM-DD&group=pump`    | sự kiện trong ngày, `group` = pump / threshold / node (bỏ trống = tất cả) |
"""
import json
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from detector import GROUPS

INDEX = Path(__file__).parent / "static" / "index.html"


def serve(port, store, detector, cloud):
    """Chạy HTTP server (chặn thread gọi)."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/":
                    self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
                elif url.path == "/api/status":
                    status = detector.snapshot()
                    status["cloud_connected"] = cloud.connected_since is not None
                    self._json(status)
                elif url.path == "/api/events":
                    day = datetime.strptime(query.get("date") or datetime.now().strftime("%Y-%m-%d"), "%Y-%m-%d")
                    start = int(day.timestamp() * 1000)
                    end = int((day + timedelta(days=1)).timestamp() * 1000)
                    group = query.get("group")
                    if group and group not in GROUPS:
                        raise ValueError(f"unknown group {group}")
                    self._json(store.events(start, end, GROUPS.get(group)))
                else:
                    self._send(404, b"not found", "text/plain")
            except ValueError as e:
                self._send(400, str(e).encode(), "text/plain")

        def _json(self, obj):
            self._send(200, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # không in log cho mỗi request
            pass

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
