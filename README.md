# Greenhouse IoT

Hệ thống giám sát và tưới tự động cho vườn nhỏ, dùng ESP32-S3 và nền tảng CoreIOT (nền ThingsBoard).

- **Node 1 (vườn)** đo nhiệt độ, độ ẩm không khí (SHT20 RS485, Modbus RTU) và độ ẩm đất, gửi qua ESP-NOW.
- **Bridge** nhận ESP-NOW và chuyển thành JSON qua USB Serial.
- **Gateway** (Python) đưa dữ liệu lên CoreIOT dưới dạng sub-device, lưu tạm khi mất mạng và gửi bù.
- **Node 2 (điều khiển)** nối thẳng CoreIOT qua WiFi, bật quạt và bơm theo RPC, cập nhật firmware OTA.
- **CoreIOT** chứa dashboard, RuleChain (đất khô thì bơm, nóng thì quạt) và notification.
- **Dashboard riêng** (Python) theo dõi CoreIOT, ghi nhật ký sự kiện: bơm bật/tắt, vượt ngưỡng, node offline.

Sơ đồ chi tiết, danh sách linh kiện và chia việc nằm trong [Architecture/Architecture.html](Architecture/Architecture.html).

## Kiến trúc

```
                    ESP-NOW              USB Serial (JSON)        MQTT Gateway API
 Node 1 (vườn) ───────────────▶ Bridge ─────────────────▶ Gateway ──────────────────▶ ┌───────────────────┐
 SHT20 + đất    ◀──── ACK ────                             SQLite     ◀── ngưỡng ───── │ CoreIOT           │
                                                                                      │  Node1-Garden     │
 Node 2 (điều khiển) ◀──────────── WiFi, MQTT trực tiếp: RPC, OTA ──────────────────▶ │  Node2-Control    │
 relay quạt + bơm                                                                     │  RuleChain        │
                                                                                      │  Dashboard, email │
 Dashboard riêng (N06) ◀────────── REST + WebSocket API ───────────────────────────── └───────────────────┘
 SQLite events.db, web :8080
```

- Dữ liệu cảm biến đi **lên** theo một đường: Node 1, Bridge, Gateway, CoreIOT. Bridge và Gateway không nhận lệnh điều khiển.
- Lệnh điều khiển đi thẳng từ CoreIOT xuống Node 2 qua WiFi. RuleChain đọc số liệu của `Node1-Garden` rồi gửi RPC cho `Node2-Control` theo relation giữa hai device.
- Ngưỡng `soil_min`, `temp_max` là shared attribute của `Node1-Garden`. RuleChain, Gateway và dashboard riêng cùng đọc một chỗ.

## Thành phần

| Thư mục | Thành phần | Mã | Nền tảng | Tài liệu |
|---|---|---|---|---|
| `Firmware/Sensor_node` | Node 1 – vườn, chỉ đo | T02, T06 | ESP32-S3, PlatformIO | [README](Firmware/Sensor_node/README.md) |
| `Firmware/Bridge` | Bridge ESP-NOW sang USB Serial | T06 | ESP32-S3, PlatformIO | [README](Firmware/Bridge/README.md) |
| `Firmware/Control` | Node 2 – relay quạt, bơm, OTA | T14 | ESP32-S3, PlatformIO | [README](Firmware/Control/README.md) |
| `Firmware/common` | `protocol.h`: gói ESP-NOW dùng chung Node 1 và Bridge | T06 | C++ | chú thích trong file |
| `Gateway` | Gateway core: Serial sang CoreIOT, gửi bù, đồng bộ ngưỡng | T08, T15 | Python 3 | [README](Gateway/README.md) |
| `Dashboard` | Dashboard riêng, phát hiện và ghi log sự kiện | N06 | Python 3 | [README](Dashboard/README.md) |
| `Architecture` | Sơ đồ kiến trúc, luồng demo, linh kiện, chia việc | | HTML | [Architecture.html](Architecture/Architecture.html) |

Phần cấu hình trên CoreIOT (device profile, dashboard, RuleChain, notification: T11, T12, T13) được làm trên giao diện web của CoreIOT.

## Device trên CoreIOT

| Device | Loại | Kết nối | Telemetry | Attribute |
|---|---|---|---|---|
| `Greenhouse-Gateway` | Gateway (tích "Is gateway") | MQTT, token của gateway | | |
| `Node1-Garden` | Sub-device, tự tạo khi Gateway gửi lần đầu | qua Gateway | `temperature`, `humidity`, `soil`, `soil_raw` | shared: `soil_min`, `temp_max` |
| `Node2-Control` | Device thường | MQTT trực tiếp, token riêng | `fan`, `pump`, `current_fw_title`, `current_fw_version`, `fw_state` | shared: `fw_*` (OTA) |

RPC của Node 2: `setFan`, `setPump` (có `duration`, tối đa 60 s), `getFan`, `getPump`. Chi tiết trong [Firmware/Control/README.md](Firmware/Control/README.md).

## Thiết bị phần cứng

