"""SQLite của dashboard riêng (N06).

- events: nhật ký sự kiện (bơm bật/tắt, vượt ngưỡng, node offline/online).
- state : trạng thái cuối cùng đã biết (bơm, cảnh báo, online), giữ qua các lần khởi động để
          chạy lại dashboard không sinh sự kiện trùng.
"""
import json
import sqlite3
import threading


class Store:
    def __init__(self, path):
        """Mở (hoặc tạo) file SQLite và các bảng."""
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS events ("
                             "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, "
                             "device TEXT NOT NULL, type TEXT NOT NULL, message TEXT NOT NULL)")
            self._db.execute("CREATE INDEX IF NOT EXISTS events_ts ON events (ts)")
            self._db.execute("CREATE TABLE IF NOT EXISTS state ("
                             "key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def add_event(self, ts_ms, device, kind, message):
        """Ghi một sự kiện."""
        with self._lock, self._db:
            self._db.execute("INSERT INTO events (ts, device, type, message) VALUES (?, ?, ?, ?)",
                             (ts_ms, device, kind, message))

    def events(self, start_ms, end_ms, kinds=None):
        """Sự kiện có ts trong [start_ms, end_ms), mới nhất trước. kinds: lọc theo loại (None = tất cả)."""
        sql = "SELECT ts, device, type, message FROM events WHERE ts >= ? AND ts < ?"
        args = [start_ms, end_ms]
        if kinds:
            sql += " AND type IN (%s)" % ",".join("?" * len(kinds))
            args += list(kinds)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY ts DESC, id DESC", args).fetchall()
        return [{"ts": ts, "device": d, "type": t, "message": m} for ts, d, t, m in rows]

    def save_state(self, key, value):
        """Lưu một giá trị trạng thái (ghi đè)."""
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                             (key, json.dumps(value)))

    def load_state(self):
        """Đọc toàn bộ trạng thái thành dict."""
        with self._lock:
            rows = self._db.execute("SELECT key, value FROM state").fetchall()
        return {k: json.loads(v) for k, v in rows}
