/*
 * SISK CAN Lab v2.3 - ESP32-C3 + Waveshare SN65HVD230
 * Single image for both ECUs; node number set via USB and stored in NVS.
 * USB: newline-delimited JSON output, ASCII command input.
 * CAN: classical 11-bit 250 kbit/s default, no CAN FD.
 *
 * XIAO D4/GPIO6 -> CAN TX (D), D5/GPIO7 <- CAN RX (R)
 * 3V3 -> transceiver 3.3V; GND -> GND; common GND/CANH/CANL.
 * Termination: 120 ohm ONLY at both physical ends of the CAN bus.
 */

#include <Arduino.h>
#include <Preferences.h>
#include <driver/twai.h>
#include <ctype.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

namespace {
constexpr gpio_num_t CAN_TX = GPIO_NUM_6;
constexpr gpio_num_t CAN_RX = GPIO_NUM_7;
constexpr uint16_t ID_READY = 0x700;
constexpr uint16_t ID_START = 0x702; // ECU1 PREPARE
constexpr uint16_t ID_GO = 0x703;    // ECU2 GO
constexpr uint16_t ID_RESULT = 0x704; // + node - 1
constexpr uint8_t RACE_FRAMES = 24;
constexpr uint8_t MAGIC = 0xA5;
constexpr uint16_t DEFAULT_IDS[2] = {0x100, 0x200};
constexpr uint32_t READY_INTERVAL_MS = 700;
constexpr uint32_t READY_TIMEOUT_MS = 2600;
constexpr uint32_t RESULT_DELAY_MS = 350;

Preferences prefs;
uint8_t node = 0;
uint16_t txId = 0x100;
uint32_t bitRate = 250000;
twai_mode_t twaiMode = TWAI_MODE_NORMAL;
bool twaiInstalled = false;
bool monitorOn = true;
bool ready = false;
bool periodicOn = false;
uint32_t periodMs = 500, lastPeriodMs = 0, lastReadyMs = 0;
uint32_t appRx = 0, appTxQueued = 0, appTxReject = 0, seq = 0;
uint16_t burstRemaining = 0;
uint16_t roundSequence = 0;
uint32_t peerSeenAt[2] = {};
uint16_t peerId[2] = {};
bool peerReady[2] = {};
char cmdBuffer[128] = {};
size_t cmdLen = 0;

enum RacePhase { RACE_IDLE, WAIT_GO, WAIT_DRAIN, RACING };
struct RacePending {
  bool active = false;
  RacePhase phase = RACE_IDLE;
  uint16_t round = 0;
  uint32_t startedMs = 0;
  uint32_t arbBefore = 0, txFailBefore = 0, busBefore = 0, missedBefore = 0;
  uint8_t queued = 0, peerRx = 0;
  uint32_t peerRxMask = 0;
  uint16_t localId = 0, remoteId = 0;
};
RacePending race;


void event(const char *message) {
  Serial.printf("{\"type\":\"event\",\"message\":\"%s\"}\n", message);
}
void error(const char *message) {
  Serial.printf("{\"type\":\"error\",\"message\":\"%s\"}\n", message);
}
const char *modeName() {
  return twaiMode == TWAI_MODE_NORMAL ? "normal" : "listen";
}
const char *stateName(twai_state_t s) {
  switch (s) {
    case TWAI_STATE_STOPPED: return "STOPPED";
    case TWAI_STATE_RUNNING: return "RUNNING";
    case TWAI_STATE_BUS_OFF: return "BUS_OFF";
    case TWAI_STATE_RECOVERING: return "RECOVERING";
    default: return "UNKNOWN";
  }
}

bool getStatus(twai_status_info_t &s) {
  return twaiInstalled && twai_get_status_info(&s) == ESP_OK;
}

bool queueFrame(const twai_message_t &frame) {
  if (!twaiInstalled || twaiMode != TWAI_MODE_NORMAL) {
    ++appTxReject;
    return false;
  }
  if (twai_transmit(&frame, 0) == ESP_OK) {
    ++appTxQueued;
    return true;
  }
  ++appTxReject;
  return false;
}

uint8_t readyMask() {
  uint8_t mask = 0;
  const uint32_t now = millis();
  for (uint8_t i = 0; i < 2; ++i) {
    if (peerReady[i] && (i + 1 == node || now - peerSeenAt[i] < READY_TIMEOUT_MS)) {
      mask |= (1U << i);
    }
  }
  return mask;
}

void setLocalPeer() {
  if (!node) return;
  peerReady[node - 1] = ready;
  peerSeenAt[node - 1] = millis();
  peerId[node - 1] = txId;
}

void sendStatus() {
  twai_status_info_t s = {};
  bool ok = getStatus(s);
  Serial.printf(
      "{\"type\":\"status\",\"node\":%u,\"id\":%u,\"bitrate\":%lu,"
      "\"mode\":\"%s\",\"state\":\"%s\",\"ready\":%s,\"ready_mask\":%u,"
      "\"ids\":[%u,%u],\"race_active\":%s,\"arb_lost\":%lu,\"tec\":%lu,\"rec\":%lu,"
      "\"bus_error\":%lu,\"tx_failed\":%lu,\"rx_missed\":%lu,"
      "\"tx_pending\":%lu,\"rx_pending\":%lu,\"tx_queued\":%lu,"
      "\"tx_reject\":%lu,\"rx_total\":%lu}\n",
      unsigned(node), unsigned(txId), (unsigned long)bitRate, modeName(),
      ok ? stateName(s.state) : "NOT_INSTALLED", ready ? "true" : "false",
      unsigned(readyMask()), unsigned(peerId[0]), unsigned(peerId[1]),
      race.active ? "true" : "false",
      (unsigned long)s.arb_lost_count, (unsigned long)s.tx_error_counter,
      (unsigned long)s.rx_error_counter, (unsigned long)s.bus_error_count,
      (unsigned long)s.tx_failed_count, (unsigned long)s.rx_missed_count,
      (unsigned long)s.msgs_to_tx, (unsigned long)s.msgs_to_rx,
      (unsigned long)appTxQueued, (unsigned long)appTxReject,
      (unsigned long)appRx);
}

void hello() {
  Serial.printf("{\"type\":\"hello\",\"version\":\"2.3\",\"node\":%u,\"id\":%u}\n",
                unsigned(node), unsigned(txId));
  sendStatus();
}

bool installCan() {
  ready = false;
  periodicOn = false;
  burstRemaining = 0;
  race = RacePending{};
  for (uint8_t i = 0; i < 2; ++i) peerReady[i] = false;
  if (twaiInstalled) {
    (void)twai_stop();
    esp_err_t e = twai_driver_uninstall();
    twaiInstalled = false;
    if (e != ESP_OK) { error("TWAI uninstall failed"); return false; }
  }
  twai_general_config_t gen = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX, CAN_RX, twaiMode);
  gen.tx_queue_len = 32;
  gen.rx_queue_len = 128;
  gen.alerts_enabled = TWAI_ALERT_BUS_OFF | TWAI_ALERT_BUS_ERROR |
                       TWAI_ALERT_ARB_LOST | TWAI_ALERT_TX_FAILED |
                       TWAI_ALERT_BUS_RECOVERED;
  twai_filter_config_t filt = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  twai_timing_config_t timing = TWAI_TIMING_CONFIG_250KBITS();
  if (bitRate == 125000) timing = TWAI_TIMING_CONFIG_125KBITS();
  if (bitRate == 500000) timing = TWAI_TIMING_CONFIG_500KBITS();
  if (twai_driver_install(&gen, &timing, &filt) != ESP_OK) {
    error("TWAI install failed"); return false;
  }
  if (twai_start() != ESP_OK) {
    (void)twai_driver_uninstall();
    error("TWAI start failed"); return false;
  }
  twaiInstalled = true;
  event("CAN driver started; READY cleared");
  sendStatus();
  return true;
}

