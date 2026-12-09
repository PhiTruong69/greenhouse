#include "Relay.h"
#include "control_config.h"

static const uint8_t pins[2]  = {PIN_RELAY_FAN, PIN_RELAY_PUMP};
static const char   *names[2] = {"fan", "pump"};
static bool     state[2]   = {false, false};
static uint32_t onSinceMs[2] = {0, 0};
static uint32_t maxOn[2]   = {0, 0};  // 0 = không giới hạn

void relay_begin() {
  for (uint8_t pin : pins) {
    digitalWrite(pin, !RELAY_ON_LEVEL);
    pinMode(pin, OUTPUT);
  }
}

void relay_set(RelayId id, bool on, uint32_t maxOnMs) {
  state[id] = on;
  onSinceMs[id] = millis();
  maxOn[id] = on ? maxOnMs : 0;
  digitalWrite(pins[id], on ? RELAY_ON_LEVEL : !RELAY_ON_LEVEL);
  if (on && maxOnMs) Serial.printf("[RELAY] %s ON (%lu s)\n", names[id], (unsigned long)(maxOnMs / 1000));
  else Serial.printf("[RELAY] %s %s\n", names[id], on ? "ON" : "OFF");
}

void relay_update() {
  for (uint8_t i = 0; i < 2; i++) {
    if (state[i] && maxOn[i] && millis() - onSinceMs[i] >= maxOn[i]) relay_set((RelayId)i, false);
  }
}

bool relay_get(RelayId id) { return state[id]; }
