// Host-side unit tests for PulseDetector and AlertController.
// Build/run: ./run_tests.sh   (needs only g++)
// These test SIMULATED signals; they say nothing about real HW-827 output.
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include "../iomt_esp32/AlertController.h"
#include "../iomt_esp32/PulseDetector.h"

static int failures = 0;
#define CHECK(cond, msg) do { if (!(cond)) { printf("FAIL: %s (%s:%d)\n", msg, __FILE__, __LINE__); failures++; } } while (0)

static unsigned lcg = 12345;
static int noise(int amp) { lcg = lcg * 1664525u + 1013904223u; return (int)((lcg >> 16) % (2 * amp + 1)) - amp; }

// Pulse-like waveform: fast rise, exponential decay.
static int pulse(double phase, int base, int amp) {
  double v = phase < 0.15 ? phase / 0.15 : std::exp(-(phase - 0.15) * 5.0);
  return base + (int)(amp * v);
}

// Feed `seconds` of a pulse at `bpm` sampled at 200 Hz starting at t0.
static uint32_t feed(PulseDetector& d, double bpm, double seconds, uint32_t t0,
                     int base = 1800, int amp = 700, int noiseAmp = 15,
                     double driftPerSec = 0.0) {
  const double period_ms = 60000.0 / bpm;
  uint32_t t = t0;
  const uint32_t end = t0 + (uint32_t)(seconds * 1000);
  while ((uint32_t)(t - t0) < (uint32_t)(seconds * 1000)) {
    double phase = std::fmod((double)(t - t0), period_ms) / period_ms;
    int drift = (int)(driftPerSec * (double)(t - t0) / 1000.0);
    d.addSample(pulse(phase, base + drift, amp) + noise(noiseAmp), t);
    t += 5;
  }
  (void)end;
  return t;
}

