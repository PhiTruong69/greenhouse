# Gateway core (T08 · T15)

Chương trình Python chạy trên PC hoặc Raspberry Pi. Bridge được cắm vào máy này qua USB.

- Đọc telemetry JSON từ **Bridge** qua USB Serial, gửi lên **CoreIOT** dưới tên sub-device `Node1-Garden`.
- Báo node **online/offline**: tự tạo sub-device khi gateway connect, và báo offline nếu node im lặng quá `node_timeout_s` giây.
- **Gửi bù khi mất mạng (T15):** telemetry được lưu vào SQLite, có mạng lại thì gửi kèm `ts` gốc.
- **Đồng bộ ngưỡng (T15):** nhận `soil_min` và `temp_max` từ CoreIOT, lưu xuống SQLite.

Gateway chỉ chuyển dữ liệu **lên**. Quạt và bơm nằm ở Node 2, nhận RPC thẳng từ CoreIOT qua WiFi, không đi qua gateway.

```
Node 1 ──ESP-NOW──▶ Bridge ──USB Serial (JSON)──▶ Gateway (Python) ──MQTT Gateway API──▶ CoreIOT
       ◀─── ACK ──                                                 ◀── shared attributes ──
```

## Cấu trúc

| File | Việc |
|---|---|
| `main.py` | Ghép Bridge với CoreIOT: outbox, thread uplink, ngưỡng, timeout |
| `store.py` | SQLite: bảng `outbox` (telemetry chờ gửi), bảng `settings` (ngưỡng) |
| `bridge_serial.py` | Mở cổng Serial, đọc từng dòng JSON, tự mở lại cổng khi rút/cắm Bridge |
| `coreiot.py` | MQTT Gateway API (`tb-mqtt-client`): connect/disconnect sub-device, telemetry, shared attribute |
| `config.example.json` | Mẫu cấu hình. Copy thành `config.json`, file này không đưa lên git |
| `gateway.service` | systemd service để chạy tự động trên Raspberry Pi |

Gateway dùng 4 thread:
- thread đọc Serial (`on_bridge_message`): chỉ ghi vào SQLite, không bao giờ chờ mạng;
- thread uplink (`uplink_loop`): gửi outbox lên CoreIOT;
- thread MQTT của thư viện (`on_attributes`);
- thread chính, kiểm tra timeout mỗi giây.

Dữ liệu dùng chung giữa các thread được bảo vệ bằng `lock`.

## Cài đặt CoreIOT

1. Vào **Devices → + Add device**, đặt tên ví dụ `Greenhouse-Gateway`, và **tích "Is gateway"**.
2. Copy access token của device gateway này. Lưu ý: đây là token của gateway, không phải token của Node 2.
3. Không cần tạo `Node1-Garden` bằng tay. CoreIOT tự tạo sub-device này lần đầu gateway gửi telemetry, kèm relation từ gateway tới nó.

## Cấu hình (`config.json`)

```json
{
  "serial_port": "COM21",
  "serial_baud": 115200,
  "coreiot_host": "app.coreiot.io",
  "coreiot_port": 1883,
  "gateway_token": "TOKEN_CUA_GATEWAY",
  "device_type": "default",
  "nodes": { "1": "Node1-Garden" },
  "node_timeout_s": 60
}
```

| Khoá | Ý nghĩa |
|---|---|
| `serial_port` | Cổng của Bridge. Windows: `COMxx`. Pi: `/dev/ttyACM0` hoặc đường dẫn `/dev/serial/by-id/...` (ổn định hơn) |
| `device_type` | Device profile CoreIOT gán cho sub-device khi tự tạo |
| `nodes` | Ánh xạ node id trong ESP-NOW sang tên sub-device trên CoreIOT |
| `node_timeout_s` | Không nhận telemetry quá thời gian này thì báo node offline (Node 1 gửi mỗi 10 s) |
| `db_path` | File SQLite, mặc định `gateway.db` trong thư mục Gateway (không đưa lên git) |

## Chạy trên PC (Windows)

```bash
cd Gateway
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy config.example.json config.json   # rồi điền token, cổng COM
python main.py
```

Phải đóng Serial Monitor của PlatformIO trước khi chạy, vì mỗi cổng COM chỉ một chương trình mở được.

Ví dụ log:

```
INFO    coreiot  mqtt connected (rc=0)
INFO    bridge   opened COM21
INFO    gateway  bridge boot, mac 34:85:18:xx:xx:xx, channel 1
INFO    coreiot  Node1-Garden online
INFO    coreiot  threshold Node1-Garden soil_min = 30
INFO    gateway  telemetry Node1-Garden x1 (latest {'temperature': 27.3, 'humidity': 60.1, 'soil': 47, 'soil_raw': 2100})
```

