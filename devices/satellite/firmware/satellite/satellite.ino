// Aurora voice satellite (ESP32-S3 + 2x INMP441 + MAX98357A + WS2812B ring + button).
//
// Talks to Aurora over ADP v1 (src/adp.h): paired with a six-digit code from its own page, then one encrypted
// channel to the hub. It is one of Aurora's microphones and speakers:
//   - wake word on the device (microWakeWord; Aurora picks the word, and a word not built in is fetched from
//     the hub into the FAT partition: src/wakestore.h) or the button -> "wake" (the hub picks
//     the device that heard it best) -> records until silence -> "ask" with the recording (the hub
//     recognises it) -> plays the spoken answer;
//   - announcements come as "say" with audio, "hush" stops speech; Aurora's card changes the settings.
// Wi-Fi credentials live in NVS, set over serial ("wifi <ssid>	<password>").
// Serial 921600 on the CH343 ("COM") port: status, heard text and replies are printed there.
#include <WiFi.h>
#include <WebServer.h>
#include <Update.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <ESP_I2S.h>
#include <Adafruit_NeoPixel.h>
#include "mbedtls/base64.h"
#include "esp_mac.h"
#include "src/wakeword.h"
#include "src/page.h"
#include "src/adp.h"
#include "src/wakestore.h"

#define VERSION "0.5.2"
const int MIC_SCK = 4, MIC_WS = 5, MIC_SD = 6;
const int AMP_BCLK = 15, AMP_LRC = 16, AMP_DIN = 17;
const int LED_PIN = 8, BTN_PIN = 9, N_LED = 12;
const int RATE = 16000, PORT = 8091;
const uint32_t MAX_REC_MS = 10000, NO_SPEECH_MS = 5000, END_SILENCE_MS = 900;

I2SClass mic, amp;
Adafruit_NeoPixel ring(N_LED, LED_PIN, NEO_GRB + NEO_KHZ800);
WebServer server(PORT);
Preferences prefs;
SemaphoreHandle_t ampLock;

String devId, devName = "Voice satellite", ssid, pass, otaKey;
volatile bool stopPlay = false, busy = false;
volatile bool ampOn = false;     // the amp is playing: the LED ring stays dim (both run from the one USB supply)
bool wakeOn = false;             // the wake word model is running
QueueHandle_t sayQ;              // "say" messages from Aurora, played in order by playTask
float bgRms = 300;               // room noise while listening for the wake word (record() scale)
float recentRms[120];            // the last 1.2 s, 10 ms each: the wake word's loudness when it is heard
int recentAt = 0;
volatile bool wakeLost = false;  // the hub gave the wake word to another device: stop recording now
int ampRate = 0;

enum Led { L_IDLE, L_NOWIFI, L_NOHUB, L_PAIR, L_LISTEN, L_THINK, L_SPEAK, L_ERROR, L_OK, L_PREVIEW };

// Settings the user changes on the device's page (or Aurora's mic/speaker switches); kept in NVS.
struct Cfg {
  float volume = 1.0f;          // of the normalised voice (amp on the 5V pin: full power)
  uint8_t bright = 30;          // LED ring 5..100 %; the ring's current is capped in ledTask (it runs from 3V3)
  bool idleDot = true;          // a dim dot while waiting
  uint32_t listenColor = 0x005AFF;
  String btnShort = "talk";     // talk | stop | none
  String btnLong = "mute";      // mute | none
  bool wake = true;             // listen for the wake word (Aurora chooses which)
  int wakeSens = 3;             // 1..10 -> probability cutoff 0.99 .. 0.90
  bool mic = true, spk = true;
  int boost = 1;                // speech compression: 0 off, 1 medium, 2 strong
} cfg;

void loadCfg() {
  cfg.volume = prefs.getFloat("volume", cfg.volume);
  if (prefs.isKey("brightp")) cfg.bright = prefs.getUChar("brightp", cfg.bright);
  else if (prefs.isKey("bright")) cfg.bright = constrain((prefs.getUChar("bright", 80) * 100 + 127) / 255, 5, 100);   // 0.3: of 255
  cfg.idleDot = prefs.getBool("idle", cfg.idleDot);
  cfg.listenColor = prefs.getUInt("lcolor", cfg.listenColor);
  cfg.btnShort = prefs.getString("bshort", cfg.btnShort);
  cfg.btnLong = prefs.getString("blong", cfg.btnLong);
  cfg.wake = prefs.getBool("wake", cfg.wake);
  cfg.wakeSens = prefs.getInt("wsens", cfg.wakeSens);
  cfg.mic = prefs.getBool("mic", cfg.mic);
  cfg.spk = prefs.getBool("spk", cfg.spk);
  cfg.boost = prefs.getInt("boost", cfg.boost);
}

void saveCfg() {
  prefs.putFloat("volume", cfg.volume);
  prefs.putUChar("brightp", cfg.bright);
  prefs.putBool("idle", cfg.idleDot);
  prefs.putUInt("lcolor", cfg.listenColor);
  prefs.putString("bshort", cfg.btnShort);
  prefs.putString("blong", cfg.btnLong);
  prefs.putBool("wake", cfg.wake);
  prefs.putInt("wsens", cfg.wakeSens);
  prefs.putBool("mic", cfg.mic);
  prefs.putBool("spk", cfg.spk);
  prefs.putInt("boost", cfg.boost);
}

volatile Led ledMode = L_NOWIFI;
volatile uint32_t ledUntil = 0;   // L_ERROR / L_OK are shown until then

bool hubOk() { return adp::connected(); }

// ------------------------------------------------------------------ LED ring

const float LED_BUDGET_MA = 200;
int bright255() { return (cfg.bright * 255 + 50) / 100; }

