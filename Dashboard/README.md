# Dashboard riêng (N06)

Web app Python chạy trên PC hoặc Raspberry Pi, độc lập với dashboard của CoreIOT:

- Nhận telemetry của `Node1-Garden` và `Node2-Control` qua **WebSocket API** của CoreIOT.
- **Phát hiện sự kiện**: bơm bật/tắt, vượt ngưỡng (đất khô, nóng), node mất kết nối và có kết nối lại.
- **Ghi vào SQLite** (`events.db`), hiển thị trạng thái hiện tại và **dòng thời gian**, **lọc theo ngày** và theo loại sự kiện.

Dashboard chỉ **đọc** từ CoreIOT, không gửi lệnh. Nó không cần Bridge hay Gateway chạy trên cùng máy.

```
Node1-Garden  (qua Gateway) ─┐
                             ├─▶ CoreIOT ──REST login + WebSocket──▶ Dashboard (Python) ──▶ SQLite events.db
Node2-Control (WiFi, MQTT) ──┘                                         │
                                                                       └─ HTTP :8080 ──▶ trình duyệt
```

## Cấu trúc

| File | Việc |
|---|---|
| `main.py` | Ghép các phần: đọc `config.json`, chạy thread WebSocket, thread kiểm tra offline, HTTP server |
| `coreiot_ws.py` | Đăng nhập REST lấy JWT, tìm id device theo tên, đăng ký telemetry và shared attribute qua WebSocket, tự kết nối lại |
| `detector.py` | Luật phát hiện sự kiện, giữ trạng thái (bơm, cảnh báo, online) |
| `store.py` | SQLite: bảng `events` (nhật ký), bảng `state` (trạng thái cuối, giữ qua các lần chạy) |
| `web.py` | HTTP server (thư viện chuẩn): trang web và API JSON |
| `static/index.html` | Giao diện: thẻ trạng thái, dòng thời gian, chọn ngày, lọc loại |
| `test_detector.py` | Unit test cho các luật |
| `config.example.json` | Mẫu cấu hình. Copy thành `config.json`, file này không đưa lên git |

Dashboard dùng 3 thread: thread WebSocket (nhận dữ liệu, gọi `detector`), thread kiểm tra offline mỗi giây, và HTTP server. `detector` bảo vệ dữ liệu dùng chung bằng `lock`.

## Sự kiện được ghi

| Loại | Nhóm | Điều kiện |
|---|---|---|
| `pump_on`, `pump_off` | pump | Telemetry `pump` của `Node2-Control` đổi giá trị |
| `soil_low` | threshold | `soil` < `soil_min` |
| `soil_ok` | threshold | Đang cảnh báo đất khô và `soil` >= `soil_min` + 2 |
| `temp_high` | threshold | `temperature` > `temp_max` |
| `temp_ok` | threshold | Đang cảnh báo nóng và `temperature` <= `temp_max` - 0,5 |
| `node_offline` | node | Không có dữ liệu mới quá `node_timeout_s` giây |
| `node_online` | node | Có dữ liệu mới sau khi offline |

- Sự kiện chỉ được ghi khi **trạng thái đổi**. Node 2 gửi lại `pump` mỗi 30 s nhưng chỉ sinh sự kiện khi giá trị khác lần trước.
- Khoảng trễ khi trở lại bình thường (2 % độ ẩm đất, 0,5 °C) giúp số liệu dao động quanh ngưỡng không sinh hàng loạt sự kiện. Hai hằng số này là `SOIL_HYST`, `TEMP_HYST` trong `detector.py`.
- Ngưỡng lấy từ shared attribute `soil_min`, `temp_max` của `Node1-Garden`, cùng giá trị mà RuleChain và Gateway dùng (xem `Gateway/README.md`, mục đồng bộ ngưỡng). Sửa ngưỡng trên CoreIOT thì dashboard nhận ngay. Nếu chưa tạo attribute, dashboard dùng `default_thresholds` trong cấu hình.
- Thời điểm của sự kiện bơm và vượt ngưỡng là `ts` của telemetry, nên dữ liệu Gateway gửi bù sau khi mất mạng vẫn được đặt đúng thời điểm. Sự kiện offline lấy thời điểm phát hiện, nội dung ghi kèm lúc có dữ liệu cuối.
- Trạng thái cuối được lưu trong bảng `state`. Chạy lại dashboard, CoreIOT gửi lại giá trị mới nhất, và nếu giá trị không đổi thì không sinh sự kiện trùng.
- Khi dashboard mất kết nối CoreIOT, việc kiểm tra offline tạm dừng để không báo offline sai cho mọi node. Kết nối lại xong, nếu dữ liệu mới nhất của node đã cũ quá `node_timeout_s` thì node được báo offline.