| Thiết bị | Dùng cho |
|---|---|
| ESP32-S3 DevKitC-1 (N16R8) x2 | Node 1, Node 2 |
| ESP32-S3 (NodeMCU) | Bridge, cắm USB vào máy chạy Gateway |
| SHT20 RS485 + module TTL-RS485 tự đảo chiều 3,3 V | Node 1: nhiệt độ, độ ẩm không khí |
| Cảm biến độ ẩm đất điện dung v2.0 | Node 1, chân ADC1 |
| Relay 2 kênh 5 V có opto, quạt 5 V, bơm chìm 3–6 V | Node 2 |
| Nguồn 5 V riêng cho bơm | Tránh ESP32 reset khi bơm khởi động |
| PC hoặc Raspberry Pi | Chạy Gateway và Dashboard |

Sơ đồ đấu nối từng node nằm trong README của node đó.

## Cài đặt từ đầu

Làm theo thứ tự, mỗi bước kiểm tra được trước khi sang bước sau.

1. **Node 1:** nạp `Firmware/Sensor_node`, mở Serial Monitor, thấy dòng `[SENSOR] T=... soil=...%`. Hiệu chỉnh cảm biến đất.
2. **Bridge:** nạp `Firmware/Bridge`, cắm vào máy chạy Gateway. Serial Monitor thấy dòng `{"type":"telemetry",...}` mỗi 10 s.
3. **CoreIOT:** tạo device `Greenhouse-Gateway` (tích "Is gateway") và device `Node2-Control`, lấy access token của từng device.
4. **Gateway:** đóng Serial Monitor, điền `Gateway/config.json`, chạy `python main.py`. Trên CoreIOT xuất hiện `Node1-Garden` có số liệu. Tạo shared attribute `soil_min`, `temp_max` cho `Node1-Garden`.
5. **Node 2:** điền `Firmware/Control/include/secrets.h` (WiFi, token `Node2-Control`), nạp firmware. Trên CoreIOT thấy telemetry `fan`, `pump`.
6. **CoreIOT:** tạo relation `Node1-Garden` tới `Node2-Control`, dashboard, RuleChain bật bơm và quạt, notification.
7. **Dashboard riêng:** điền `Dashboard/config.json` (tài khoản CoreIOT), chạy `python main.py`, mở `http://localhost:8080`.

Các lệnh build firmware (trong thư mục của từng firmware):

```bash
pio run                 # build
pio run -t upload       # nạp qua USB
pio device monitor      # xem log, 115200
```

Các chương trình Python cần Python 3.10 trở lên; mỗi thư mục có `requirements.txt` riêng.

## Các luồng demo

| Luồng | Mã | Mô tả | Xem chi tiết |
|---|---|---|---|
| A. Dữ liệu vườn lên dashboard | T02, T06, T08, T15, T11 | Node 1 đo mỗi 10 s, qua Bridge và Gateway lên `Node1-Garden` | Sensor_node, Bridge, Gateway |
| B. Tự tưới khi đất khô | T12, T13 | `soil` < `soil_min`: RuleChain tạo alarm, gửi email, gửi RPC `setPump` 30 s cho Node 2 | Control |
| C. Tự bật quạt khi nóng | T12 | `temperature` > `temp_max`: RuleChain gửi RPC `setFan` cho Node 2 | Control |
| D. Mất Internet rồi có lại | T15 | Gateway lưu telemetry vào SQLite, có mạng thì gửi bù kèm `ts` gốc, biểu đồ không đứt đoạn | Gateway |
| E. Cập nhật firmware OTA | T14 | Upload `.bin` lên CoreIOT, gán cho `Node2-Control`, node tải, kiểm checksum, khởi động lại | Control |
| F. Ghi nhận sự kiện | N06 | Dashboard riêng ghi bơm bật/tắt, vượt ngưỡng, node offline; xem theo ngày | Dashboard |

## Bí mật và file không đưa lên git

| File | Chứa | Mẫu |
|---|---|---|
| `Firmware/Control/include/secrets.h` | WiFi, access token `Node2-Control` | `secrets.example.h` |
| `Gateway/config.json` | Access token của gateway, cổng Serial | `config.example.json` |
| `Dashboard/config.json` | Tài khoản đăng nhập CoreIOT | `config.example.json` |
| `Gateway/gateway.db`, `Dashboard/events.db` | Dữ liệu SQLite cục bộ | tự tạo khi chạy |

## Cấu trúc thư mục

```
greenhouse-iot/
├─ Architecture/Architecture.html   sơ đồ kiến trúc, luồng demo, linh kiện, chia việc
├─ Firmware/
│  ├─ common/protocol.h             gói ESP-NOW dùng chung
│  ├─ Sensor_node/                  Node 1 – vườn
│  ├─ Bridge/                       Bridge ESP-NOW sang Serial
│  └─ Control/                      Node 2 – điều khiển, OTA
├─ Gateway/                         Gateway core (Python)
└─ Dashboard/                       Dashboard riêng N06 (Python)
```