void ledTask(void *) {
  for (uint32_t t = 0;; t += 30) {
    Led m = ledMode;
    if ((m == L_ERROR || m == L_OK || m == L_PREVIEW) && millis() > ledUntil) m = ledMode = hubOk() ? L_IDLE : L_NOHUB;
    if (m == L_IDLE || m == L_NOHUB || m == L_PAIR || m == L_NOWIFI) {   // the connection decides the resting look
      adp::State a = adp::status().state;
      m = a == adp::PAIRING ? L_PAIR : a == adp::CONNECTED ? L_IDLE : L_NOHUB;
      if (WiFi.status() != WL_CONNECTED) m = L_NOWIFI;
    }
    ring.setBrightness(255);            // drawn at full precision, dimmed once below
    ring.clear();
    float s = 0.5f - 0.5f * cosf(t / 300.0f);
    uint32_t lc = cfg.listenColor;
    switch (m) {
      case L_IDLE:
        if (!cfg.mic) ring.setPixelColor(0, ring.Color(120, 0, 0));                            // muted: a red dot
        else if (cfg.idleDot) ring.setPixelColor(0, ring.Color(0, 0, 40));                     // ready: one dim dot
        break;
      case L_PREVIEW: ring.fill(lc); break;
      case L_NOWIFI: if ((t / 500) % 2) for (int i = 0; i < N_LED; i += 3) ring.setPixelColor(i, ring.Color(255, 0, 0)); break;
      case L_NOHUB: ring.setPixelColor(0, ring.Color(255 * s, 60 * s, 0)); break;
      case L_PAIR: if ((t / 250) % 2) ring.fill(ring.Color(255, 90, 0)); break;
      case L_LISTEN: ring.fill(lc); break;
      case L_THINK: for (int i = 0; i < 3; i++) ring.setPixelColor((t / 60 + i * 4) % N_LED, ring.Color(160, 0, 255)); break;
      case L_SPEAK: ring.fill(ring.Color(0, 255 * (0.3f + 0.7f * s), 80 * s)); break;
      case L_ERROR: ring.fill(ring.Color(255, 0, 0)); break;
      case L_OK: ring.fill(ring.Color(0, 255, 0)); break;
    }
    // The ring runs from the 3V3 regulator the ESP32 shares: about 20 mA per colour channel at full, so a
    // frame that would draw more than LED_BUDGET_MA is dimmed until it does not.
    // While the amp plays (whatever the ring shows, e.g. a wake word heard during a reply) the ring stays dim:
    // a loud reply plus a full ring plus Wi-Fi sending made the supply sag and the chip reset (brownout, 2026-11-21).
    int b = m == L_SPEAK || ampOn ? min(bright255(), 20) : bright255();
    uint32_t sum = 0;
    for (int i = 0; i < N_LED; i++) {
      uint32_t c = ring.getPixelColor(i);
      sum += (c >> 16 & 255) + (c >> 8 & 255) + (c & 255);
    }
    float ma = sum * (b / 255.0f) * (20.0f / 255.0f);
    if (ma > LED_BUDGET_MA) b = max(1, (int)(b * LED_BUDGET_MA / ma));
    ring.setBrightness(b);
    ring.show();
    vTaskDelay(pdMS_TO_TICKS(30));
  }
}

void flash(Led m, uint32_t ms) { ledMode = m; ledUntil = millis() + ms; }

// ------------------------------------------------------------------ audio out

