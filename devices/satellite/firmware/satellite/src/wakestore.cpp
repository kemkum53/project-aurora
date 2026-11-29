#include "wakestore.h"

#include <ArduinoJson.h>
#include <FFat.h>
#include <esp_heap_caps.h>

#include "adp.h"
#include "mbedtls/base64.h"
#include "mbedtls/sha256.h"
#include "wakeword.h"

namespace wakestore {

static const char *DIR = "/ww";
static const size_t MAX_MODEL = 2 * 1024 * 1024;   // the hub's limit for one format's files (§7.4.1)
static bool mounted = false;
static SemaphoreHandle_t mu = nullptr;
static String pendWord, pendModel;                 // the latest wish; the task takes it
static bool running = false;
static String st, usedSha;                         // usedSha: the .tflite in use, when it came from the hub
static void (*onUse)(const char *word) = nullptr;

// ArduinoJson's pool for the hub's reply (about 80 KB of base64) goes to PSRAM.
struct SpiRam : ArduinoJson::Allocator {
  void *allocate(size_t n) override { return heap_caps_malloc(n, MALLOC_CAP_SPIRAM); }
  void deallocate(void *p) override { heap_caps_free(p); }
  void *reallocate(void *p, size_t n) override { return heap_caps_realloc(p, n, MALLOC_CAP_SPIRAM); }
};
static SpiRam spiram;

static void setState(const String &s) {
  xSemaphoreTake(mu, portMAX_DELAY);
  st = s;
  xSemaphoreGive(mu);
  if (s.length()) Serial.printf("wake model: %s\n", s.c_str());
}

String state() {
  if (!mu) return "";
  xSemaphoreTake(mu, portMAX_DELAY);
  String s = st;
  xSemaphoreGive(mu);
  return s;
}

static bool goodWord(const String &w) {
  if (!w.length() || w.length() > 32) return false;
  for (char c : w)
    if (!(isdigit(c) || (c >= 'a' && c <= 'z') || c == '_')) return false;
  return true;
}

static String path(const String &word, const char *ext) { return String(DIR) + "/" + word + "_micro" + ext; }

static String hex(const uint8_t *h) {
  char s[65];
  for (int i = 0; i < 32; i++) sprintf(s + 2 * i, "%02x", h[i]);
  return String(s);
}

static String shaOf(const uint8_t *d, size_t n) {
  uint8_t h[32];
  mbedtls_sha256(d, n, h, 0);
  return hex(h);
}

static String fileSha(const String &p) {
  if (!FFat.exists(p)) return "";
  File f = FFat.open(p, "r");
  if (!f) return "";
  mbedtls_sha256_context c;
  mbedtls_sha256_init(&c);
  mbedtls_sha256_starts(&c, 0);
  uint8_t buf[1024];
  while (int n = f.read(buf, sizeof(buf))) mbedtls_sha256_update(&c, buf, n);
  f.close();
  uint8_t h[32];
  mbedtls_sha256_finish(&c, h);
  mbedtls_sha256_free(&c);
  return hex(h);
}

static bool writeFile(const String &p, const uint8_t *d, size_t n) {
  String part = p + ".part";
  File f = FFat.open(part, "w");
  if (!f) return false;
  bool ok = f.write(d, n) == n;
  f.close();
  if (ok) {
    if (FFat.exists(p)) FFat.remove(p);
    ok = FFat.rename(part, p);
  }
  if (!ok) FFat.remove(part);
  return ok;
}

// Reads the stored model of `word` and hands it to the wake word engine.
static bool load(const String &word) {
  if (!mounted) return false;
  String jp = path(word, ".json"), tp = path(word, ".tflite");
  if (!FFat.exists(jp) || !FFat.exists(tp)) return false;
  File j = FFat.open(jp, "r");
  if (!j) return false;
  JsonDocument meta;
  DeserializationError e = deserializeJson(meta, j);
  j.close();
  if (e) {
    setState("bad " + jp);
    return false;
  }
  JsonObject m = meta["micro"];
  float cutoff = m["probability_cutoff"] | 0.0f;
  int window = m["sliding_window_size"] | 5;
  size_t arena = m["tensor_arena_size"] | 0;
  if (arena > wakeword::arenaSize()) {
    setState(word + " needs a " + String(arena) + " byte arena, this firmware has " + String(wakeword::arenaSize()));
    return false;
  }
  File t = FFat.open(tp, "r");
  if (!t) return false;
  size_t n = t.size();
  if (!n || n > MAX_MODEL) {
    t.close();
    return false;
  }
  // in internal RAM when it fits with room to spare (faster inference), else in PSRAM; TFLite wants 16-byte
  // alignment
  uint8_t *data = nullptr;
  if (heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL) > n + 48 * 1024)
    data = (uint8_t *)heap_caps_aligned_alloc(16, n, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  if (!data) data = (uint8_t *)heap_caps_aligned_alloc(16, n, MALLOC_CAP_SPIRAM);
  if (!data) {
    t.close();
    setState("no memory for " + word);
    return false;
  }
  bool ok = t.read(data, n) == n;
  t.close();
  if (!ok) {
    heap_caps_free(data);
    return false;
  }
  String sha = shaOf(data, n);
  if (!wakeword::use(word.c_str(), data, cutoff, window)) {
    setState("bad values in " + jp);
    return false;
  }
  usedSha = sha;
  if (onUse) onUse(word.c_str());
  return true;
}

void begin(void (*used)(const char *word)) {
  onUse = used;
  if (!mu) mu = xSemaphoreCreateMutex();
  mounted = FFat.begin(true);                      // true: format a partition that has no file system yet
  if (!mounted) {
    Serial.println("wake model: no FAT partition; models from the hub cannot be kept");
    return;
  }
  if (!FFat.exists(DIR)) FFat.mkdir(DIR);
  Serial.printf("wake model: storage %u KB free\n", (unsigned)(FFat.freeBytes() / 1024));
}

bool loadStored(const String &word) { return goodWord(word) && !wakeword::has(word.c_str()) && load(word); }

// The files the hub announced (sha256 of the .tflite and of the .json); false when they are not a micro model.
static bool announced(JsonObjectConst model, String &tSha, String &jSha) {
  size_t total = 0;
  for (JsonObjectConst f : model["files"].as<JsonArrayConst>()) {
    String n = f["name"] | "", sha = f["sha256"] | "";
    total += f["size"] | 0;
    if (n.endsWith(".tflite")) tSha = sha;
    else if (n.endsWith(".json")) jSha = sha;
  }
  return tSha.length() == 64 && jSha.length() == 64 && total <= MAX_MODEL;
}

// Asks the hub for the files and keeps them; true when both are stored and match what was announced.
static bool fetch(const String &word, const String &tSha, const String &jSha) {
  JsonDocument q;
  String id = adp::newId();
  q["t"] = "request";
  q["id"] = id;
  q["op"] = "wake_model";
  q["args"]["name"] = word;
  q["args"]["format"] = "micro";
  size_t n = measureJson(q);
  char *buf = (char *)ps_malloc(n + 1);
  if (!buf) return false;
  serializeJson(q, buf, n + 1);
  size_t rl = 0;
  char *raw = adp::request(buf, n, id, 60000, &rl);
  if (!raw) {
    setState("no answer from the hub for " + word);
    return false;
  }
  // The file data stays out of ArduinoJson (its strings stop at 64 KB; a model's base64 is ~80 KB): the
  // document keeps names and hashes, the data is read from the raw reply after each file's sha256.
  JsonDocument filter, r(&spiram);
  filter["ok"] = true;
  filter["error"] = true;
  filter["data"]["files"][0]["name"] = true;
  filter["data"]["files"][0]["sha256"] = true;
  DeserializationError e = deserializeJson(r, raw, rl, DeserializationOption::Filter(filter));
  if (e || !(r["ok"] | false)) {
    free(raw);
    setState("the hub gave no model of " + word + ": " + String((const char *)(r["error"]["message"] | e.c_str())));
    return false;
  }
  int stored = 0;
  bool ok = true;
  for (JsonObjectConst f : r["data"]["files"].as<JsonArrayConst>()) {
    String name = f["name"] | "", sha = f["sha256"] | "";
    bool tfl = name.endsWith(".tflite");
    if (!tfl && !name.endsWith(".json")) continue;
    if (sha.length() != 64 || sha != (tfl ? tSha : jSha)) continue;   // only the files announced in aurora_wake_model
    const char *at = strstr(raw, sha.c_str());     // this file's object; its "data" follows
    size_t bl = 0;
    const char *b64 = at ? adp::findString(at, rl - (at - raw), "data", &bl) : nullptr;
    uint8_t *bin = b64 ? (uint8_t *)ps_malloc(bl * 3 / 4 + 4) : nullptr;
    size_t ol = 0;
    ok = bin && mbedtls_base64_decode(bin, bl * 3 / 4 + 4, &ol, (const uint8_t *)b64, bl) == 0 && shaOf(bin, ol) == sha &&
         writeFile(path(word, tfl ? ".tflite" : ".json"), bin, ol);
    free(bin);
    if (!ok) break;
    stored++;
  }
  free(raw);
  if (!ok) setState("a file of " + word + " did not check out or could not be written");
  else if (stored != 2) setState("the hub's reply for " + word + " did not have both files");
  return ok && stored == 2;
}

static void work(const String &word, const String &modelJson) {
  JsonDocument d;
  if (deserializeJson(d, modelJson)) return;
  JsonObjectConst model = d.as<JsonObjectConst>();
  String tSha, jSha, fmt = model["format"] | "", name = model["name"] | "";
  if (fmt != "micro" || name != word || !announced(model, tSha, jSha)) {
    setState("the hub's model of " + word + " is not a microWakeWord model; keeping " + String(wakeword::name()));
    return;
  }
  if (word == wakeword::name() && wakeword::loaded() && usedSha == tSha) return;    // already in use
  if (!mounted) {
    setState("no storage for " + word + "; keeping " + String(wakeword::name()));
    return;
  }
  if (fileSha(path(word, ".tflite")) != tSha || fileSha(path(word, ".json")) != jSha) {
    setState("fetching " + word);
    if (!fetch(word, tSha, jSha)) return;
  }
  if (load(word)) {
    setState("");
    Serial.printf("wake model: %s from the hub, %s\n", word.c_str(), tSha.substring(0, 12).c_str());
  }
}

static void task(void *) {
  for (;;) {
    xSemaphoreTake(mu, portMAX_DELAY);
    String w = pendWord, m = pendModel;
    pendWord = pendModel = "";
    if (!w.length()) running = false;
    xSemaphoreGive(mu);
    if (!w.length()) break;
    work(w, m);
  }
  vTaskDelete(nullptr);
}

void want(const String &word, const String &modelJson) {
  if (!mu || !word.length()) return;
  if (wakeword::has(word.c_str())) {               // built into the firmware: no download, even if the hub has it
    if (word != wakeword::name() || wakeword::loaded()) {
      wakeword::select(word.c_str());
      usedSha = "";
      setState("");
      if (onUse) onUse(word.c_str());
    }
    return;
  }
  if (!goodWord(word)) return;
  if (!modelJson.length() || modelJson == "null") {
    if (word != wakeword::name())
      setState("the hub has no microWakeWord model of " + word + "; keeping " + String(wakeword::name()));
    return;
  }
  xSemaphoreTake(mu, portMAX_DELAY);
  pendWord = word;
  pendModel = modelJson;
  bool start = !running;
  running = true;
  xSemaphoreGive(mu);
  if (start && xTaskCreatePinnedToCore(task, "wakemodel", 8192, nullptr, 1, nullptr, 0) != pdPASS) {
    xSemaphoreTake(mu, portMAX_DELAY);
    running = false;
    xSemaphoreGive(mu);
  }
}

}  // namespace wakestore