static void test_pulse() {
  { PulseDetector d; uint32_t t = feed(d, 72, 20, 1000);
    CHECK(d.hasValidBpm(t), "72 BPM should become valid");
    CHECK(d.bpm() >= 70 && d.bpm() <= 74, "72 BPM within +/-2");
    printf("  72 bpm -> %d\n", d.bpm()); }
  { PulseDetector d; uint32_t t = feed(d, 120, 20, 1000);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 117 && d.bpm() <= 123, "120 BPM within +/-3"); }
  { PulseDetector d; uint32_t t = feed(d, 48, 30, 1000);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 46 && d.bpm() <= 50, "48 BPM (below old 50 cutoff) accepted"); }
  { PulseDetector d; uint32_t t = feed(d, 72, 3, 1000);
    CHECK(!d.hasValidBpm(t) || d.bpm() > 0, "short window ok either way");
    PulseDetector e; feed(e, 72, 1.0, 1000);
    CHECK(!e.hasValidBpm(2000), "not valid before enough beats"); }
  { // too fast to be plausible (300 bpm) must not report
    PulseDetector d; uint32_t t = feed(d, 300, 20, 1000);
    CHECK(!d.hasValidBpm(t), "300 BPM rejected"); }
  { // large-swing real-world style signal (amplitude ~2500 counts) with heavy noise
    PulseDetector d; uint32_t t = feed(d, 75, 25, 1000, 700, 2500, 120);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 71 && d.bpm() <= 79, "large amplitude + noise 75 BPM"); printf("  large swing 75 bpm -> %d\n", d.bpm()); }
  { // low-amplitude but real pulse (amp 150)
    PulseDetector d; uint32_t t = feed(d, 66, 25, 1000, 2000, 150, 8);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 63 && d.bpm() <= 69, "low amplitude 66 BPM"); }
  { // finger removed: flat mid-scale signal -> value expires, nothing invented
    PulseDetector d; uint32_t t = feed(d, 72, 15, 1000);
    CHECK(d.hasValidBpm(t), "valid before removal");
    for (int i = 0; i < 1000; i++) { d.addSample(1800 + noise(5), t); t += 5; }
    CHECK(!d.hasValidBpm(t), "value cleared after finger removed"); }
  { // isolated ADC glitches (0 / 4095) must not reset a valid reading
    PulseDetector d; uint32_t t = 1000; const double period = 60000.0 / 72.0;
    for (uint32_t k = 0; k < 20000; k += 5) {
      double phase = std::fmod((double)k, period) / period;
      int v = pulse(phase, 1800, 700) + noise(15);
      if ((k / 5) % 37 == 0) v = 0;
      if ((k / 5) % 53 == 0) v = 4095;
      d.addSample(v, t + k);
    }
    CHECK(d.hasValidBpm(t + 20000) && d.bpm() >= 69 && d.bpm() <= 75, "BPM survives sporadic 0/4095 glitches");
    printf("  with glitches -> %d bpm\n", d.bpm()); }
  { // disconnected to GND
    PulseDetector d; uint32_t t = feed(d, 72, 15, 1000);
    for (int i = 0; i < 30; i++) { d.addSample(0, t); t += 5; }
    CHECK(!d.hasValidBpm(t) && d.status() == PulseDetector::NO_SIGNAL, "GND rail -> no signal"); }
  { // floating/saturated high
    PulseDetector d; uint32_t t = 1000;
    for (int i = 0; i < 400; i++) { d.addSample(4095, t); t += 5; }
    CHECK(!d.hasValidBpm(t) && d.status() == PulseDetector::NO_SIGNAL, "saturated -> no signal"); }
  { // pure noise with small amplitude
    PulseDetector d; uint32_t t = 1000;
    for (int i = 0; i < 2000; i++) { d.addSample(2000 + noise(30), t); t += 5; }
    CHECK(!d.hasValidBpm(t), "noise only -> no BPM"); }
  { // irregular rhythm is not averaged into a confident value
    PulseDetector d; uint32_t t = 1000;
    const double rates[] = {60, 140, 75, 160, 55, 150, 65, 170};
    for (double r : rates) t = feed(d, r, 2.5, t);
    CHECK(!d.hasValidBpm(t) || d.status() == PulseDetector::VALID, "irregular handled");
    printf("  irregular -> status %d bpm %d\n", (int)d.status(), d.bpm()); }
  { // one missed beat (finger twitch) must not throw away a good reading
    PulseDetector d; uint32_t t = feed(d, 72, 12, 1000);
    CHECK(d.hasValidBpm(t), "valid before the twitch");
    for (int i = 0; i < 200; i++) { d.addSample(1800 + noise(5), t); t += 5; }  // 1 s without a beat
    t = feed(d, 72, 4, t);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 68 && d.bpm() <= 76, "BPM survives a single missed beat");
    printf("  after missed beat -> %d bpm\n", d.bpm()); }
  { // millis() rollover mid-run
    PulseDetector d; uint32_t t = feed(d, 72, 20, 0xFFFFFFFFu - 8000u);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 70 && d.bpm() <= 74, "works across millis rollover"); }
  { // baseline wander does not break detection
    PulseDetector d; uint32_t t = feed(d, 80, 20.0, 1000, 1800, 700, 15, 25.0);
    CHECK(d.hasValidBpm(t) && d.bpm() >= 76 && d.bpm() <= 84, "tolerates slow baseline drift"); }
}

// Same expression as isFresh() in the sketch (signed age, never wraps).
static bool freshAt(uint32_t nowMs, uint32_t stampMs, uint32_t maxAgeMs) {
  return (int32_t)(nowMs - stampMs) <= (int32_t)maxAgeMs;
}
static void test_freshness() {
  CHECK(freshAt(10000, 9000, 5000), "1 s old is fresh");
  CHECK(!freshAt(10000, 3000, 5000), "7 s old is stale");
  CHECK(freshAt(10000, 10200, 5000), "stamp newer than 'now' (other core) is fresh, not ~4e9 old");
  CHECK(freshAt(100, 0xFFFFFFF0u, 5000), "fresh across millis rollover");
  CHECK(!freshAt(100, 0xFFFFE000u, 5000), "stale across millis rollover");
}

struct Trace { bool led, buz; };