void ampBegin(int rate) {
  if (rate == ampRate) return;
  if (ampRate) amp.end();
  amp.setPins(AMP_BCLK, AMP_LRC, AMP_DIN);
  amp.begin(I2S_MODE_STD, rate, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
  ampRate = rate;
}

// Plays a WAV (16-bit PCM, mono or stereo) from memory.
void playWav(const uint8_t *w, size_t len) {
  if (len < 44 || memcmp(w, "RIFF", 4) || memcmp(w + 8, "WAVE", 4)) return;
  int rate = 22050, ch = 1;
  const uint8_t *data = nullptr;
  size_t dlen = 0;
  for (size_t p = 12; p + 8 <= len;) {
    uint32_t sz = w[p + 4] | w[p + 5] << 8 | w[p + 6] << 16 | (uint32_t)w[p + 7] << 24;
    if (!memcmp(w + p, "fmt ", 4)) {
      ch = w[p + 10];
      rate = w[p + 12] | w[p + 13] << 8 | w[p + 14] << 16;
    } else if (!memcmp(w + p, "data", 4)) {
      data = w + p + 8;
      dlen = min((size_t)sz, len - p - 8);
      break;
    }
    p += 8 + sz + (sz & 1);
  }
  if (!data || !cfg.spk) return;                // speaker switched off: silent
  xSemaphoreTake(ampLock, portMAX_DELAY);
  ampBegin(rate);
  stopPlay = false;
  ampOn = true;
  ledMode = L_SPEAK;
  static int16_t buf[2 * 256];
  const int16_t *pcm = (const int16_t *)data;
  size_t frames = dlen / 2 / ch;
  // Every reply at the same loudness: the voice's peak is brought to full scale (at most x4), then volume.
  int peak = 1;
  for (size_t i = 0; i < frames * ch; i++) peak = max(peak, abs((int)pcm[i]));
  float g = min(4.0f, 32000.0f / peak) / 32768.0f;          // to -1..1 at full scale
  // Speech compression (like radio): above the threshold the level grows only 1/ratio, then make-up gain
  // brings full scale back to full scale. Quiet syllables come up, peaks stay below clipping.
  const float TH[] = {1.0f, 0.30f, 0.18f}, RATIO[] = {1.0f, 3.0f, 5.0f};
  int bi = constrain(cfg.boost, 0, 2);
  const float CEIL[] = {1.0f, 0.95f, 0.89f};                      // a little under full scale: less clipping, less current
  float th = TH[bi], ratio = RATIO[bi], makeup = CEIL[bi] / (th + (1.0f - th) / ratio);
  float rel = expf(-1.0f / (0.08f * rate)), env = 0;               // 80 ms release, instant attack
  for (size_t f = 0; f < frames && !stopPlay;) {
    int n = min((size_t)256, frames - f);
    for (int i = 0; i < n; i++) {
      float l = pcm[(f + i) * ch] * g, r = (ch > 1 ? pcm[(f + i) * ch + 1] : pcm[(f + i) * ch]) * g;
      float a = max(fabsf(l), fabsf(r));
      env = a > env ? a : env * rel + a * (1 - rel);
      float gain = makeup;
      if (bi && env > th) gain = makeup * (th + (env - th) / ratio) / env;
      gain *= cfg.volume * 32767.0f;
      l *= gain;
      r *= gain;
      buf[2 * i] = l > 32767 ? 32767 : l < -32768 ? -32768 : (int16_t)l;
      buf[2 * i + 1] = r > 32767 ? 32767 : r < -32768 ? -32768 : (int16_t)r;
    }
    amp.write((uint8_t *)buf, n * 4);
    f += n;
  }
  memset(buf, 0, sizeof(buf));
  for (int i = 0; i < 8; i++) amp.write((uint8_t *)buf, sizeof(buf));   // flush, no click at the end
  ampOn = false;
  if (ledMode == L_SPEAK) ledMode = L_IDLE;    // a wake word heard meanwhile keeps its listening look
  xSemaphoreGive(ampLock);
}

// Test chime for the settings page: three rising notes at the current volume.
void chime() {
  if (!cfg.spk) return;
  xSemaphoreTake(ampLock, portMAX_DELAY);
  ampBegin(22050);
  ampOn = true;
  ledMode = L_SPEAK;
  static int16_t buf[2 * 256];
  const float notes[] = {523.3f, 659.3f, 784.0f, 1046.5f};
  float phase = 0, level = 30000.0f * cfg.volume;
  for (float f : notes) {
    int total = 22050 / 4, fade = 220;
    for (int done = 0; done < total;) {
      int n = min(256, total - done);
      for (int i = 0; i < n; i++) {
        int k = done + i;
        float env = min(1.0f, min((float)k / fade, (float)(total - k) / fade));
        int16_t v = (int16_t)(level * env * sinf(phase));
        phase += 2 * M_PI * f / 22050;
        if (phase > 2 * M_PI) phase -= 2 * M_PI;
        buf[2 * i] = buf[2 * i + 1] = v;
      }
      amp.write((uint8_t *)buf, n * 4);
      done += n;
    }
  }
  memset(buf, 0, sizeof(buf));
  for (int i = 0; i < 8; i++) amp.write((uint8_t *)buf, sizeof(buf));
  ampOn = false;
  ledMode = L_IDLE;
  xSemaphoreGive(ampLock);
}

// Finds "audio": "<base64 WAV>" in a message from Aurora, decodes and plays it.
bool playAudioField(const char *raw, size_t len) {
  size_t blen = 0;
  const char *b64 = adp::findString(raw, len, "audio", &blen);
  if (!b64 || !blen) return false;
  uint8_t *wav = (uint8_t *)ps_malloc(blen * 3 / 4 + 4);
  if (!wav) return false;
  size_t olen = 0;
  bool ok = mbedtls_base64_decode(wav, blen * 3 / 4 + 4, &olen, (const uint8_t *)b64, blen) == 0;
  if (ok) playWav(wav, olen);
  free(wav);
  return ok;
}

// Announcements ("say") from Aurora, in order; a hush drops the queue. A reply to what the user asked goes here
// too (reply: the phase goes back to idle after it), so the wake word is heard while it plays: played inside
// converse() it was not, and the user could not speak over a reply (2026-11-29, barge-in worked only on the PC).
struct Said { char *raw; size_t len; bool reply; };
void sendPhase(const char *p);

void playTask(void *) {
  for (;;) {
    Said s;
    if (xQueueReceive(sayQ, &s, portMAX_DELAY) != pdTRUE) continue;
    // Not over the user: an announcement that comes while they speak to Aurora waits until that is over.
    while (busy) vTaskDelay(pdMS_TO_TICKS(50));
    JsonDocument filter, d;
    filter["text"] = true;
    deserializeJson(d, s.raw, s.len, DeserializationOption::Filter(filter));
    Serial.printf("aurora says: %s\n", (const char *)(d["text"] | ""));
    if (!playAudioField(s.raw, s.len)) flash(L_OK, 600);     // text only: the ring shows something came
    free(s.raw);
    if (s.reply && !busy) sendPhase("idle");                 // (busy: the user spoke over it, a new turn is on)
  }
}

// ------------------------------------------------------------------ audio in

// Second-order Butterworth high-pass at 100 Hz (16 kHz), two in a row: the rumble a closed box picks up
// (5-30 Hz, louder than the room) is gone, so the end of speech is found; speech itself starts above it.
struct HighPass {
  float b0, b1, b2, a1, a2, x1 = 0, x2 = 0, y1 = 0, y2 = 0, u1 = 0, u2 = 0, v1 = 0, v2 = 0;
  HighPass() {
    float w = 2 * M_PI * 100.0f / RATE, c = cosf(w), al = sinf(w) / (2 * 0.7071f), a0 = 1 + al;
    b0 = (1 + c) / 2 / a0; b1 = -(1 + c) / a0; b2 = b0; a1 = -2 * c / a0; a2 = (1 - al) / a0;
  }
  float operator()(float x) {
    float y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
    x2 = x1; x1 = x; y2 = y1; y1 = y;
    float z = b0 * y + b1 * u1 + b2 * u2 - a1 * v1 - a2 * v2;
    u2 = u1; u1 = y; v2 = v1; v1 = z;
    return z;
  }
};

// Records mic A until the speaker stops (or the button is pressed again). Returns samples (16 kHz mono).
size_t record(int16_t *pcm, size_t maxSamples, float noiseHint) {
  static int32_t frames[2 * 320];          // 20 ms, left/right slots
  HighPass hp;
  float noise = 0;
  size_t n = 0;
  int frame = 0, loud = 0;
  bool speech = false;
  uint32_t quietMs = 0, start = millis();
  bool btnWas = digitalRead(BTN_PIN) == LOW;
  while (n + 320 <= maxSamples && millis() - start < MAX_REC_MS) {
    size_t got = mic.readBytes((char *)frames, sizeof(frames)) / 8;
    double sum = 0;
    for (size_t i = 0; i < got; i++) {
      float y = hp((float)(frames[2 * i] >> 15));         // mic A, about x2 over the raw 16-bit level
      pcm[n++] = y > 32767 ? 32767 : y < -32768 ? -32768 : (int16_t)y;
      sum += y * y;
    }
    float rms = sqrt(sum / max((size_t)1, got));
    frame++;
    if (noiseHint > 0) {
      noise = noiseHint;
      if (frame <= 15) continue;                            // the end of the wake word is not the request
    } else {
      if (frame <= 5) continue;                             // the button click
      if (frame <= 15) { noise += rms / 10; continue; }     // 200 ms of room noise
    }
    float thr = max(noise * 2.5f, 600.0f);
    if (rms > thr) {
      if (++loud >= 3) speech = true;
      quietMs = 0;
    } else {
      loud = 0;
      quietMs += 20;
    }
    if (speech && quietMs >= END_SILENCE_MS) break;
    if (wakeLost) { Serial.println("another device answers: recording stopped"); return 0; }
    if (!speech && millis() - start > NO_SPEECH_MS) return 0;
    bool btn = digitalRead(BTN_PIN) == LOW;                 // second press: stop now
    if (btn && !btnWas && frame > 25) break;
    btnWas = btn;
  }
  Serial.printf("recorded %.1f s (room %.0f, speech %d)\n", n / (float)RATE, noise, speech);
  return speech ? n : 0;
}

// ------------------------------------------------------------------ one spoken request

void sendPhase(const char *p) {
  JsonDocument q;
  q["t"] = "phase";
  q["phase"] = p;
  adp::send(q);
}

// The hub's wake arbitration (~0.4 s) runs beside the recording so the request's start is not lost.
struct WakeCall {
  float score, level;
  volatile bool done;
  bool go;
  String session;
};

void wakeCallTask(void *arg) {
  WakeCall *w = (WakeCall *)arg;
  JsonDocument q;
  String id = adp::newId();
  q["t"] = "wake";
  q["id"] = id;
  q["score"] = w->score;
  q["level"] = w->level;
  q["active"] = false;
  size_t n = measureJson(q), rl = 0;
  char *buf = (char *)ps_malloc(n + 1);
  serializeJson(q, buf, n + 1);
  char *raw = adp::request(buf, n, id, 6000, &rl);
  JsonDocument r;
  if (raw) deserializeJson(r, raw, rl);
  free(raw);
  w->session = r["session"] | "";
  w->go = r["t"] == "granted" && (r["go"] | false) && w->session.length();
  if (!w->go) wakeLost = true;
  if (!w->go) Serial.printf("wake not granted (%s)\n", (const char *)(r["message"] | (raw ? "another device answers" : "no answer")));
  else sendPhase("listening");
  w->done = true;
  vTaskDelete(nullptr);
}

void hubHush();

void converse(bool byWake, float score) {
  if (!hubOk() || !cfg.mic) {
    if (!byWake) flash(L_ERROR, 800);
    return;
  }
  busy = true;
  // Barge-in: the user speaks over Aurora (the wake word or the button during a reply or an announcement). It
  // stops at once and what was queued is dropped; the recording starts when the amp is quiet, so it does not
  // hear Aurora either.
  if (ampOn) {
    hubHush();
    for (int i = 0; i < 100 && ampOn; i++) delay(10);
  }
  static WakeCall w;
  w.score = score;
  // How clearly the wake word was heard: its loudest 10 ms over the room's noise, in dB (what the hub compares
  // between devices; the PC and the camera measure it the same way).
  float peak = 0;
  for (int i = 0; i < 120; i++) peak = max(peak, recentRms[i]);
  w.level = !byWake ? 60.0f                         // the button: the user is right here
            : bgRms > 1 && peak > bgRms ? min(60.0f, 20.0f * log10f(peak / bgRms)) : 0;
  wakeLost = false;
  w.done = w.go = false;
  w.session = "";
  xTaskCreatePinnedToCore(wakeCallTask, "wake", 6144, &w, 2, nullptr, 0);
  ledMode = L_LISTEN;
  const size_t maxS = RATE * MAX_REC_MS / 1000;
  int16_t *pcm = (int16_t *)ps_malloc(maxS * 2);
  size_t n = pcm ? record(pcm, maxS, byWake ? bgRms : 0) : 0;
  for (int i = 0; i < 700 && !w.done; i++) delay(10);
  if (!w.done || !w.go) {
    free(pcm);
    if (byWake) ledMode = L_IDLE; else flash(L_ERROR, 800);
    busy = false;
    return;
  }
  if (!n) {
    Serial.println("no speech heard");
    free(pcm);
    sendPhase("idle");
    flash(L_ERROR, 500);
    busy = false;
    return;
  }
  ledMode = L_THINK;
  Serial.printf("sending %.1f s of speech\n", n / (float)RATE);
  // {"t":"ask","id":..,"via":"voice","session":..,"speak":true,"text":"","audio":"<base64 pcm16>"}
  String id = adp::newId();
  String head = "{\"t\":\"ask\",\"id\":\"" + id + "\",\"via\":\"voice\",\"session\":\"" + w.session +
                "\",\"speak\":true,\"text\":\"\",\"audio\":\"";
  size_t b64 = 4 * ((n * 2 + 2) / 3), total = head.length() + b64 + 2;
  char *buf = (char *)ps_malloc(total + 1);
  size_t ol = 0;
  if (buf) {
    memcpy(buf, head.c_str(), head.length());
    mbedtls_base64_encode((uint8_t *)buf + head.length(), b64 + 1, &ol, (const uint8_t *)pcm, n * 2);
    memcpy(buf + head.length() + ol, "\"}", 3);
  }
  free(pcm);
  uint32_t t0 = millis();
  size_t rl = 0;
  char *raw = buf ? adp::request(buf, head.length() + ol + 2, id, 90000, &rl) : nullptr;
  if (!raw) {
    Serial.println("no answer from Aurora");
    flash(L_ERROR, 1200);
    busy = false;
    return;
  }
  JsonDocument filter, d;
  for (const char *k : {"t", "heard", "text", "code", "message"}) filter[k] = true;
  deserializeJson(d, raw, rl, DeserializationOption::Filter(filter));
  if (d["t"] == "error") {
    Serial.printf("aurora refused: %s\n", (const char *)(d["message"] | ""));
    flash(L_ERROR, 1200);
  } else {
    Serial.printf("heard: %s\nreply: %s (%lu ms)\n", (const char *)(d["heard"] | ""), (const char *)(d["text"] | ""),
                  (unsigned long)(millis() - t0));
    size_t alen = 0;
    if (cfg.spk && adp::findString(raw, rl, "audio", &alen) && alen) {
      // the reply plays from the queue, first in line, while the wake word is listened for (barge-in)
      Said s = {raw, rl, true};
      if (xQueueSendToFront(sayQ, &s, 0) == pdTRUE) {
        busy = false;
        return;
      }
    }
    if (!playAudioField(raw, rl)) {
      if (String((const char *)(d["text"] | "")).length()) flash(L_OK, 600);
      else ledMode = L_IDLE;
    }
  }
  free(raw);
  sendPhase("idle");
  busy = false;
}

// ------------------------------------------------------------------ ADP: what Aurora sees of this device

String uiUrl() { return "http://" + WiFi.localIP().toString() + ":" + String(PORT) + "/"; }
String nameNow() { return devName; }

void manifestFill(JsonDocument &m) {
  JsonObject a = m["audio"].to<JsonObject>();
  a["in"]["wake"] = "local";
  a["in"]["stt"] = "hub";
  a["in"]["codecs"].to<JsonArray>().add("pcm16/16000");
  a["in"]["wake_formats"].to<JsonArray>().add("micro");      // microWakeWord: _micro.tflite + _micro.json
  JsonArray ww = a["in"]["wake_words"].to<JsonArray>();        // compiled in: they work without the hub's files
  for (int k = 0; k < wakeword::builtinCount(); k++) ww.add(wakeword::builtinName(k));
  a["out"]["plays"].to<JsonArray>().add("wav");
  JsonObject s = m["settings"].to<JsonObject>();
  s["type"] = "object";
  JsonObject p = s["properties"].to<JsonObject>();
  p["mic"]["type"] = "boolean";
  p["mic"]["title"] = "Microphone";
  p["speaker"]["type"] = "boolean";
  p["speaker"]["title"] = "Speaker";
  p["volume"]["type"] = "integer";
  p["volume"]["minimum"] = 0;
  p["volume"]["maximum"] = 100;
  p["volume"]["title"] = "Volume";
  p["wake"]["type"] = "boolean";
  p["wake"]["title"] = "Listen for the wake word";
  p["wake_sens"]["type"] = "integer";
  p["wake_sens"]["minimum"] = 1;
  p["wake_sens"]["maximum"] = 10;
  p["wake_sens"]["title"] = "Wake word sensitivity";
  p["bright"]["type"] = "integer";
  p["bright"]["minimum"] = 5;
  p["bright"]["maximum"] = 100;
  p["bright"]["title"] = "Light brightness";
}

void settingsValues(JsonObject v) {
  v["mic"] = cfg.mic;
  v["speaker"] = cfg.spk;
  v["volume"] = (int)lroundf(cfg.volume * 100);
  v["wake"] = cfg.wake;
  v["wake_sens"] = cfg.wakeSens;
  v["bright"] = cfg.bright;
}

// Settings from Aurora's card, or the device page (volume there is 0..1).
void applySettings(JsonVariantConst b, bool fromPage) {
  if (b["volume"].is<float>()) cfg.volume = constrain(b["volume"].as<float>() / (fromPage ? 1.0f : 100.0f), 0.0f, 1.0f);
  if (b["bright"].is<int>()) cfg.bright = constrain(b["bright"].as<int>(), 5, 100);
  if (b["wake"].is<bool>()) cfg.wake = b["wake"];
  if (b["wake_sens"].is<int>()) cfg.wakeSens = constrain(b["wake_sens"].as<int>(), 1, 10);
  if (b["mic"].is<bool>()) cfg.mic = b["mic"];
  if (b["speaker"].is<bool>()) cfg.spk = b["speaker"];
  saveCfg();
  wakeword::setSensitivity(cfg.wakeSens);
}

void fromAurora(JsonObjectConst values) {
  applySettings(values, false);
  Serial.println("settings changed on Aurora's card");
}

// Aurora's wake word: a built-in model, or its files from the hub (fetched in their own task).
void auroraPrefs(const adp::Status &s) { wakestore::want(s.wakeWord, s.wakeModel); }

void wakeWordUsed(const char *w) {
  if (prefs.getString("wword", "") != w) prefs.putString("wword", w);
  Serial.printf("wake word from Aurora: %s\n", w);
}

void hubPhase(const char *p) {
  if (busy && !strcmp(p, "thinking")) ledMode = L_THINK;
}

void hubSay(char *raw, size_t len) {
  Said s = {raw, len, false};
  if (xQueueSend(sayQ, &s, 0) != pdTRUE) free(raw);
}

void hubHush() {
  stopPlay = true;
  Said s;
  while (xQueueReceive(sayQ, &s, 0)) free(s.raw);
}

const char *const STATE_NAMES[] = {"unpaired", "pairing", "connecting", "connected", "offline"};

void adpState(adp::State s) { Serial.printf("aurora: %s\n", STATE_NAMES[s]); }

const char *const WANTS[] = {"listen"};

// ------------------------------------------------------------------ the device's own HTTP server

void sendJson(int code, JsonDocument &d) {
  String s;
  serializeJson(d, s);
  server.send(code, "application/json", s);
}

void adpJson(JsonObject a) {
  adp::Status s = adp::status();
  a["state"] = STATE_NAMES[s.state];
  a["code"] = s.code;
  a["error"] = s.error;
  a["device_id"] = s.deviceId;
  a["hub"] = s.hubName;
  a["hub_addr"] = s.hubAddr;
  a["listen"] = s.listen;
  a["speak"] = s.speak;
  a["wake_word"] = s.wakeWord;
  a["last_hub"] = prefs.getString("lasthub", "");
}

void stateJson(JsonDocument &d) {
  JsonObject s = d["settings"].to<JsonObject>();
  s["volume"] = cfg.volume;
  s["bright"] = cfg.bright;
  s["idle_dot"] = cfg.idleDot;
  s["listen_color"] = cfg.listenColor;
  s["btn_short"] = cfg.btnShort;
  s["btn_long"] = cfg.btnLong;
  s["wake"] = cfg.wake;
  s["wake_sens"] = cfg.wakeSens;
  s["mic"] = cfg.mic;
  s["speaker"] = cfg.spk;
  s["boost"] = cfg.boost;
  JsonObject i = d["info"].to<JsonObject>();
  i["id"] = devId;
  i["name"] = devName;
  i["version"] = VERSION;
  i["ip"] = WiFi.localIP().toString();
  i["ssid"] = WiFi.SSID();
  i["rssi"] = WiFi.RSSI();
  i["paired"] = adp::status().deviceId.length() > 0;
  i["hub_ok"] = hubOk();
  i["uptime_s"] = millis() / 1000;
  i["wake_ready"] = wakeOn;
  i["wake_word"] = wakeword::name();
  i["wake_from_hub"] = wakeword::loaded();
  i["wake_note"] = wakestore::state();
  i["heap"] = ESP.getFreeHeap();
  static const char *RR[] = {"unknown", "power-on", "external", "software", "error (panic)", "watchdog (int wdt)", "watchdog (task wdt)",
                             "watchdog", "deep sleep", "brownout", "SDIO", "USB", "JTAG", "eFuse", "power unstable",
                             "CPU lockup"};
  int rr = (int)esp_reset_reason();
  i["reset"] = rr >= 0 && rr < 16 ? RR[rr] : "unknown";
  adpJson(d["adp"].to<JsonObject>());
}

void onPage() { server.send_P(200, "text/html; charset=utf-8", PAGE_HTML); }

void onState() {
  JsonDocument d;
  stateJson(d);
  sendJson(200, d);
}

void onSettings() {
  JsonDocument b, d;
  if (deserializeJson(b, server.arg("plain"))) {
    d["error"] = "bad json";
    return sendJson(400, d);
  }
  if (b["idle_dot"].is<bool>()) cfg.idleDot = b["idle_dot"];
  if (b["listen_color"].is<uint32_t>()) cfg.listenColor = b["listen_color"].as<uint32_t>() & 0xFFFFFF;
  if (b["btn_short"].is<const char *>()) {
    String v = b["btn_short"].as<String>();
    if (v == "talk" || v == "stop" || v == "none") cfg.btnShort = v;
  }
  if (b["btn_long"].is<const char *>()) {
    String v = b["btn_long"].as<String>();
    if (v == "mute" || v == "none") cfg.btnLong = v;
  }
  if (b["boost"].is<int>()) cfg.boost = constrain(b["boost"].as<int>(), 0, 2);
  if (b["name"].is<const char *>()) {
    String n = b["name"].as<String>();
    n.trim();
    if (n.length() && n.length() <= 32 && n != devName) {
      devName = n;
      prefs.putString("name", devName);
      adp::manifestChanged();
    }
  }
  applySettings(b.as<JsonVariantConst>(), true);
  adp::settingsChanged();
  Serial.printf("settings: volume %.2f bright %d wake %d sens %d mic %d spk %d short %s long %s\n", cfg.volume, cfg.bright,
                cfg.wake, cfg.wakeSens, cfg.mic, cfg.spk, cfg.btnShort.c_str(), cfg.btnLong.c_str());
  stateJson(d);
  sendJson(200, d);
}

void onTest() {
  JsonDocument b, d;
  deserializeJson(b, server.arg("plain"));
  String what = b["what"] | "";
  d["ok"] = true;
  sendJson(200, d);
  if (what == "sound") chime();
  else if (what == "led") flash(L_PREVIEW, 2000);
}

void onAdpPair() {
  JsonDocument b, d;
  deserializeJson(b, server.arg("plain"));
  String addr = b["addr"] | "";
  addr.trim();
  if (!addr.length()) {
    d["error"] = "Aurora's address is needed";
    return sendJson(400, d);
  }
  prefs.putString("lasthub", addr);
  adp::pair(addr);
  d["ok"] = true;
  sendJson(200, d);
}

void onAdpCancel() {
  adp::cancelPairing();
  JsonDocument d;
  d["ok"] = true;
  sendJson(200, d);
}

void onAdpUnpair() {
  adp::unpair();
  JsonDocument d;
  d["ok"] = true;
  sendJson(200, d);
}

// Firmware update over Wi-Fi: the .bin as multipart upload, authorised with the device's update key
// (serial "otakey" prints it).
bool otaOk = false;
String otaErr;

void onUpdateUpload() {
  HTTPUpload &u = server.upload();
  if (u.status == UPLOAD_FILE_START) {
    otaOk = otaKey.length() >= 16 && server.header("Authorization") == "Bearer " + otaKey;
    otaErr = otaOk ? "" : "unauthorized";
    if (otaOk && !Update.begin(UPDATE_SIZE_UNKNOWN)) { otaOk = false; otaErr = Update.errorString(); }
    if (otaOk) { Serial.println("ota: receiving"); flash(L_PREVIEW, 60000); }
  } else if (u.status == UPLOAD_FILE_WRITE && otaOk) {
    if (Update.write(u.buf, u.currentSize) != u.currentSize) { otaOk = false; otaErr = Update.errorString(); }
  } else if (u.status == UPLOAD_FILE_END && otaOk) {
    if (!Update.end(true)) { otaOk = false; otaErr = Update.errorString(); }
    else Serial.printf("ota: %u bytes written\n", (unsigned)u.totalSize);
  }
}

void onUpdateDone() {
  if (!otaOk) {
    server.send(otaErr == "unauthorized" ? 401 : 500, "application/json", "{\"error\":\"" + otaErr + "\"}");
    return;
  }
  server.send(200, "application/json", "{\"ok\":true}");
  delay(300);
  ESP.restart();
}

void onRestart() {
  server.send(200, "application/json", "{\"ok\":true}");
  delay(300);
  ESP.restart();
}

void serverTask(void *) {
  const char *keys[] = {"Authorization"};
  server.collectHeaders(keys, 1);
  server.on("/", HTTP_GET, onPage);
  server.on("/api/state", HTTP_GET, onState);
  server.on("/api/settings", HTTP_POST, onSettings);
  server.on("/api/test", HTTP_POST, onTest);
  server.on("/api/restart", HTTP_POST, onRestart);
  server.on("/api/update", HTTP_POST, onUpdateDone, onUpdateUpload);
  server.on("/api/adp/pair", HTTP_POST, onAdpPair);
  server.on("/api/adp/cancel", HTTP_POST, onAdpCancel);
  server.on("/api/adp/unpair", HTTP_POST, onAdpUnpair);
  server.onNotFound([] { server.send(404, "application/json", "{\"error\":\"not found\"}"); });
  server.begin();
  for (;;) {
    server.handleClient();
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}

// ------------------------------------------------------------------ wake word

// 10 ms of the microphone into the wake word model; tracks the room noise for the recording that follows.
void listenStep() {
  static int32_t frames[2 * 160];
  static int16_t s[160];
  static HighPass hp;
  size_t got = mic.readBytes((char *)frames, sizeof(frames)) / 8;
  double sum = 0;
  for (size_t i = 0; i < got; i++) {
    s[i] = frames[2 * i] >> 16;                              // mic A, the level the models expect
    float y = hp((float)(frames[2 * i] >> 15));
    sum += y * y;
  }
  float rms = sqrt(sum / max((size_t)1, got));
  bgRms = rms < bgRms ? 0.9f * bgRms + 0.1f * rms : 0.999f * bgRms + 0.001f * rms;   // falls fast, rises slowly
  recentRms[recentAt] = rms;
  recentAt = (recentAt + 1) % 120;
  if (!wakeword::feed(s, got)) return;
  float p = wakeword::lastProbability();
  Serial.printf("wake word heard (%.2f)\n", p);
  if (hubOk()) converse(true, p);
  else flash(L_OK, 700);                                     // not connected yet: just show it heard
  wakeword::reset();
}

// ------------------------------------------------------------------ setup, serial, button

void connectWifi() {
  if (!ssid.length()) {
    Serial.println("no Wi-Fi set: send  wifi <ssid><TAB><password>");
    ledMode = L_NOWIFI;
    return;
  }
  WiFi.setHostname(("aurora-" + devId).c_str());
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(ssid.c_str(), pass.c_str());
  Serial.printf("connecting to %s\n", ssid.c_str());
}

void printStatus() {
  adp::Status a = adp::status();
  Serial.printf("STATUS id=%s version=%s wifi=%s ip=%s rssi=%d aurora=%s device=%s hub=%s code=%s error=%s wake=%s\n",
                devId.c_str(), VERSION, WiFi.status() == WL_CONNECTED ? "up" : "down",
                WiFi.localIP().toString().c_str(), WiFi.RSSI(), STATE_NAMES[a.state], a.deviceId.c_str(),
                a.hubAddr.c_str(), a.code.c_str(), a.error.c_str(), wakeword::name());
}

void serialCommand(String line) {
  line.trim();
  if (line.startsWith("wifi ")) {
    int tab = line.indexOf('\t');
    if (tab < 0) return (void)Serial.println("ERR use: wifi <ssid><TAB><password>");
    ssid = line.substring(5, tab);
    pass = line.substring(tab + 1);
    prefs.putString("ssid", ssid);
    prefs.putString("pass", pass);
    Serial.println("wifi saved");
    WiFi.disconnect();
    connectWifi();
  } else if (line == "status") {
    printStatus();
  } else if (line.startsWith("pair ")) {
    prefs.putString("lasthub", line.substring(5));
    adp::pair(line.substring(5));
  } else if (line == "unpair" || line == "forget") {
    adp::unpair();
  } else if (line == "otakey") {
    Serial.printf("ota key: %s\n", otaKey.c_str());
  } else if (line == "talk") {
    converse(false, 1.0);
  } else if (line == "wake") {
    Serial.printf("wakeword %s, prob %.2f, peak %.2f, cutoff %.2f, room rms %.0f\n", wakeOn ? wakeword::name() : "off",
                  wakeword::lastProbability(), wakeword::peakProbability(), wakeword::cutoff(), bgRms);
  } else if (line.startsWith("volume ")) {
    cfg.volume = constrain(line.substring(7).toFloat(), 0.0f, 1.0f);
    saveCfg();
    Serial.printf("volume %.2f\n", cfg.volume);
  } else if (line == "chime") {
    chime();
  }
}

void setup() {
  Serial.begin(921600);
  pinMode(BTN_PIN, INPUT_PULLUP);
  ampLock = xSemaphoreCreateMutex();
  sayQ = xQueueCreate(8, sizeof(Said));
  ring.begin();
  WiFi.mode(WIFI_STA);          // starts the network stack: the MAC and the web server need it
  uint8_t mac[6];
  esp_read_mac(mac, ESP_MAC_WIFI_STA);   // from eFuse: WiFi.macAddress() gave zeros before the radio was up
  char id[16];
  snprintf(id, sizeof(id), "sat%02x%02x", mac[4], mac[5]);
  devId = id;
  prefs.begin("aurora", false);
  ssid = prefs.getString("ssid", "");
  pass = prefs.getString("pass", "");
  loadCfg();
  devName = prefs.getString("name", devName);
  // from 0.3: the old arm pairing goes; its key becomes the update key, the hub's address the pairing default
  otaKey = prefs.getString("otakey", "");
  if (!otaKey.length()) {
    otaKey = prefs.getString("token", "");
    if (otaKey.length() < 16) {
      otaKey = "";
      for (int i = 0; i < 4; i++) otaKey += String(esp_random(), HEX);
    }
    prefs.putString("otakey", otaKey);
  }
  String oldHub = prefs.getString("hub", "");
  if (oldHub.length()) {
    oldHub.replace("http://", "");
    oldHub.replace("https://", "");
    int colon = oldHub.indexOf(':');
    if (colon > 0) oldHub = oldHub.substring(0, colon);
    if (!prefs.getString("lasthub", "").length()) prefs.putString("lasthub", oldHub);
    prefs.remove("hub");
    prefs.remove("token");
  }
  ring.setBrightness(bright255());
  mic.setPins(MIC_SCK, MIC_WS, -1, MIC_SD);
  mic.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO);
  ampBegin(22050);
  wakestore::begin(wakeWordUsed);
  String ww = prefs.getString("wword", "");
  if (ww.length() && !wakeword::select(ww.c_str())) wakestore::loadStored(ww);   // a word fetched from the hub
  wakeword::setSensitivity(cfg.wakeSens);
  wakeOn = wakeword::begin();
  xTaskCreatePinnedToCore(ledTask, "led", 3072, nullptr, 1, nullptr, 1);
  delay(300);
  Serial.printf("aurora satellite %s, id %s\n", VERSION, devId.c_str());
  connectWifi();
  static adp::App app = {"satellite", nameNow, uiUrl, "aurora-satellite " VERSION, WANTS, 1, manifestFill,
                         settingsValues, fromAurora, auroraPrefs, hubPhase, hubSay, hubHush, adpState};
  adp::begin(app);
  xTaskCreatePinnedToCore(serverTask, "http", 8192, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(playTask, "play", 8192, nullptr, 1, nullptr, 1);
}

void loop() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      serialCommand(line);
      line = "";
    } else if (c != '\r') line += c;
  }

  static bool wasUp = false;
  bool up = WiFi.status() == WL_CONNECTED;
  if (up != wasUp) {
    Serial.printf(up ? "wifi up, ip %s\n" : "wifi down%s\n", up ? WiFi.localIP().toString().c_str() : "");
    wasUp = up;
    if (up) adp::manifestChanged();                 // the page's address may have changed
  }

  // button: a short press acts on release (its action from the settings), a 1.5 s hold acts at once
  static bool last = HIGH, longDone = false;
  static uint32_t changed = 0, downAt = 0;
  static bool started = false;
  bool now = digitalRead(BTN_PIN);
  if (!started) {                                     // a button already held at boot is not a press
    started = true;
    last = now;
    longDone = true;
  }
  if (now != last && millis() - changed > 40) {
    changed = millis();
    last = now;
    if (now == LOW) {
      downAt = millis();
      longDone = false;
      if (ledMode == L_SPEAK) {
        stopPlay = true;                              // a press while it speaks always stops it
        longDone = true;
      }
    } else if (!longDone) {                           // released before the long press: short action
      if (cfg.btnShort == "talk" && !busy) converse(false, 1.0);
      else if (cfg.btnShort == "stop") stopPlay = true;
    }
  }
  if (now == LOW && !longDone && millis() - downAt > 1500) {
    longDone = true;
    if (cfg.btnLong == "mute") {
      cfg.mic = !cfg.mic;
      saveCfg();
      adp::settingsChanged();
      Serial.printf("mic %s (button)\n", cfg.mic ? "on" : "off");
      flash(cfg.mic ? L_OK : L_ERROR, 700);
    }
  }
  if (wakeOn && cfg.wake && cfg.mic && !busy) listenStep();
  else delay(5);
}