void announceReady() {
  if (!node || !twaiInstalled || twaiMode != TWAI_MODE_NORMAL) return;
  twai_message_t f = {};
  f.identifier = ID_READY + node - 1;
  f.data_length_code = 6;
  f.data[0] = MAGIC;
  f.data[1] = 'R';
  f.data[2] = node;
  f.data[3] = uint8_t(txId >> 8);
  f.data[4] = uint8_t(txId);
  f.data[5] = ready ? 1 : 0;
  (void)queueFrame(f);
  lastReadyMs = millis();
}

bool validIds() {
  return peerId[0] < ID_READY && peerId[1] < ID_READY && peerId[0] != peerId[1];
}

bool autoFrame(uint16_t round) {
  if (!node || txId >= ID_READY) return false;
  twai_message_t f = {};
  f.identifier = txId;
  f.data_length_code = 8;
  const uint32_t value = ++seq;
  f.data[0] = 0xC3;
  f.data[1] = node;
  f.data[2] = uint8_t(round >> 8);
  f.data[3] = uint8_t(round);
  f.data[4] = uint8_t(value >> 24);
  f.data[5] = uint8_t(value >> 16);
  f.data[6] = uint8_t(value >> 8);
  f.data[7] = uint8_t(value);
  return queueFrame(f);
}