## Cấu hình (`config.json`)

```json
{
  "coreiot_url": "https://app.coreiot.io",
  "username": "email_dang_nhap_coreiot",
  "password": "mat_khau_coreiot",
  "sensor_device": "Node1-Garden",
  "control_device": "Node2-Control",
  "device_ids": {},
  "node_timeout_s": 90,
  "default_thresholds": { "soil_min": 30, "temp_max": 32 },
  "http_port": 8080,
  "db_path": "events.db"
}
```

| Khoá | Ý nghĩa |
|---|---|
| `coreiot_url` | Địa chỉ CoreIOT. WebSocket dùng cùng host (`https` thành `wss`) |
| `username`, `password` | Tài khoản đăng nhập web CoreIOT (không phải access token của device) |
| `sensor_device`, `control_device` | Tên device cảm biến (có ngưỡng) và device điều khiển (có `pump`) |
| `device_ids` | Không bắt buộc. Nếu tài khoản không tìm được device theo tên, điền id lấy trên CoreIOT: `{"Node1-Garden": "uuid", "Node2-Control": "uuid"}` |
| `node_timeout_s` | Không có dữ liệu mới quá thời gian này thì báo offline. Node 1 gửi mỗi 10 s, Node 2 mỗi 30 s, nên 90 s là đủ chắc |
| `default_thresholds` | Ngưỡng dùng khi device chưa có shared attribute |
| `http_port` | Cổng trang web |
| `db_path` | File SQLite, mặc định `events.db` trong thư mục Dashboard (không đưa lên git) |

Mật khẩu nằm trong `config.json`, nên file này nằm trong `.gitignore`. Nên dùng một tài khoản chỉ được xem (xem mục bên dưới) cho dashboard.

### Tài khoản đăng nhập bằng Google

Tài khoản tạo bằng Google không có mật khẩu, và CoreIOT không cấp token mới cho tài khoản này
(lỗi `401 User account is not active`). JWT copy từ trình duyệt chỉ sống khoảng 2,5 giờ, không đủ
cho dashboard chạy liên tục. Vì vậy hãy dùng tài khoản Google (Tenant administrator) để tạo thêm
một **user trong cùng tenant**, có mật khẩu. User này thấy luôn các device của tenant, không phải
đổi owner hay gán device cho ai:

1. Menu **Users**, bấm **+** (Add user).
2. Nhập một email chưa dùng trên CoreIOT, có thể dùng `ten+n06@gmail.com` (Gmail vẫn nhận thư gửi tới địa chỉ có `+...`).
3. **Owner** giữ là tenant của bạn. **User groups** chọn `Tenant Users` (chỉ được xem, đủ cho dashboard); nếu không có nhóm này thì chọn `Tenant Administrators`.
4. Mục **Activation method** chọn **Display activation link**, bấm **Add**, copy link hiện ra.
5. Mở link trong cửa sổ ẩn danh (để không đụng phiên đăng nhập Google), đặt mật khẩu.
6. Điền email và mật khẩu này vào `username`, `password` trong `config.json`.

Nên dùng nhóm `Tenant Users`: tài khoản chỉ đọc, lộ mật khẩu cũng không sửa hay xoá được gì.

