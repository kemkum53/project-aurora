// Step 3: the two INMP441 mics on one I2S bus (mic A: L/R to GND = left slot, mic B: L/R to 3V3 = right slot).
// Every 0.5 s prints the level of both slots. Send 'a' or 'b' to get 4 s of that mic as raw 16-bit PCM
// ("PCM <bytes>\n" then the data) for tools/mic_test.py. Serial 921600 on the CH343 port.
#include <ESP_I2S.h>

const int SCK_PIN = 4, WS_PIN = 5, SD_PIN = 6;
const int RATE = 16000;

I2SClass i2s;
int32_t frames[2 * 256];   // interleaved left, right; 24-bit samples left-justified in 32 bits

static inline int16_t to16(int32_t s) { return (int16_t)(s >> 16); }

void dump(int slot) {
  const uint32_t n = RATE * 4;   // samples
  int16_t *pcm = (int16_t *)ps_malloc(n * 2);
  if (!pcm) { Serial.println("ERR no memory"); return; }
  uint32_t got = 0;
  while (got < n) {
    size_t bytes = i2s.readBytes((char *)frames, sizeof(frames));
    for (size_t i = slot; i < bytes / 4 && got < n; i += 2) pcm[got++] = to16(frames[i]);
  }
  Serial.printf("PCM %lu\n", (unsigned long)(n * 2));
  Serial.write((uint8_t *)pcm, n * 2);
  Serial.flush();
  free(pcm);
}

// 's' (mic A) / 'S' (mic B): raw 16-bit PCM without a header until any byte arrives.
void stream(int slot) {
  static int16_t out[256];
  while (!Serial.available()) {
    size_t bytes = i2s.readBytes((char *)frames, sizeof(frames));
    int n = 0;
    for (size_t i = slot; i < bytes / 4; i += 2) out[n++] = to16(frames[i]);
    Serial.write((uint8_t *)out, n * 2);
  }
  while (Serial.available()) Serial.read();
}

void setup() {
  Serial.begin(921600);
  delay(800);
  i2s.setPins(SCK_PIN, WS_PIN, -1, SD_PIN);
  if (!i2s.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO))
    Serial.println("ERR i2s begin failed");
  else
    Serial.println("mictest ready: SCK 4, WS 5, SD 6");
}

void loop() {
  static double sum[2];
  static int32_t peak[2], raw[2];
  static uint32_t count, last;
  size_t bytes = i2s.readBytes((char *)frames, sizeof(frames));
  for (size_t i = 0; i + 1 < bytes / 4; i += 2) {
    for (int c = 0; c < 2; c++) {
      int32_t v = to16(frames[i + c]);
      sum[c] += (double)v * v;
      if (abs(v) > peak[c]) peak[c] = abs(v);
      raw[c] = frames[i + c];
    }
    count++;
  }
  if (millis() - last >= 500 && count) {
    Serial.printf("LEVEL A rms %6.0f peak %6ld | B rms %6.0f peak %6ld | raw %08lx %08lx\n",
                  sqrt(sum[0] / count), (long)peak[0], sqrt(sum[1] / count), (long)peak[1],
                  (unsigned long)raw[0], (unsigned long)raw[1]);
    sum[0] = sum[1] = 0; peak[0] = peak[1] = 0; count = 0; last = millis();
  }
  if (Serial.available()) {
    int c = Serial.read();
    if (c == 'a') dump(0);
    else if (c == 'b') dump(1);
    else if (c == 's' || c == 'S') stream(c == 's' ? 0 : 1);
  }
}