// Both nodes queue their own burst. ECU1 requests preparation, ECU2 sends GO
// after draining old traffic. GO is followed immediately by ECU2's data burst.
// ECU1 queues its burst on receiving GO. Exact first-bit simultaneity is not
// assumed: sustained overlap at frame boundaries provides contention.
void initRace(uint16_t round, uint8_t phase) {
  race = RacePending{};
  race.active = true;
  race.phase = static_cast<RacePhase>(phase);
  race.round = round;
  race.localId = txId;
  race.remoteId = peerId[2 - node];
  race.startedMs = millis();
}
void reportStart() {
  Serial.printf("{\"type\":\"race_start\",\"round\":%u,\"coordinator\":1}\n", unsigned(race.round));
}
void abortRace(const char *why) {
  race.active = false;
  race.phase = RACE_IDLE;
  ready = false;
  setLocalPeer();
  twai_status_info_t s = {};
  if (getStatus(s) && s.state == TWAI_STATE_RUNNING && !s.msgs_to_tx) announceReady();
  error(why);
  sendStatus();
}
bool raceControl(uint16_t id, char kind, uint16_t round) {
  twai_message_t f = {};
  f.identifier = id;
  f.data_length_code = 4;
  f.data[0] = MAGIC; f.data[1] = kind;
  f.data[2] = uint8_t(round >> 8); f.data[3] = uint8_t(round);
  return queueFrame(f);
}
void queueRace(bool sendGo) {
  twai_status_info_t s = {};
  if (!getStatus(s) || s.state != TWAI_STATE_RUNNING || s.msgs_to_tx) {
    abortRace("Race: controller not idle"); return;
  }
  race.arbBefore = s.arb_lost_count;
  race.txFailBefore = s.tx_failed_count;
  race.busBefore = s.bus_error_count;
  race.missedBefore = s.rx_missed_count;
  race.startedMs = millis();
  race.phase = RACING;
  if (sendGo && !raceControl(ID_GO, 'G', race.round)) {
    abortRace("Race: GO could not be queued"); return;
  }
  // 24 data frames plus GO fit in the 32-entry TX queue; no USB printing here.
  for (uint8_t i = 0; i < RACE_FRAMES; ++i) {
    twai_message_t f = {};
    f.identifier = race.localId; f.data_length_code = 8;
    f.data[0] = 0xC3; f.data[1] = node;
    f.data[2] = uint8_t(race.round >> 8); f.data[3] = uint8_t(race.round);
    f.data[7] = i; // unique index 0..23; duplicates are not counted on RX
    if (queueFrame(f)) ++race.queued;
    else break;
  }
  reportStart();
  sendStatus();
}
void startRace() {
  if (node != 1 || !ready || twaiMode != TWAI_MODE_NORMAL || !twaiInstalled) {
    error("Only ECU 1 can START; both nodes must be NORMAL and READY"); return;
  }
  if (race.active) { error("Previous race is still in progress"); return; }
  if (readyMask() != 0x03 || !validIds()) { error("Both nodes must be READY with distinct CAN IDs"); return; }
  twai_status_info_t s = {};
  if (!getStatus(s) || s.state != TWAI_STATE_RUNNING || s.msgs_to_tx) {
    error("TX not idle; retry START"); return;
  }
  if (++roundSequence == 0) ++roundSequence;
  initRace(roundSequence, WAIT_GO);
  if (!raceControl(ID_START, 'S', race.round)) { abortRace("PREPARE could not be queued"); return; }
  sendStatus();
}
void printRaceResult(uint16_t round, uint8_t n, uint16_t id, uint32_t lost,
                     uint32_t failed, uint8_t flags, uint8_t rx) {
  Serial.printf("{\"type\":\"race_result\",\"round\":%u,\"node\":%u,\"id\":%u,"
                "\"arb_lost_delta\":%lu,\"tx_failed_delta\":%lu,\"competitor\":true,"
                "\"queued\":%s,\"complete\":%s,\"clean\":%s,\"peer_rx\":%u,\"expected\":%u}\n",
                unsigned(round), unsigned(n), unsigned(id), (unsigned long)lost, (unsigned long)failed,
                (flags & 1) ? "true" : "false", (flags & 2) ? "true" : "false",
                (flags & 4) ? "true" : "false", unsigned(rx), unsigned(RACE_FRAMES));
}
void finalizeRace() {
  if (!race.active) return;
  const uint32_t elapsed = millis() - race.startedMs;
  twai_status_info_t s = {};
  if (!getStatus(s) || s.state != TWAI_STATE_RUNNING) { abortRace("Race: CAN not running"); return; }
  if (race.phase == WAIT_DRAIN && !s.msgs_to_tx) { queueRace(true); return; }
  if (race.phase != RACING) {
    if (elapsed >= 1500) abortRace("Race handshake timeout; set READY again");
    return;
  }
  if (elapsed < RESULT_DELAY_MS || (s.msgs_to_tx && elapsed < 1500)) return;
  const uint32_t deltaArb = s.arb_lost_count - race.arbBefore;
  const uint32_t deltaFail = s.tx_failed_count - race.txFailBefore;
  const bool complete = !s.msgs_to_tx && !deltaFail && race.queued == RACE_FRAMES;
  const bool clean = s.bus_error_count == race.busBefore && s.rx_missed_count == race.missedBefore;
  const uint8_t flags = (race.queued == RACE_FRAMES ? 1 : 0) | (complete ? 2 : 0) | (clean ? 4 : 0);
  printRaceResult(race.round, node, race.localId, deltaArb, deltaFail, flags, race.peerRx);
  twai_message_t f = {};
  f.identifier = ID_RESULT + node - 1;
  f.data_length_code = 8;
  f.data[0] = MAGIC; f.data[1] = 'V';
  f.data[2] = uint8_t(race.round >> 8); f.data[3] = uint8_t(race.round);
  f.data[4] = uint8_t(deltaArb > 255 ? 255 : deltaArb);
  f.data[5] = uint8_t(deltaFail > 255 ? 255 : deltaFail);
  f.data[6] = flags; f.data[7] = race.peerRx;
  if (!s.msgs_to_tx) { if (!queueFrame(f)) error("Race result could not be queued"); }
  else { ready = false; setLocalPeer(); error("Race TX timeout; reset CAN before retry"); }
  race.active = false;
  race.phase = RACE_IDLE;
  // Keep READY for another trial, but do not immediately send a heartbeat.
  lastReadyMs = millis();
  sendStatus();
}

