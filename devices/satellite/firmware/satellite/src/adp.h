// ADP v1 (Aurora Device Protocol, docs/adp-v1.md in project-aurora) for the ESP32: pairing with a six-digit
// code, then one mTLS WebSocket channel to the hub. TLS 1.2 (the Arduino core's mbedTLS has no TLS 1.3; the
// hub accepts 1.2 with ECDHE + AES-GCM only). The hub's certificate is checked against the pinned hub CA, not
// against a name, so the hub may change address.
//
// One task owns the connection: it writes queued messages, reads frames, answers pings. Other tasks talk to
// it through send() / request(), which are thread-safe.
#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>

namespace adp {

enum State { UNPAIRED, PAIRING, CONNECTING, CONNECTED, OFFLINE };

struct Status {
  State state;
  String code;          // the pairing code while PAIRING (empty until the hub answered)
  String error;
  String deviceId, hubName, hubAddr;
  bool listen, speak;   // Aurora's own switches for this device (read-only here)
  String wakeWord, language;
  String wakeModel;     // aurora_wake_model as JSON (§7.4.1): {"name","format","files":[...]}, "null" or ""
};

// What the app gives the protocol.
struct App {
  const char *kind;                                // "satellite"
  String (*name)();                                 // the device's name (the user may rename it)
  String (*ui)();                                   // its own page, http://<ip>:8091/
  const char *sw;                                   // "aurora-satellite 0.4.0"
  const char *const *wants;                         // scopes asked for, e.g. {"listen"}
  int nWants;
  void (*manifest)(JsonDocument &m);                // fills the manifest (§7)
  void (*settings)(JsonObject values);              // current setting values (§7.5)
  void (*apply)(JsonObjectConst values);            // values changed on Aurora's card (config)
  void (*prefs)(const Status &s);                   // Aurora's prefs arrived or changed (wake word, listen, speak)
  void (*phase)(const char *phase);                 // the hub's phase for the lights
  void (*say)(char *raw, size_t len);               // a say message (raw JSON with "audio"); the app frees raw
  void (*hush)();
  void (*state)(State s);                           // connection state changed
};

void begin(const App &app);                         // loads the identity from NVS and starts the task
Status status();
bool connected();
void pair(const String &addr);                      // start pairing with host[:port] (default port 8097)
void cancelPairing();
void unpair();                                      // signed unpair when connected; forgets either way
void settingsChanged();                             // the device page changed a setting: tell Aurora
void manifestChanged();                             // name or ui changed

// Fire and forget; adds "id". false when not connected.
bool send(JsonDocument &msg);
// A message the caller built (JSON text in a ps_malloc'd buffer, ownership passes here), with id `id`.
bool sendRaw(char *buf, size_t len);
// Sends and waits for the hub's message with "re" == id; returns it (ps_malloc'd, NUL-terminated, the caller
// frees) or nullptr on timeout / disconnect.
char *request(char *buf, size_t len, const String &id, uint32_t timeoutMs, size_t *outLen);
String newId();
// Finds a string field in a raw JSON message (used for large "audio" fields that are not parsed into a
// JsonDocument). Returns a pointer to the first character and its length, or nullptr.
const char *findString(const char *raw, size_t len, const char *key, size_t *outLen);

}  // namespace adp