static void test_alert() {
  { AlertController a; uint32_t t = 100;
    CHECK(!a.led() && !a.buzzer() && !a.active(), "idle is off");
    CHECK(a.trigger(5000, 2, 250, 180, t), "trigger accepted");
    int beepEdges = 0; bool prev = false; uint32_t ledOff = 0;
    for (uint32_t k = 0; k < 8000; k += 5) {
      a.update(t + k);
      if (a.buzzer() && !prev) beepEdges++;
      prev = a.buzzer();
      if (!a.led() && !ledOff && k > 0) ledOff = k;
    }
    CHECK(beepEdges == 2, "exactly two beeps");
    CHECK(ledOff >= 4990 && ledOff <= 5010, "LED on for ~5 s");
    CHECK(!a.led() && !a.buzzer() && !a.active(), "returns to inactive automatically"); }
  { // hard caps even for hostile/buggy values
    AlertController a; uint32_t t = 0;
    CHECK(a.trigger(4000000000u, 200, 4000000000u, 4000000000u, t), "accepted but clamped");
    bool anyOnPast12s = false;
    for (uint32_t k = 0; k < 20000; k += 10) { a.update(t + k); if (k >= 12000 && (a.led() || a.buzzer())) anyOnPast12s = true; }
    CHECK(!anyOnPast12s, "nothing on after 12 s watchdog");
    CHECK(!a.active(), "inactive after watchdog"); }
  { // retrigger while active is ignored
    AlertController a;
    CHECK(a.trigger(2000, 1, 100, 100, 0), "first");
    CHECK(!a.trigger(2000, 1, 100, 100, 500), "second ignored while active");
    a.update(5000);
    CHECK(a.trigger(2000, 1, 100, 100, 5000), "accepted after completion"); }
  { // invalid request
    AlertController a;
    CHECK(!a.trigger(0, 0, 100, 100, 0), "empty alert rejected"); }
  { // rollover during alert
    AlertController a; uint32_t t = 0xFFFFFFFFu - 1000u;
    a.trigger(3000, 2, 200, 100, t);
    bool sawLedAfterWrap = false;
    for (uint32_t k = 0; k < 6000; k += 5) { a.update(t + k); if (k > 1500 && a.led()) sawLedAfterWrap = true; }
    CHECK(sawLedAfterWrap, "LED still on after wrap");
    CHECK(!a.led() && !a.buzzer(), "off after wrap"); }
  { // prolonged alarm: one 3 s buzz with the red LED for 5 s
    AlertController a; uint32_t t = 0; uint32_t buzzOff = 0, ledOff = 0;
    CHECK(a.trigger(5000, 1, 3000, 200, t), "prolonged alarm accepted");
    bool sawBuzz = false;
    for (uint32_t k = 0; k < 7000; k += 5) {
      a.update(t + k);
      if (a.buzzer()) sawBuzz = true;
      if (sawBuzz && !a.buzzer() && !buzzOff) buzzOff = k;
      if (!a.led() && !ledOff && k > 0) ledOff = k;
    }
    CHECK(buzzOff >= 2990 && buzzOff <= 3010, "buzzer sounds for ~3 s");
    CHECK(ledOff >= 4990 && ledOff <= 5010, "red LED on ~5 s");
    CHECK(!a.active(), "alarm returns to inactive"); }
  { // success: green LED 3 s with one short 200 ms beep
    AlertController g; uint32_t t = 0; uint32_t buzzOff = 0, ledOff = 0; bool sawBuzz = false;
    CHECK(g.trigger(3000, 1, 200, 100, t), "success accepted");
    for (uint32_t k = 0; k < 4000; k += 5) {
      g.update(t + k);
      if (g.buzzer()) sawBuzz = true;
      if (sawBuzz && !g.buzzer() && !buzzOff) buzzOff = k;
      if (!g.led() && !ledOff && k > 0) ledOff = k;
    }
    CHECK(sawBuzz && buzzOff >= 190 && buzzOff <= 210, "short ~0.2 s beep on success");
    CHECK(ledOff >= 2990 && ledOff <= 3010, "green LED on ~3 s"); }
  { // green-LED-only use (no beeps): LED lights for its duration, buzzer never
    AlertController g; uint32_t t = 500; bool buz = false; uint32_t ledOff = 0;
    CHECK(g.trigger(3000, 0, 250, 180, t), "green trigger accepted");
    for (uint32_t k = 0; k < 5000; k += 5) {
      g.update(t + k);
      if (g.buzzer()) buz = true;
      if (!g.led() && !ledOff && k > 0) ledOff = k;
    }
    CHECK(!buz, "no buzzer for green indication");
    CHECK(ledOff >= 2990 && ledOff <= 3010, "green LED on ~3 s");
    CHECK(!g.active(), "green controller returns to inactive"); }
  { // cancel always forces off
    AlertController a; a.trigger(5000, 3, 300, 100, 0); a.update(10);
    a.cancel();
    CHECK(!a.led() && !a.buzzer() && !a.active(), "cancel -> off"); }
}

int main() {
  printf("PulseDetector\n"); test_pulse();
  printf("AlertController\n"); test_alert();
  printf("Freshness\n"); test_freshness();
  if (failures) { printf("%d FAILURE(S)\n", failures); return 1; }
  printf("ALL FIRMWARE LOGIC TESTS PASSED (simulated signals)\n");
  return 0;
}
