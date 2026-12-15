// Portable pulse detector for an ANALOG pulse sensor (HW-827 / PulseSensor
// style). No Arduino dependencies, so it is unit-tested on the host
// (firmware/tests/run_tests.sh).
//
// Method: adaptive peak/trough tracking, threshold at ~60 % of the swing,
// rising-edge beat detection with a refractory period, inter-beat-interval
// (IBI) plausibility gate (30-220 BPM) and a consistency check against the
// median of recent IBIs. A BPM value is only reported when the signal has a
// credible amplitude and several consistent beats have been seen. It is NOT
// clinically validated: motion, pressure, ambient light and cold fingers all
// degrade it. Values are indications for a prototype, not for diagnosis.
#pragma once
#include <stdint.h>

class PulseDetector {
 public:
  enum Status : uint8_t {
    NO_SIGNAL = 0,   // flat/saturated/disconnected input
    SEARCHING = 1,   // signal present, not enough consistent beats yet
    VALID = 2,       // consistent rhythm; bpm() is usable
    UNSTABLE = 3,    // beats seen but irregular (rejected)
  };

  static const int ADC_MAX = 4095;
  static const int MIN_AMPLITUDE = 60;         // counts (12-bit) peak-to-trough
  static const int FLOOR_COUNTS = 8;           // <= : likely disconnected (GND)
  static const int CEIL_COUNTS = 4087;         // >= : saturated / floating high
  static const int RAIL_CONFIRM_SAMPLES = 20;  // 100 ms of rail readings = real fault
  static const uint32_t MIN_IBI_MS = 240;      // 250 BPM
  static const uint32_t MAX_IBI_MS = 2400;     // 25 BPM
  static const uint32_t SIGNAL_LOST_MS = 4000; // no beat -> invalid
  static const int IBI_HISTORY = 6;
  static const int MIN_BEATS_FOR_VALID = 3;    // consistent IBIs required
  static const int CONSISTENCY_PERCENT = 35;   // IBI within +/-35 % of median

  PulseDetector() { reset(); }

  void reset() {
    peak_ = 0;
    trough_ = ADC_MAX;
    threshold_ = ADC_MAX / 2;
    amplitude_ = 0;
    above_ = false;
    lastBeatMs_ = 0;
    haveBeat_ = false;
    ibiCount_ = 0;
    ibiHead_ = 0;
    badStreak_ = 0;
    cleanBeats_ = 0;
    decayCounter_ = 0;
    smSum_ = 0; smHead_ = 0; smFill_ = 0; railRun_ = 0;
    for (int i = 0; i < 4; i++) sm_[i] = 0;
    status_ = NO_SIGNAL;
    bpm_ = 0;
    lastSampleMs_ = 0;
    lastRailMs_ = 0;
    started_ = false;
  }

  // Feed one ADC sample (0..4095). Call at a steady 100-250 Hz.
  void addSample(int raw, uint32_t nowMs) {
    // ESP32 ADC readings occasionally glitch to 0 or 4095 (worse while the
    // Wi-Fi radio transmits). A genuine disconnect/saturation persists, so
    // only a run of RAIL_CONFIRM_SAMPLES rail readings invalidates; a lone
    // glitch is ignored and must not reset the beat history.
    if (raw <= FLOOR_COUNTS || raw >= CEIL_COUNTS) {
      if (++railRun_ >= RAIL_CONFIRM_SAMPLES) invalidate(NO_SIGNAL);
      return;
    }
    railRun_ = 0;

    // 4-sample moving average (20 ms at 200 Hz) removes ADC/mains jitter.
    smSum_ -= sm_[smHead_];
    sm_[smHead_] = raw;
    smSum_ += raw;
    smHead_ = (smHead_ + 1) & 3;
    if (smFill_ < 4) smFill_++;
    const int sample = smSum_ / smFill_;
    if (!started_) {
      started_ = true;
      lastRailMs_ = nowMs;
      peak_ = sample;
      trough_ = sample;
    }
    lastSampleMs_ = nowMs;

    // Peak/trough tracking with slow decay toward the current signal so the
    // threshold follows baseline wander.
    if (sample > peak_) peak_ = sample;
    if (sample < trough_) trough_ = sample;
    decayCounter_++;
    if (decayCounter_ >= 50) {  // ~0.25 s at 200 Hz
      decayCounter_ = 0;
      peak_ -= (peak_ - sample) / 8;
      trough_ += (sample - trough_) / 8;
    }
    amplitude_ = peak_ - trough_;
    threshold_ = trough_ + (amplitude_ * 6) / 10;

    if (amplitude_ < MIN_AMPLITUDE) {
      // Not enough pulsatile swing: finger off, or only noise.
      above_ = false;
      if (status_ == VALID) expireIfLost(nowMs);
      if (status_ != VALID) status_ = NO_SIGNAL;
      return;
    }

    // Hysteresis band avoids double counting on a noisy rising edge.
    const int hysteresis = amplitude_ / 10;
    if (!above_ && sample >= threshold_ + hysteresis) {
      above_ = true;
      onBeat(nowMs);
    } else if (above_ && sample <= threshold_ - hysteresis) {
      above_ = false;
    }

    if (status_ == VALID) expireIfLost(nowMs);
    else if (status_ == NO_SIGNAL) status_ = SEARCHING;
  }

