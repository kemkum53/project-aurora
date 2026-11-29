// Step 4: MAX98357A on I2S (BCLK 15, LRC 16, DIN 17), GAIN and SD unconnected (9 dB, both channels mixed).
// Plays a beep and a short scale at boot, again on 'p'. Volume 0-9 over serial ('0'..'9'), start 4.
// Commands and messages on both USB ports: Serial0 (CH343 "COM") and Serial (native USB, CDC on boot).
#include <ESP_I2S.h>
#include <math.h>

#define LOG(...) do { Serial.printf(__VA_ARGS__); Serial0.printf(__VA_ARGS__); } while (0)

const int BCLK_PIN = 15, LRC_PIN = 16, DIN_PIN = 17;
const int RATE = 16000;

I2SClass i2s;
int volume = 4;   // 0..9 (amp on 3V3 while the 5V pin is unpowered: keep it at 5 or below)

void tone_ms(float hz, int ms) {
  static int16_t buf[2 * 256];
  static float phase = 0;
  float amp = 32767.0f * volume / 9.0f * 0.5f;
  int total = RATE * ms / 1000, done = 0, fade = RATE / 100;   // 10 ms fade in/out, no clicks
  while (done < total) {
    int n = min(256, total - done);
    for (int i = 0; i < n; i++) {
      int k = done + i;
      float env = min(1.0f, min((float)k / fade, (float)(total - k) / fade));
      int16_t v = hz > 0 ? (int16_t)(amp * env * sinf(phase)) : 0;
      phase += 2 * M_PI * hz / RATE;
      if (phase > 2 * M_PI) phase -= 2 * M_PI;
      buf[2 * i] = buf[2 * i + 1] = v;
    }
    i2s.write((uint8_t *)buf, n * 4);
    done += n;
  }
}

void play() {
  LOG("playing, volume %d\n", volume);
  tone_ms(1000, 200);
  tone_ms(0, 300);
  const float scale[] = {523.3, 587.3, 659.3, 698.5, 784.0, 880.0, 987.8, 1046.5};
  for (float f : scale) tone_ms(f, 220);
  tone_ms(0, 200);
  LOG("done\n");
}

void setup() {
  Serial.begin(921600);
  Serial0.begin(921600);
  delay(800);
  i2s.setPins(BCLK_PIN, LRC_PIN, DIN_PIN);
  if (!i2s.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO)) {
    LOG("ERR i2s begin failed\n");
    return;
  }
  LOG("amptest ready: BCLK 15, LRC 16, DIN 17\n");
  play();
}

void loop() {
  int c = Serial.available() ? Serial.read() : Serial0.available() ? Serial0.read() : -1;
  if (c < 0) { tone_ms(0, 20); return; }   // keep feeding silence
  if (c >= '0' && c <= '9') { volume = c - '0'; LOG("volume %d\n", volume); }
  else if (c == 'p') play();
  else if (c == 'v') {
    // Amp SD pin wired to IO7: the board's pull-up from Vin puts ~0.3-0.8 V there when the amp has power, 0 V without.
    // Also read IO15/16/17 as inputs is not possible while I2S drives them, so only SD is measured.
    uint32_t mv = 0;
    for (int i = 0; i < 16; i++) mv += analogReadMilliVolts(7);
    LOG("SD (IO7) %lu mV\n", (unsigned long)(mv / 16));
  }
}