void printFrame(const twai_message_t &f) {
  char dataText[3 * 8 + 1] = {};
  size_t used = 0;
  if (!f.rtr) {
    for (uint8_t i = 0; i < f.data_length_code && i < 8; ++i) {
      int wrote = snprintf(dataText + used, sizeof(dataText) - used,
                           i ? " %02X" : "%02X", unsigned(f.data[i]));
      if (wrote > 0) used += size_t(wrote);
    }
  }
  Serial.printf(
      "{\"type\":\"frame\",\"ts_ms\":%lu,\"id\":%lu,"
      "\"ext\":%s,\"rtr\":%s,\"dlc\":%u,\"data\":\"%s\"}\n",
      (unsigned long)millis(), (unsigned long)f.identifier,
      f.extd ? "true" : "false", f.rtr ? "true" : "false",
      unsigned(f.data_length_code), dataText);
}

void handleFrame(const twai_message_t &f) {
  ++appRx;
  if (!f.extd && !f.rtr && f.data_length_code) {
    if (f.data[0] == MAGIC) {
      if (f.identifier >= ID_READY && f.identifier < ID_READY + 2 && f.data_length_code == 6 && f.data[1] == 'R') {
        const uint8_t n = f.data[2];
        if (n >= 1 && n <= 2 && n != node && f.identifier == uint32_t(ID_READY + n - 1)) {
          peerReady[n - 1] = f.data[5] != 0;
          peerId[n - 1] = (uint16_t(f.data[3]) << 8) | f.data[4];
          peerSeenAt[n - 1] = millis();
        }
      } else if (f.identifier == ID_START && f.data_length_code == 4 && f.data[1] == 'S') {
        if (node == 2 && ready && !race.active && readyMask() == 3 && validIds()) {
          initRace((uint16_t(f.data[2]) << 8) | f.data[3], WAIT_DRAIN);
        }
      } else if (f.identifier == ID_GO && f.data_length_code == 4 && f.data[1] == 'G') {
        if (node == 1 && race.active && race.phase == WAIT_GO && race.round == ((uint16_t(f.data[2]) << 8) | f.data[3])) {
          queueRace(false);
        }
      } else if (f.identifier >= ID_RESULT && f.identifier < ID_RESULT + 2 && f.data_length_code == 8 && f.data[1] == 'V') {
        const uint8_t n = uint8_t(f.identifier - ID_RESULT + 1);
        const uint16_t round = (uint16_t(f.data[2]) << 8) | f.data[3];
        if (n != node && round == race.round && round && race.phase != WAIT_GO && race.phase != WAIT_DRAIN) {
          printRaceResult(round, n, race.remoteId, f.data[4], f.data[5], f.data[6], f.data[7]);
        }
      }
    }
    if (race.active && race.phase == RACING && f.identifier == race.remoteId && f.data_length_code == 8 &&
        f.data[0] == 0xC3 && f.data[1] == 3 - node &&
        ((uint16_t(f.data[2]) << 8) | f.data[3]) == race.round &&
        f.data[4] == 0 && f.data[5] == 0 && f.data[6] == 0 && f.data[7] < RACE_FRAMES) {
      const uint32_t bit = uint32_t(1) << f.data[7];
      if (!(race.peerRxMask & bit)) { race.peerRxMask |= bit; ++race.peerRx; }
    }
  }
  // Suppress per-frame USB output during the time-sensitive trial. Counters still run.
  if (monitorOn && !race.active) printFrame(f);
}