  // Call periodically even without samples (e.g. before sending) so a lost
  // signal expires the value.
  void tick(uint32_t nowMs) { expireIfLost(nowMs); }

  bool hasValidBpm(uint32_t nowMs) {
    expireIfLost(nowMs);
    return status_ == VALID && bpm_ > 0;
  }
  int bpm() const { return bpm_; }
  Status status() const { return status_; }
  int amplitude() const { return amplitude_; }

 private:
  static uint32_t elapsed(uint32_t now, uint32_t then) { return now - then; }  // rollover-safe

  void invalidate(Status why) {
    status_ = why;
    bpm_ = 0;
    haveBeat_ = false;
    ibiCount_ = 0;
    ibiHead_ = 0;
    badStreak_ = 0;
    cleanBeats_ = 0;
    above_ = false;
    // Re-learn the range after a rail event.
    peak_ = 0;
    trough_ = ADC_MAX;
    amplitude_ = 0;
  }

  void expireIfLost(uint32_t nowMs) {
    if (haveBeat_ && elapsed(nowMs, lastBeatMs_) > SIGNAL_LOST_MS) {
      bpm_ = 0;
      haveBeat_ = false;
      ibiCount_ = 0;
      ibiHead_ = 0;
      cleanBeats_ = 0;
      status_ = SEARCHING;
    }
  }

  static int medianOf(const uint32_t* v, int n) {
    uint32_t tmp[IBI_HISTORY];
    for (int i = 0; i < n; i++) tmp[i] = v[i];
    for (int i = 1; i < n; i++) {  // insertion sort (n <= 6)
      uint32_t key = tmp[i];
      int j = i - 1;
      while (j >= 0 && tmp[j] > key) { tmp[j + 1] = tmp[j]; j--; }
      tmp[j + 1] = key;
    }
    return (int)tmp[n / 2];
  }

  void onBeat(uint32_t nowMs) {
    if (!haveBeat_) {
      haveBeat_ = true;
      lastBeatMs_ = nowMs;
      return;
    }
    const uint32_t ibi = elapsed(nowMs, lastBeatMs_);
    if (ibi < MIN_IBI_MS) {
      // Faster than 220 BPM: noise, a double trigger, or an impossible rate.
      // Do not move the reference beat (that would alias a 300 BPM signal
      // into a plausible 150 BPM). Require a clean run before reporting.
      cleanBeats_ = 0;
      bpm_ = 0;
      status_ = UNSTABLE;
      return;
    }
    lastBeatMs_ = nowMs;
    if (ibi > MAX_IBI_MS) {        // too slow / missed beats: restart
      ibiCount_ = 0;
      ibiHead_ = 0;
      bpm_ = 0;
      status_ = SEARCHING;
      return;
    }

    if (ibiCount_ >= 3) {
      const int med = medianOf(ibis_, ibiCount_);
      const int lo = med - (med * CONSISTENCY_PERCENT) / 100;
      const int hi = med + (med * CONSISTENCY_PERCENT) / 100;
      if ((int)ibi < lo || (int)ibi > hi) {
        // Outlier (a missed or doubled beat from a finger twitch): skip it
        // and keep the last good BPM. Only a RUN of outliers means a different
        // rhythm or noise, so then restart rather than report a blend.
        if (++badStreak_ >= 3) {
          ibiCount_ = 0;
          ibiHead_ = 0;
          bpm_ = 0;
          badStreak_ = 0;
          cleanBeats_ = 0;
          status_ = UNSTABLE;
        }
        return;
      }
    }
    badStreak_ = 0;
    if (cleanBeats_ < 1000) cleanBeats_++;
    ibis_[ibiHead_] = ibi;
    ibiHead_ = (ibiHead_ + 1) % IBI_HISTORY;
    if (ibiCount_ < IBI_HISTORY) ibiCount_++;

    if (ibiCount_ >= MIN_BEATS_FOR_VALID && cleanBeats_ >= MIN_BEATS_FOR_VALID) {
      const int med = medianOf(ibis_, ibiCount_);
      if (med > 0) {
        const int candidate = (int)(60000UL / (uint32_t)med);
        if (candidate >= 30 && candidate <= 220) {
          bpm_ = candidate;
          status_ = VALID;
          return;
        }
      }
    }
    status_ = SEARCHING;
    bpm_ = 0;
  }

  int peak_, trough_, threshold_, amplitude_;
  bool above_;
  uint32_t lastBeatMs_;
  bool haveBeat_;
  uint32_t ibis_[IBI_HISTORY];
  int ibiCount_, ibiHead_, badStreak_;
  Status status_;
  int bpm_;
  uint32_t lastSampleMs_, lastRailMs_;
  bool started_;
  int decayCounter_;
  int cleanBeats_;
  int sm_[4];
  int smSum_, smHead_, smFill_, railRun_;
};
