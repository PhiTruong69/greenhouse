// Relay – Điều khiển relay 2 kênh: quạt và bơm. Kênh nào có giới hạn thời gian sẽ tự tắt.
#pragma once
#include <Arduino.h>

enum RelayId : uint8_t {
  RELAY_FAN = 0,
  RELAY_PUMP = 1,
};

// Đặt cả 2 relay về trạng thái tắt rồi mới cấu hình OUTPUT (tránh kích lúc khởi động).
void relay_begin();

// Bật/tắt một relay. maxOnMs > 0: tự tắt sau khoảng thời gian này (dùng cho bơm).
void relay_set(RelayId id, bool on, uint32_t maxOnMs = 0);

// Gọi lặp trong task: tắt relay đã hết thời gian chạy.
void relay_update();

// Trạng thái hiện tại của một relay.
bool relay_get(RelayId id);