bool parseNum(const char *s, uint8_t base, uint32_t &v) {
  if (!s || !*s || *s == '-') return false;
  char *end = nullptr;
  unsigned long x = strtoul(s, &end, base);
  if (end == s || *end) return false;
  v = uint32_t(x);
  return true;
}

void command(char *input) {
  char *op = strtok(input, " \t");
  if (!op) return;
  char *arg = strtok(nullptr, " \t");
  if (!strcmp(op, "HELLO")) { hello(); return; }
  if (!strcmp(op, "STATUS")) { sendStatus(); return; }
  if (race.active && strcmp(op, "MONITOR")) { error("Race active; wait for result"); return; }
  if (ready && (!strcmp(op, "SEND") || !strcmp(op, "PERIOD") || !strcmp(op, "BURST"))) {
    error("Turn READY OFF before normal transmissions"); return;
  }
  if (!strcmp(op, "NODE")) {
    uint32_t val = 0;
    if (!parseNum(arg, 10, val) || val < 1 || val > 2) { error("NODE 1..2 expected"); return; }
    if (ready) { ready = false; announceReady(); }
    if (node != val) { for (uint8_t i = 0; i < 2; ++i) peerReady[i] = false; }
    node = uint8_t(val);
    txId = DEFAULT_IDS[node - 1];
    prefs.putUChar("node", node);
    setLocalPeer();
    event("Node number saved");
    sendStatus();
    return;
  }
  if (!strcmp(op, "ID")) {
    uint32_t val = 0;
    if (!parseNum(arg, 16, val) || val >= ID_READY) { error("ID must be HEX 000..6FF"); return; }
    if (ready) { ready = false; announceReady(); }
    txId = uint16_t(val);
    setLocalPeer();
    sendStatus();
    return;
  }
  if (!strcmp(op, "READY")) {
    if (!node || twaiMode != TWAI_MODE_NORMAL) { error("Set NODE and NORMAL mode"); return; }
    if (!arg || (strcmp(arg, "ON") && strcmp(arg, "OFF"))) { error("READY ON|OFF expected"); return; }
    if (!strcmp(arg, "ON")) {
      periodicOn = false; burstRemaining = 0;
      twai_status_info_t s = {};
      if (!getStatus(s) || s.state != TWAI_STATE_RUNNING || s.msgs_to_tx) {
        error("Wait for TX to drain, then set READY again"); return;
      }
    }
    ready = !strcmp(arg, "ON");
    setLocalPeer();
    announceReady();
    sendStatus();
    return;
  }
  if (!strcmp(op, "START")) { startRace(); return; }
  if (!strcmp(op, "MONITOR")) {
    if (!arg || (strcmp(arg, "ON") && strcmp(arg, "OFF"))) { error("MONITOR ON|OFF expected"); return; }
    monitorOn = !strcmp(arg, "ON");
    event(monitorOn ? "Monitor ON" : "Monitor OFF");
    return;
  }
  if (!strcmp(op, "SEND")) {
    uint32_t id = 0;
    if (!parseNum(arg, 16, id) || id >= ID_READY) { error("SEND hex-ID [hex bytes]"); return; }
    twai_message_t f = {};
    f.identifier = id;
    char *part = nullptr;
    while ((part = strtok(nullptr, " \t"))) {
      uint32_t v = 0;
      if (f.data_length_code >= 8 || !parseNum(part, 16, v) || v > 255) {
        error("Maximum 8 hex bytes, 00..FF"); return;
      }
      f.data[f.data_length_code++] = uint8_t(v);
    }
    event(queueFrame(f) ? "Frame queued" : "Frame rejected by TX queue");
    return;
  }
  if (!strcmp(op, "PERIOD")) {
    if (arg && !strcmp(arg, "OFF")) { periodicOn = false; event("Periodic OFF"); return; }
    uint32_t ms = 0;
    if (!node || !parseNum(arg, 10, ms) || ms < 10 || ms > 60000) {
      error("PERIOD 10..60000 or OFF expected"); return;
    }
    periodMs = ms;
    lastPeriodMs = millis();
    periodicOn = true;
    event("Periodic ON");
    return;
  }
  if (!strcmp(op, "BURST")) {
    if (arg && !strcmp(arg, "STOP")) { burstRemaining = 0; event("Burst stopped"); return; }
    uint32_t count = 0;
    if (!node || !parseNum(arg, 10, count) || count < 1 || count > 1000) {
      error("BURST 1..1000 or STOP expected"); return;
    }
    burstRemaining = uint16_t(count);
    event("Burst started");
    return;
  }
  if (!strcmp(op, "MODE")) {
    if (!arg || (strcmp(arg, "NORMAL") && strcmp(arg, "LISTEN"))) { error("MODE NORMAL|LISTEN"); return; }
    const twai_mode_t next = !strcmp(arg, "LISTEN") ? TWAI_MODE_LISTEN_ONLY : TWAI_MODE_NORMAL;
    if (twaiMode != next) { twaiMode = next; (void)installCan(); }
    return;
  }
  if (!strcmp(op, "BITRATE")) {
    uint32_t kbps = 0;
    if (!parseNum(arg, 10, kbps) || (kbps != 125 && kbps != 250 && kbps != 500)) {
      error("BITRATE 125|250|500 expected"); return;
    }
    if (kbps * 1000 != bitRate) { bitRate = kbps * 1000; (void)installCan(); }
    return;
  }
  if (!strcmp(op, "RECOVER")) {
    twai_status_info_t s = {};
    if (!getStatus(s) || s.state != TWAI_STATE_BUS_OFF || twai_initiate_recovery() != ESP_OK) {
      error("RECOVER allowed only in BUS_OFF");
    } else event("Recovery started");
    return;
  }
  error("Unknown command");
}

