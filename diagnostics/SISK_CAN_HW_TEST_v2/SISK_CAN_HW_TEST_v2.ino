// XIAO ESP32-C3 / VP230 diagnostic, isolated lab bench only.
// USB Serial 115200. GPIO6=D4 (TXD), GPIO7=D5 (RXD).
// P: dominant for 2 s; R: release/report; T: one TWAI no-ACK self-test.
// Verify wiring first: GPIO6 -> IC pin 1, GPIO7 <- IC pin 4.
#include <Arduino.h>
#include <driver/twai.h>
constexpr int CAN_TX_PIN = 6, CAN_RX_PIN = 7;
uint32_t until = 0, lastReport = 0;
bool pulse = false;
void gpioMode() {
  pinMode(CAN_RX_PIN, INPUT);
  pinMode(CAN_TX_PIN, OUTPUT);
  digitalWrite(CAN_TX_PIN, HIGH);
  pulse = false;
}
void report() {
  Serial.printf("GPIO6 TX=%d | GPIO7 RX=%d\n", digitalRead(CAN_TX_PIN), digitalRead(CAN_RX_PIN));
}
void selfTest() {
  digitalWrite(CAN_TX_PIN, HIGH); pulse = false;
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT(GPIO_NUM_6, GPIO_NUM_7, TWAI_MODE_NO_ACK);
  g.tx_queue_len = 1; g.rx_queue_len = 4;
  g.alerts_enabled = TWAI_ALERT_TX_SUCCESS | TWAI_ALERT_TX_FAILED | TWAI_ALERT_BUS_ERROR;
  twai_timing_config_t t = TWAI_TIMING_CONFIG_250KBITS();
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  esp_err_t e = twai_driver_install(&g, &t, &f);
  if (e != ESP_OK) { Serial.printf("Install error: %d\n", int(e)); gpioMode(); return; }
  e = twai_start();
  if (e != ESP_OK) { Serial.printf("Start error: %d\n", int(e)); twai_driver_uninstall(); gpioMode(); return; }
  twai_message_t m = {}; m.identifier = 0x123; m.data_length_code = 2;
  m.data[0] = 0xA5; m.data[1] = 0x5A; m.self = 1; m.ss = 1;
  e = twai_transmit(&m, 0);
  Serial.printf("Queue: %s (%d)\n", e == ESP_OK ? "OK" : "FAIL", int(e));
  uint32_t alerts = 0, a = 0;
  twai_message_t rx = {}; bool got = false;
  uint32_t start = millis();
  while (millis() - start < 400) {
    if (twai_read_alerts(&a, 0) == ESP_OK) alerts |= a;
    if (twai_receive(&rx, 0) == ESP_OK && rx.identifier == 0x123 && !rx.extd && !rx.rtr && rx.data_length_code == 2 && rx.data[0] == 0xA5 && rx.data[1] == 0x5A) got = true;
    delay(1);
  }
  twai_status_info_t s = {};
  twai_get_status_info(&s);
  Serial.printf("TX_SUCCESS=%d TX_FAILED=%d SELF_RX=%d TEC=%lu REC=%lu BUS_ERROR=%lu PENDING=%lu\n", !!(alerts & TWAI_ALERT_TX_SUCCESS), !!(alerts & TWAI_ALERT_TX_FAILED), got, (unsigned long)s.tx_error_counter, (unsigned long)s.rx_error_counter, (unsigned long)s.bus_error_count, (unsigned long)s.msgs_to_tx);
  Serial.println((e == ESP_OK && (alerts & TWAI_ALERT_TX_SUCCESS) && got) ? "SELF TEST PASS" : "SELF TEST FAIL");
  twai_stop(); twai_driver_uninstall(); gpioMode();
}
void setup() {
  Serial.begin(115200); gpioMode(); delay(300);
  Serial.println("SISK HW TEST: P=2s dominant, R=release, T=TWAI self-test (isolated node)");
}
void loop() {
  if (pulse && int32_t(millis() - until) >= 0) { digitalWrite(CAN_TX_PIN, HIGH); pulse = false; report(); }
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 'P' || c == 'p') { digitalWrite(CAN_TX_PIN, LOW); pulse = true; until = millis() + 2000; delay(2); report(); }
    if (c == 'R' || c == 'r') { digitalWrite(CAN_TX_PIN, HIGH); pulse = false; delay(2); report(); }
    if (c == 'T' || c == 't') { selfTest(); }
  }
  if (millis() - lastReport >= 250) { lastReport = millis(); report(); }
  delay(1);
}