Nếu user đã lỡ tạo dưới một customer, log sẽ báo `device ... not found`. Không cần đổi owner,
chỉ cần chia sẻ nhóm device cho customer đó: **Devices**, tab **Groups**, ở dòng nhóm chứa
`Node1-Garden` và `Node2-Control` bấm biểu tượng **Share**, chọn customer, quyền **Read**.
Device vẫn thuộc tenant, chỉ cho customer xem thêm.

## Chạy

```bash
cd Dashboard
python -m venv .venv
.venv\Scripts\activate              # Pi/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy config.example.json config.json   # Pi/Linux: cp; rồi điền tài khoản
python main.py
```

Mở `http://localhost:8080` (máy khác trong mạng LAN: `http://<ip-máy-chạy>:8080`).

Ví dụ log:

```
INFO    coreiot   Node1-Garden id 1f0c...
INFO    coreiot   Node2-Control id 7a21...
INFO    dashboard web at http://localhost:8080
INFO    coreiot   websocket connected, 3 subscriptions
INFO    detector  threshold soil_min = 30
INFO    detector  event pump_on Node2-Control: Bơm bật
INFO    detector  event soil_low Node1-Garden: Đất khô: độ ẩm đất 27% < ngưỡng 30%
INFO    detector  event node_offline Node1-Garden: Node1-Garden mất kết nối (dữ liệu cuối lúc 14:02:11 22/11)
```

Chạy test:

```bash
python -m unittest test_detector -v
```

## API

| Đường dẫn | Trả về |
|---|---|
| `GET /api/status` | Giá trị mới nhất, thời điểm dữ liệu cuối, online của từng device, ngưỡng, cảnh báo đang bật, trạng thái kết nối CoreIOT |
| `GET /api/events?date=2026-11-22` | Sự kiện trong ngày (giờ máy chạy dashboard), mới nhất trước |
| `GET /api/events?date=2026-11-22&group=pump` | Lọc theo nhóm: `pump`, `threshold`, `node` |

Mỗi sự kiện có dạng `{"ts": 1795339331000, "device": "Node2-Control", "type": "pump_on", "message": "Bơm bật"}`.

## Demo luồng F

1. Chạy Gateway, Node 1, Node 2 và dashboard. Trang web hiện cả hai node `online`, có số liệu.
2. **Bơm:** bật bơm trên dashboard CoreIOT (switch `setPump`), hoặc rút cảm biến đất ra khỏi đất để RuleChain bật bơm. Dòng thời gian có `Bơm bật`, sau tối đa 60 s có `Bơm tắt` khi bơm tự tắt.
3. **Vượt ngưỡng:** rút cảm biến đất ra ngoài không khí, có `Đất khô`. Cắm lại vào đất ẩm, có `Đất bình thường`. Hoặc sửa `temp_max` trên CoreIOT xuống thấp hơn nhiệt độ hiện tại, có `Nóng`.
4. **Node offline:** rút nguồn Node 2 (hoặc tắt Gateway để Node 1 ngừng gửi). Sau khoảng `node_timeout_s` có `Offline`. Cắm lại, có `Online`.
5. Chọn ngày khác hoặc lọc theo nhóm để xem lại lịch sử.

## Gỡ lỗi

| Triệu chứng | Kiểm tra |
|---|---|
| `HTTP Error 401` khi đăng nhập | Sai `username`/`password`, hoặc nhầm với access token của device |
| `device ... not found` | Sai tên device, hoặc tài khoản không được xem device đó. Điền `device_ids` bằng tay |
| Kết nối WebSocket rồi bị đóng ngay, hoặc có log `subscription ... error` | Tài khoản không có quyền đọc telemetry hoặc attribute của device (nhóm device chưa được chia sẻ quyền Read). Xem bản tin lỗi trong log |
| Trang web báo "CoreIOT: mất kết nối" | Máy chạy dashboard mất Internet; dashboard tự kết nối lại mỗi 5 s |
| Có số liệu nhưng không có sự kiện vượt ngưỡng | Kiểm tra thẻ Ngưỡng trên trang web; tên attribute phải đúng `soil_min`, `temp_max` và là **shared** attribute của `Node1-Garden` |