void pollUsb() {
  while (Serial.available()) {
    const char c = char(Serial.read());
    if (c == '\r' || c == '\n') {
      if (cmdLen) {
        cmdBuffer[cmdLen] = 0;
        command(cmdBuffer);
        cmdLen = 0;
      }
    } else if (cmdLen < sizeof(cmdBuffer) - 1) {
      cmdBuffer[cmdLen++] = char(toupper((unsigned char)c));
    } else {
      cmdLen = 0;
      error("Command too long");
    }
  }
}

void pollCan() {
  if (!twaiInstalled) return;
  twai_message_t f = {};
  for (uint8_t k = 0; k < 48 && twai_receive(&f, 0) == ESP_OK; ++k) {
    handleFrame(f);
  }
  uint32_t alerts = 0;
  if (twai_read_alerts(&alerts, 0) == ESP_OK) {
    if (alerts & TWAI_ALERT_BUS_OFF) {
      if (race.active) abortRace("Race aborted: BUS_OFF");
      ready = false;
      periodicOn = false;
      burstRemaining = 0;
      setLocalPeer();
      error("BUS_OFF; fix bus and press Recover");
    }
    if (alerts & TWAI_ALERT_BUS_RECOVERED) {
      if (twai_start() == ESP_OK) event("Bus recovered");
      else error("TWAI restart failed");
    }
  }
}

void pollTasks() {
  const uint32_t now = millis();
  if (ready && now - lastReadyMs >= READY_INTERVAL_MS && !race.active) {
    twai_status_info_t s = {};
    if (getStatus(s) && s.state == TWAI_STATE_RUNNING && !s.msgs_to_tx) announceReady();
  }
  finalizeRace();
  if (periodicOn && !race.active && now - lastPeriodMs >= periodMs) {
    lastPeriodMs = now;
    (void)autoFrame(0);
  }
  if (burstRemaining && !race.active && autoFrame(0)) {
    --burstRemaining;
    if (!burstRemaining) event("Burst queueing finished");
  }
}
} // namespace

void setup() {
  Serial.begin(115200);
  delay(400);
  prefs.begin("sisk-can", false);
  node = prefs.getUChar("node", 0);
  if (node > 2) node = 0;
  if (node) txId = DEFAULT_IDS[node - 1];
  setLocalPeer();
  (void)installCan();
  hello();
}

void loop() {
  pollUsb();
  pollCan();
  pollTasks();
  delay(1);
}