## Chạy trên Raspberry Pi

**Bridge phải cắm USB vào Pi.** Gateway đọc dữ liệu từ Bridge qua cổng Serial, nên Bridge luôn phải nối trực tiếp với máy chạy Gateway. Cổng USB của Pi cũng cấp nguồn cho Bridge. Node 1 và Node 2 không cần nối gì với Pi.

```bash
# trên Pi
sudo usermod -aG dialout $USER        # quyền mở cổng Serial, đăng xuất rồi đăng nhập lại
ls /dev/serial/by-id/                 # tìm cổng của Bridge
cd ~/greenhouse-iot/Gateway
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.json config.json    # điền token, serial_port = /dev/serial/by-id/...
.venv/bin/python main.py              # chạy thử

# chạy tự động khi Pi khởi động (sửa User/đường dẫn trong file nếu khác)
sudo cp gateway.service /etc/systemd/system/
sudo systemctl enable --now gateway
journalctl -u gateway -f              # xem log
```

## T15: gửi bù khi mất mạng

Telemetry luôn đi theo một đường duy nhất, dù có mạng hay không:

```
Bridge ─▶ on_bridge_message ─▶ SQLite outbox ─▶ uplink_loop ─▶ CoreIOT
                                                  │ chỉ xoá khi CoreIOT xác nhận (PUBACK)
                                                  └ mất mạng: dừng gửi, dữ liệu nằm lại
```

- Mỗi bản ghi mang `ts`, là thời điểm gateway nhận dữ liệu từ Bridge. Khi gửi bù, CoreIOT đặt từng điểm đúng vị trí trên trục thời gian, nên biểu đồ không bị đứt đoạn.
- Dữ liệu được gửi theo thứ tự cũ nhất trước, mỗi lượt 50 bản ghi.
- Nếu một gói gửi đi mà mất mạng trước khi có xác nhận, gói đó được gửi lại. Điểm trùng `ts` sẽ ghi đè lên nhau trên CoreIOT, nên không sinh dữ liệu trùng.
- Gateway phát hiện mất mạng sau khoảng 45 s (MQTT keepalive 30 s). Trong khoảng này dữ liệu vẫn nằm trong SQLite, không bị mất.
- Tắt gateway trong lúc mất mạng cũng không mất dữ liệu: lần chạy sau, gateway gửi tiếp phần còn tồn.

**Lưu ý cho RuleChain (TV5):** dữ liệu gửi bù cũng đi qua RuleChain như dữ liệu mới. Các luật bật bơm và quạt phải bỏ qua bản tin cũ, nếu không, Node 2 có thể bật bơm theo số liệu đo từ lúc mất mạng. Trong script filter, kiểm tra:

```js
return Date.now() - Number(metadata.ts) < 60000;
```

### Demo luồng D

1. Gateway đang chạy, dashboard hiển thị dữ liệu bình thường.
2. Ngắt Internet của máy gateway: rút dây mạng hoặc tắt WiFi. Sau khoảng 45 s, log hiện `offline, buffered ... (N pending)`, và N tăng dần mỗi 10 s.
3. Đợi 1–2 phút rồi bật mạng lại. Log hiện `mqtt connected`, rồi `telemetry Node1-Garden xN`.
4. Trên dashboard, chọn khung thời gian bao trùm lúc mất mạng: biểu đồ liền mạch, không có khoảng trống.

## T15: đồng bộ ngưỡng

**Tạo ngưỡng trên CoreIOT:** mở `Node1-Garden`, vào tab **Attributes**, chọn **Shared attributes**, bấm **+** và thêm:

| Key | Kiểu | Ví dụ |
|---|---|---|
| `soil_min` | Integer | `30` (%) |
| `temp_max` | Double | `32` (°C) |

Gateway lấy các giá trị này theo hai cách:
- **Khi sub-device online:** gateway gửi yêu cầu lấy giá trị hiện tại.
- **Khi bạn sửa giá trị trên CoreIOT:** CoreIOT đẩy giá trị mới xuống ngay.

Mỗi lần nhận, gateway lưu vào SQLite và in log `threshold Node1-Garden soil_min = 30`. Lúc khởi động, gateway in lại ngưỡng của lần chạy trước.

RuleChain đọc cùng các attribute này, qua node *originator attributes* với shared attribute `soil_min` và `temp_max`. Nhờ vậy, cloud và gateway luôn dùng chung một ngưỡng.

Gateway không tự điều khiển theo ngưỡng. Bơm và quạt nằm ở Node 2 (nối thẳng CoreIOT qua WiFi), nên khi gateway mất mạng thì không có đường nào để gateway ra lệnh cho Node 2. Bản ngưỡng lưu ở gateway dùng để ghi log và đối chiếu.
