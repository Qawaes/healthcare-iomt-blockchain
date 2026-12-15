// Non-blocking red LED + buzzer sequencer. No Arduino dependencies (the
// sketch applies the returned levels to the GPIOs), so it is host-tested.
//
// Safety properties (all enforced here, independent of the backend):
//  * hard caps on LED time, beep count and beep length;
//  * a master watchdog turns both outputs OFF after MAX_TOTAL_MS no matter
//    what, so a lost message or a stuck state can never leave the buzzer on;
//  * a new trigger is ignored while an alert is active (no buzzer spam);
//  * millis() rollover safe (unsigned subtraction only).
#pragma once
#include <stdint.h>

class AlertController {
 public:
  static const uint32_t MAX_LED_MS = 10000;
  static const uint8_t MAX_BEEPS = 5;
  static const uint32_t MAX_BEEP_MS = 5000;
  static const uint32_t MIN_PHASE_MS = 50;
  static const uint32_t MAX_TOTAL_MS = 12000;

  AlertController() { cancel(); }

  // Returns true if the alert was accepted (false: busy or invalid).
  bool trigger(uint32_t ledMs, uint8_t beeps, uint32_t beepOnMs,
               uint32_t beepOffMs, uint32_t nowMs) {
    if (active_) return false;
    if (ledMs == 0 && beeps == 0) return false;
    ledMs_ = clamp(ledMs, 0, MAX_LED_MS);
    beeps_ = beeps > MAX_BEEPS ? MAX_BEEPS : beeps;
    onMs_ = clamp(beepOnMs, MIN_PHASE_MS, MAX_BEEP_MS);
    offMs_ = clamp(beepOffMs, MIN_PHASE_MS, MAX_BEEP_MS);
    startMs_ = nowMs;
    active_ = true;
    update(nowMs);
    return true;
  }

  // Call every loop iteration. Updates led()/buzzer().
  void update(uint32_t nowMs) {
    if (!active_) { led_ = false; buzzer_ = false; return; }
    const uint32_t t = nowMs - startMs_;  // rollover safe
    if (t >= MAX_TOTAL_MS) { cancel(); return; }

    led_ = t < ledMs_;

    // Buzzer: beep k occupies [k*(on+off), k*(on+off)+on)
    buzzer_ = false;
    const uint32_t period = onMs_ + offMs_;
    const uint32_t sequenceMs = beeps_ ? (uint32_t)(beeps_ - 1) * period + onMs_ : 0;
    if (beeps_ && t < sequenceMs) {
      buzzer_ = (t % period) < onMs_;
    }

    const uint32_t endMs = ledMs_ > sequenceMs ? ledMs_ : sequenceMs;
    if (t >= endMs) cancel();
  }

  void cancel() {
    active_ = false;
    led_ = false;
    buzzer_ = false;
    ledMs_ = beeps_ = 0;
    onMs_ = offMs_ = 0;
    startMs_ = 0;
  }

  bool led() const { return led_; }
  bool buzzer() const { return buzzer_; }
  bool active() const { return active_; }

 private:
  static uint32_t clamp(uint32_t v, uint32_t lo, uint32_t hi) {
    return v < lo ? lo : (v > hi ? hi : v);
  }
  bool active_, led_, buzzer_;
  uint32_t ledMs_;
  uint8_t beeps_;
  uint32_t onMs_, offMs_, startMs_;
};
