// ADP v1 on the ESP32: see adp.h. Mirrors packages/adp (pairing.py, device.py, crypto.py) in project-aurora.
#include "adp.h"

#include <Preferences.h>
#include <WiFi.h>
#include <esp_random.h>
#include <lwip/netdb.h>
#include <lwip/sockets.h>

#include "mbedtls/base64.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/ecp.h"
#include "mbedtls/entropy.h"
#include "mbedtls/error.h"
#include "mbedtls/net_sockets.h"
#include "mbedtls/pk.h"
#include "mbedtls/sha1.h"
#include "mbedtls/sha256.h"
#include "mbedtls/ssl.h"
#include "mbedtls/x509_crt.h"

namespace adp {

static const int DEFAULT_PORT = 8097;
static const uint32_t PAIR_WAIT_S = 600, POLL_MS = 2000, PING_MS = 20000;
static const size_t MAX_MESSAGE = 4 * 1024 * 1024;

static App A;
static Preferences nv;
static SemaphoreHandle_t lk;
static QueueHandle_t outq;
static mbedtls_entropy_context ent;
static mbedtls_ctr_drbg_context drbg;
static mbedtls_pk_context devKey;
static bool keyReady = false;

// identity (NVS namespace "adp"); the device key stays when unpaired
static String devId, hubAddr, hubName = "Aurora", scopes;
static uint8_t *caDer = nullptr, *certDer = nullptr;
static size_t caLen = 0, certLen = 0;

static Status st = {UNPAIRED};
static String pairReq;                     // pair() asked for this address
static volatile bool unpairReq = false, cancelReq = false, sendSettings = false, sendManifest = false;
static int64_t timeOffset = 0;             // hub unix time - our seconds since boot

struct Out { char *buf; size_t len; };
struct Waiter { String id; SemaphoreHandle_t sem; char *raw; size_t len; bool active; };
static Waiter waiters[4];

// ------------------------------------------------------------------ small helpers

static int64_t nowS() { return (int64_t)(millis() / 1000); }
static int64_t hubNow() { return nowS() + timeOffset; }

static void lock() { xSemaphoreTake(lk, portMAX_DELAY); }
static void unlock() { xSemaphoreGive(lk); }

static void setState(State s, const String &error = "", const String &code = "") {
  lock();
  bool changed = st.state != s;
  st.state = s;
  st.error = error;
  st.code = code;
  st.deviceId = devId;
  st.hubName = hubName;
  st.hubAddr = hubAddr;
  unlock();
  if (changed && A.state) A.state(s);
}

Status status() {
  if (!lk) return st;               // before begin(): other tasks (the LED ring) may already ask
  lock();
  Status s = st;
  unlock();
  return s;
}

bool connected() { return status().state == CONNECTED; }

String newId() {
  char b[17];
  for (int i = 0; i < 16; i += 8) snprintf(b + i, 9, "%08lx", (unsigned long)esp_random());
  return String(b);
}

static String b64url(const uint8_t *d, size_t n) {
  size_t olen = 0;
  mbedtls_base64_encode(nullptr, 0, &olen, d, n);
  char *buf = (char *)malloc(olen + 1);
  mbedtls_base64_encode((uint8_t *)buf, olen + 1, &olen, d, n);
  buf[olen] = 0;
  String s;
  s.reserve(olen);
  for (size_t i = 0; i < olen; i++) {
    char c = buf[i];
    if (c == '=') break;
    s += c == '+' ? '-' : c == '/' ? '_' : c;
  }
  free(buf);
  return s;
}

// base64url (no padding) -> bytes in a malloc'd buffer; nullptr when malformed.
static uint8_t *unb64url(const char *s, size_t *outLen) {
  size_t n = strlen(s), pad = (4 - n % 4) % 4;
  *outLen = 0;
  if (!n) return nullptr;
  char *t = (char *)malloc(n + pad + 1);
  for (size_t i = 0; i < n; i++) t[i] = s[i] == '-' ? '+' : s[i] == '_' ? '/' : s[i];
  for (size_t i = 0; i < pad; i++) t[n + i] = '=';
  t[n + pad] = 0;
  size_t olen = 0;
  mbedtls_base64_decode(nullptr, 0, &olen, (uint8_t *)t, n + pad);
  uint8_t *out = (uint8_t *)malloc(olen + 1);
  if (mbedtls_base64_decode(out, olen + 1, &olen, (uint8_t *)t, n + pad)) {
    free(out);
    out = nullptr;
    olen = 0;
  }
  free(t);
  *outLen = olen;
  return out;
}

// The framed bytes ADP signs and hashes: every part length-prefixed (4 bytes BE); ints as 8 bytes BE.
struct Framer {
  uint8_t *buf = nullptr;
  size_t len = 0, cap = 0;
  void put(const void *p, size_t n) {
    if (len + 4 + n > cap) {
      cap = (len + 4 + n) * 2;
      buf = (uint8_t *)realloc(buf, cap);
    }
    buf[len] = n >> 24; buf[len + 1] = n >> 16; buf[len + 2] = n >> 8; buf[len + 3] = n;
    memcpy(buf + len + 4, p, n);
    len += 4 + n;
  }
  Framer &s(const String &v) { put(v.c_str(), v.length()); return *this; }
  Framer &b(const uint8_t *p, size_t n) { put(p, n); return *this; }
  Framer &i(int64_t v) {
    uint8_t x[8];
    for (int k = 0; k < 8; k++) x[k] = (uint64_t)v >> (56 - 8 * k);
    put(x, 8);
    return *this;
  }
  void sha(uint8_t out[32]) { mbedtls_sha256(buf, len, out, 0); }
  ~Framer() { free(buf); }
};

static size_t publicDer(mbedtls_pk_context *pk, uint8_t *out, size_t cap) {
  uint8_t tmp[200];
  int n = mbedtls_pk_write_pubkey_der(pk, tmp, sizeof(tmp));
  if (n <= 0 || (size_t)n > cap) return 0;
  memcpy(out, tmp + sizeof(tmp) - n, n);
  return n;
}

static String signB64(Framer &f) {
  uint8_t hash[32], sig[MBEDTLS_PK_SIGNATURE_MAX_SIZE];
  size_t slen = 0;
  f.sha(hash);
  if (mbedtls_pk_sign(&devKey, MBEDTLS_MD_SHA256, hash, 32, sig, sizeof(sig), &slen, mbedtls_ctr_drbg_random, &drbg))
    return "";
  return b64url(sig, slen);
}

static bool parseCert(mbedtls_x509_crt *crt, const uint8_t *der, size_t len) {
  mbedtls_x509_crt_init(crt);
  return der && mbedtls_x509_crt_parse_der(crt, der, len) == 0;
}

// cert was issued by ca (names and dates are not checked: the CA is pinned, and the core has no date support).
static bool issuedBy(mbedtls_x509_crt *cert, mbedtls_x509_crt *ca) {
  uint32_t flags = 0;
  int r = mbedtls_x509_crt_verify(cert, ca, nullptr, nullptr, &flags, nullptr, nullptr);
  flags &= ~(MBEDTLS_X509_BADCERT_CN_MISMATCH | MBEDTLS_X509_BADCERT_EXPIRED | MBEDTLS_X509_BADCERT_FUTURE);
  return r == 0 || (r == MBEDTLS_ERR_X509_CERT_VERIFY_FAILED && flags == 0);
}

// Days since 1970 for a civil date (Howard Hinnant's algorithm).
static int64_t days(int y, int m, int d) {
  y -= m <= 2;
  int64_t era = (y >= 0 ? y : y - 399) / 400;
  int64_t yoe = y - era * 400, doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  return era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468;
}

// ------------------------------------------------------------------ identity in NVS

static bool paired() { return devId.length() && caDer && certDer; }

static void loadIdentity() {
  devId = nv.getString("id", "");
  hubAddr = nv.getString("addr", "");
  hubName = nv.getString("hub", "Aurora");
  scopes = nv.getString("scopes", "");
  free(caDer);
  free(certDer);
  caDer = certDer = nullptr;
  caLen = nv.getBytesLength("ca");
  certLen = nv.getBytesLength("cert");
  if (caLen && certLen) {
    caDer = (uint8_t *)malloc(caLen);
    certDer = (uint8_t *)malloc(certLen);
    nv.getBytes("ca", caDer, caLen);
    nv.getBytes("cert", certDer, certLen);
  }
  if (!paired()) devId = "";
}

static void forget(const String &why) {
  Serial.printf("adp: unpaired (%s)\n", why.c_str());
  for (const char *k : {"id", "addr", "hub", "scopes", "ca", "cert"}) nv.remove(k);
  loadIdentity();
  setState(UNPAIRED, why);
}

static bool ensureKey() {
  if (keyReady) return true;
  mbedtls_pk_init(&devKey);
  String pem = nv.getString("key", "");
  if (pem.length()) {
    if (mbedtls_pk_parse_key(&devKey, (const uint8_t *)pem.c_str(), pem.length() + 1, nullptr, 0,
                             mbedtls_ctr_drbg_random, &drbg) == 0)
      return keyReady = true;
    mbedtls_pk_free(&devKey);
    mbedtls_pk_init(&devKey);
  }
  Serial.println("adp: making the device key");
  if (mbedtls_pk_setup(&devKey, mbedtls_pk_info_from_type(MBEDTLS_PK_ECKEY)) ||
      mbedtls_ecp_gen_key(MBEDTLS_ECP_DP_SECP256R1, mbedtls_pk_ec(devKey), mbedtls_ctr_drbg_random, &drbg))
    return false;
  uint8_t buf[600];
  if (mbedtls_pk_write_key_pem(&devKey, buf, sizeof(buf))) return false;
  nv.putString("key", (const char *)buf);
  return keyReady = true;
}

// ------------------------------------------------------------------ TLS + WebSocket

struct Conn {
  int fd = -1;
  mbedtls_ssl_context ssl;
  mbedtls_ssl_config conf;
  mbedtls_x509_crt ca, own;
  bool tls = false;
  uint8_t *rx = nullptr;
  size_t rxLen = 0, rxCap = 0;
  char *msg = nullptr;           // a fragmented text message being put together
  size_t msgLen = 0;
  int closeCode = 0;
  String closeReason;
};

static int bioSend(void *ctx, const unsigned char *buf, size_t len) {
  int fd = *(int *)ctx;
  int r = ::send(fd, buf, len, 0);
  if (r < 0) return (errno == EAGAIN || errno == EWOULDBLOCK) ? MBEDTLS_ERR_SSL_WANT_WRITE : MBEDTLS_ERR_NET_SEND_FAILED;
  return r;
}

static int bioRecv(void *ctx, unsigned char *buf, size_t len, uint32_t timeout) {
  int fd = *(int *)ctx;
  fd_set rs;
  FD_ZERO(&rs);
  FD_SET(fd, &rs);
  struct timeval tv = {(time_t)(timeout / 1000), (suseconds_t)((timeout % 1000) * 1000)};
  int r = select(fd + 1, &rs, nullptr, nullptr, timeout ? &tv : nullptr);
  if (r == 0) return MBEDTLS_ERR_SSL_TIMEOUT;
  if (r < 0) return MBEDTLS_ERR_NET_RECV_FAILED;
  r = ::recv(fd, buf, len, 0);
  if (r < 0) return (errno == EAGAIN || errno == EWOULDBLOCK) ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_NET_RECV_FAILED;
  return r;     // 0: the peer closed
}

static void closeConn(Conn &c) {
  if (c.tls) {
    mbedtls_ssl_close_notify(&c.ssl);
    mbedtls_ssl_free(&c.ssl);
    mbedtls_ssl_config_free(&c.conf);
    mbedtls_x509_crt_free(&c.ca);
    mbedtls_x509_crt_free(&c.own);
    c.tls = false;
  }
  if (c.fd >= 0) ::close(c.fd);
  c.fd = -1;
  free(c.rx);
  free(c.msg);
  c.rx = nullptr;
  c.msg = nullptr;
  c.rxLen = c.rxCap = c.msgLen = 0;
}

static void splitAddr(const String &addr, String &host, int &port) {
  int colon = addr.lastIndexOf(':');
  host = colon > 0 ? addr.substring(0, colon) : addr;
  port = colon > 0 ? addr.substring(colon + 1).toInt() : DEFAULT_PORT;
  if (port <= 0) port = DEFAULT_PORT;
}

static bool sslWrite(Conn &c, const uint8_t *p, size_t n) {
  while (n) {
    int r = mbedtls_ssl_write(&c.ssl, p, n);
    if (r == MBEDTLS_ERR_SSL_WANT_WRITE || r == MBEDTLS_ERR_SSL_WANT_READ) continue;
    if (r <= 0) return false;
    p += r;
    n -= r;
  }
  return true;
}

// Reads what is there (waiting up to the conf's read timeout); 0 on timeout, -1 when closed.
static int sslRead(Conn &c, uint8_t *buf, size_t cap) {
  int r = mbedtls_ssl_read(&c.ssl, buf, cap);
  if (r > 0) return r;
  if (r == MBEDTLS_ERR_SSL_TIMEOUT || r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE) return 0;
  return -1;
}

static bool rxAppend(Conn &c, const uint8_t *p, size_t n) {
  if (c.rxLen + n > c.rxCap) {
    size_t cap = max((size_t)8192, (c.rxLen + n) * 3 / 2);
    uint8_t *b = (uint8_t *)ps_realloc(c.rx, cap);
    if (!b) return false;
    c.rx = b;
    c.rxCap = cap;
  }
  memcpy(c.rx + c.rxLen, p, n);
  c.rxLen += n;
  return true;
}

static bool openConn(Conn &c, const String &addr, const char *path, bool channel, String &err) {
  String host;
  int port;
  splitAddr(addr, host, port);
  struct addrinfo hints = {}, *res = nullptr;
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_STREAM;
  if (getaddrinfo(host.c_str(), String(port).c_str(), &hints, &res) || !res) {
    err = "cannot resolve " + host;
    return false;
  }
  c.fd = ::socket(res->ai_family, res->ai_socktype, res->ai_protocol);
  struct timeval tv = {8, 0};
  setsockopt(c.fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
  int r = ::connect(c.fd, res->ai_addr, res->ai_addrlen);
  freeaddrinfo(res);
  if (r) {
    err = "cannot reach " + addr;
    return false;
  }
  mbedtls_ssl_init(&c.ssl);
  mbedtls_ssl_config_init(&c.conf);
  mbedtls_x509_crt_init(&c.ca);
  mbedtls_x509_crt_init(&c.own);
  c.tls = true;
  mbedtls_ssl_config_defaults(&c.conf, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT);
  mbedtls_ssl_conf_rng(&c.conf, mbedtls_ctr_drbg_random, &drbg);
  mbedtls_ssl_conf_min_tls_version(&c.conf, MBEDTLS_SSL_VERSION_TLS1_2);
  if (channel) {
    if (mbedtls_x509_crt_parse_der(&c.ca, caDer, caLen) || mbedtls_x509_crt_parse_der(&c.own, certDer, certLen)) {
      err = "stored certificates unreadable";
      return false;
    }
    mbedtls_ssl_conf_authmode(&c.conf, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_ca_chain(&c.conf, &c.ca, nullptr);
    mbedtls_ssl_conf_own_cert(&c.conf, &c.own, &devKey);
  } else {
    mbedtls_ssl_conf_authmode(&c.conf, MBEDTLS_SSL_VERIFY_NONE);   // checked against the hub_ca of the answer
  }
  mbedtls_ssl_conf_read_timeout(&c.conf, 10000);
  if (mbedtls_ssl_setup(&c.ssl, &c.conf)) {
    err = "TLS setup failed";
    return false;
  }
  mbedtls_ssl_set_hostname(&c.ssl, nullptr);     // the pinned CA is the check, not a name
  mbedtls_ssl_set_bio(&c.ssl, &c.fd, bioSend, nullptr, bioRecv);
  while ((r = mbedtls_ssl_handshake(&c.ssl)) != 0) {
    if (r != MBEDTLS_ERR_SSL_WANT_READ && r != MBEDTLS_ERR_SSL_WANT_WRITE) {
      char e[100];
      mbedtls_strerror(r, e, sizeof(e));
      err = String("TLS: ") + e;
      return false;
    }
  }
  // WebSocket upgrade
  uint8_t keyRaw[16];
  esp_fill_random(keyRaw, sizeof(keyRaw));
  size_t kl = 0;
  char key[32];
  mbedtls_base64_encode((uint8_t *)key, sizeof(key), &kl, keyRaw, sizeof(keyRaw));
  key[kl] = 0;
  String req = String("GET ") + path + " HTTP/1.1\r\nHost: " + host + ":" + port +
               "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: " + key +
               "\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: adp.v1\r\n\r\n";
  if (!sslWrite(c, (const uint8_t *)req.c_str(), req.length())) {
    err = "upgrade failed";
    return false;
  }
  uint8_t buf[512];
  uint32_t t0 = millis();
  int hdrEnd = -1;
  while (hdrEnd < 0 && millis() - t0 < 10000) {
    int n = sslRead(c, buf, sizeof(buf));
    if (n < 0) break;
    if (n && !rxAppend(c, buf, n)) break;
    for (size_t i = 3; i < c.rxLen; i++)
      if (!memcmp(c.rx + i - 3, "\r\n\r\n", 4)) { hdrEnd = i + 1; break; }
  }
  if (hdrEnd < 0) {
    err = "no upgrade answer";
    return false;
  }
  String head((const char *)c.rx, hdrEnd);
  if (!head.startsWith("HTTP/1.1 101")) {
    err = "hub refused: " + head.substring(0, head.indexOf('\r'));
    return false;
  }
  // Sec-WebSocket-Accept = base64(SHA-1(key + GUID))
  String want = String(key) + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
  uint8_t sha[20];
  mbedtls_sha1((const uint8_t *)want.c_str(), want.length(), sha);
  char acc[40];
  size_t al = 0;
  mbedtls_base64_encode((uint8_t *)acc, sizeof(acc), &al, sha, 20);
  acc[al] = 0;
  String lower = head;
  lower.toLowerCase();
  int a = lower.indexOf("sec-websocket-accept:");
  if (a < 0 || head.substring(a + 21, head.indexOf('\r', a)).indexOf(acc) < 0) {
    err = "bad WebSocket answer";
    return false;
  }
  memmove(c.rx, c.rx + hdrEnd, c.rxLen - hdrEnd);
  c.rxLen -= hdrEnd;
  mbedtls_ssl_conf_read_timeout(&c.conf, 20);          // from now on short reads, so writes are not held up
  return true;
}

static bool wsSend(Conn &c, uint8_t op, const uint8_t *p, size_t n) {
  uint8_t h[14];
  size_t hl = 0;
  h[hl++] = 0x80 | op;
  if (n < 126) h[hl++] = 0x80 | n;
  else if (n < 65536) { h[hl++] = 0x80 | 126; h[hl++] = n >> 8; h[hl++] = n; }
  else {
    h[hl++] = 0x80 | 127;
    for (int k = 7; k >= 0; k--) h[hl++] = (uint64_t)n >> (8 * k);
  }
  uint8_t mask[4];
  esp_fill_random(mask, 4);
  memcpy(h + hl, mask, 4);
  hl += 4;
  if (!sslWrite(c, h, hl)) return false;
  uint8_t chunk[1024];
  for (size_t off = 0; off < n;) {
    size_t k = min(sizeof(chunk), n - off);
    for (size_t j = 0; j < k; j++) chunk[j] = p[off + j] ^ mask[(off + j) & 3];
    if (!sslWrite(c, chunk, k)) return false;
    off += k;
  }
  return true;
}

// Reads and takes apart frames. Complete text messages go to onText (which takes the buffer). -1: closed.
static int pump(Conn &c, void (*onText)(Conn &, char *, size_t)) {
  uint8_t buf[2048];
  int n = sslRead(c, buf, sizeof(buf));
  if (n < 0) return -1;
  if (n && !rxAppend(c, buf, n)) return -1;
  while (c.rxLen >= 2) {
    uint8_t b0 = c.rx[0], b1 = c.rx[1];
    size_t hl = 2;
    uint64_t len = b1 & 0x7f;
    if (len == 126) {
      if (c.rxLen < 4) break;
      len = (c.rx[2] << 8) | c.rx[3];
      hl = 4;
    } else if (len == 127) {
      if (c.rxLen < 10) break;
      len = 0;
      for (int k = 0; k < 8; k++) len = (len << 8) | c.rx[2 + k];
      hl = 10;
    }
    bool masked = b1 & 0x80;
    if (masked) hl += 4;
    if (len > MAX_MESSAGE) return -1;
    if (c.rxLen < hl + len) break;
    uint8_t *p = c.rx + hl;
    if (masked)
      for (size_t j = 0; j < len; j++) p[j] ^= c.rx[hl - 4 + (j & 3)];
    uint8_t op = b0 & 0x0f;
    bool fin = b0 & 0x80;
    if (op == 1 || (op == 0 && c.msg)) {
      if (op == 1 && c.msg) { free(c.msg); c.msg = nullptr; c.msgLen = 0; }
      char *m = (char *)ps_realloc(c.msg, c.msgLen + len + 1);
      if (!m) return -1;
      memcpy(m + c.msgLen, p, len);
      c.msg = m;
      c.msgLen += len;
      c.msg[c.msgLen] = 0;
      if (fin) {
        char *done = c.msg;
        size_t dl = c.msgLen;
        c.msg = nullptr;
        c.msgLen = 0;
        onText(c, done, dl);
      }
    } else if (op == 8) {
      c.closeCode = len >= 2 ? (p[0] << 8) | p[1] : 1005;
      c.closeReason = len > 2 ? String((const char *)p + 2, len - 2) : "";
      wsSend(c, 8, p, len >= 2 ? 2 : 0);
      return -1;
    } else if (op == 9) {
      wsSend(c, 10, p, len);
    }
    size_t used = hl + len;
    memmove(c.rx, c.rx + used, c.rxLen - used);
    c.rxLen -= used;
  }
  return 0;
}

// The next text message (pings are answered meanwhile). The caller frees it.
static char *nextText;
static size_t nextLen;
static void takeText(Conn &, char *m, size_t n) {
  free(nextText);
  nextText = m;
  nextLen = n;
}
static char *readText(Conn &c, uint32_t timeoutMs, size_t *len) {
  uint32_t t0 = millis();
  nextText = nullptr;
  while (!nextText && millis() - t0 < timeoutMs) {
    if (pump(c, takeText) < 0) break;
  }
  char *m = nextText;
  nextText = nullptr;
  *len = nextLen;
  return m;
}

static bool sendDoc(Conn &c, JsonDocument &d) {
  String s;
  serializeJson(d, s);
  return wsSend(c, 1, (const uint8_t *)s.c_str(), s.length());
}

// ------------------------------------------------------------------ pairing (§5)

static void runPairing(const String &addr) {
  if (!ensureKey()) {
    pairReq = "";
    setState(UNPAIRED, "could not make the device key");
    return;
  }
  setState(PAIRING);
  Conn c;
  String err, pairId, hubN, fail = "the pairing timed out";
  uint8_t pub[200], nonceD[16];
  size_t pubLen = publicDer(&devKey, pub, sizeof(pub));
  esp_fill_random(nonceD, sizeof(nonceD));
  mbedtls_x509_crt ca;
  mbedtls_x509_crt_init(&ca);
  uint8_t *caBytes = nullptr;
  size_t caBytesLen = 0;
  bool done = false;

  if (!openConn(c, addr, "/adp/v1/pair", false, err)) {
    fail = err;
  } else {
    JsonDocument q;
    q["t"] = "pair_request";
    JsonObject b = q["body"].to<JsonObject>();
    b["v"] = 1;
    b["kind"] = A.kind;
    b["name"] = A.name();
    b["ui"] = A.ui();
    b["sw"] = A.sw;
    b["level"] = 1;
    JsonArray w = b["wants"].to<JsonArray>();
    for (int i = 0; i < A.nWants; i++) w.add(A.wants[i]);
    b["key"] = b64url(pub, pubLen);
    b["nonce"] = b64url(nonceD, sizeof(nonceD));
    size_t ml = 0;
    char *m = sendDoc(c, q) ? readText(c, 10000, &ml) : nullptr;
    JsonDocument r;
    bool okAnswer = m && !deserializeJson(r, m, ml) && r["t"] == "pair_answer";
    free(m);
    if (!okAnswer) {
      fail = r["message"].is<const char *>() ? String((const char *)r["message"]) : "no answer from the hub";
    } else {
      JsonObject a = r["body"];
      pairId = a["pair_id"] | "";
      hubN = a["hub_name"] | "Aurora";
      caBytes = unb64url(a["hub_ca"] | "", &caBytesLen);
      size_t nhLen = 0;
      uint8_t *nonceH = unb64url(a["nonce"] | "", &nhLen);
      const mbedtls_x509_crt *peer = mbedtls_ssl_get_peer_cert(&c.ssl);
      if (!caBytes || !nonceH || !parseCert(&ca, caBytes, caBytesLen)) {
        fail = "bad answer from the hub";
      } else if (!peer || !issuedBy((mbedtls_x509_crt *)peer, &ca)) {
        fail = "the hub's TLS certificate is not from its authority";      // a man in the middle?
      } else {
        Framer f;
        f.s("adp-v1-sas").b(caBytes, caBytesLen).b(pub, pubLen).b(nonceD, sizeof(nonceD)).b(nonceH, nhLen);
        uint8_t h[32];
        f.sha(h);
        uint64_t v = 0;
        for (int i = 0; i < 32; i++) v = (v * 256 + h[i]) % 1000000;
        char code[8];
        snprintf(code, sizeof(code), "%06u", (unsigned)v);
        timeOffset = (int64_t)(a["expires"] | 0LL) - PAIR_WAIT_S - nowS();
        setState(PAIRING, "", code);
        Serial.printf("adp: pairing with %s, code %s\n", hubN.c_str(), code);
        // poll every 2 s, signed, until the user approves on Aurora's Devices page
        for (uint32_t t0 = millis(); !done && millis() - t0 < PAIR_WAIT_S * 1000;) {
          if (cancelReq || pairReq != addr) { fail = "cancelled"; break; }
          Framer pf;
          pf.s("adp-v1-poll").s(pairId).i(hubNow() / 60);
          JsonDocument pq;
          pq["t"] = "pair_poll";
          pq["sig"] = signB64(pf);
          size_t pl = 0;
          char *pm = sendDoc(c, pq) ? readText(c, 10000, &pl) : nullptr;
          JsonDocument pr;
          bool ok = pm && !deserializeJson(pr, pm, pl);
          free(pm);
          if (!ok) { fail = "connection lost"; break; }
          if (pr["t"] == "error") { fail = String((const char *)(pr["message"] | "refused")); break; }
          String s = pr["body"]["status"] | "";
          if (s == "rejected") { fail = "the pairing was rejected"; break; }
          if (s == "approved") {
            String id = pr["body"]["device_id"] | "";
            size_t cl = 0;
            uint8_t *cert = unb64url(pr["body"]["cert"] | "", &cl);
            mbedtls_x509_crt crt;
            bool good = parseCert(&crt, cert, cl) && issuedBy(&crt, &ca);
            if (good) {
              uint8_t cp[200];
              size_t cpl = publicDer(&crt.pk, cp, sizeof(cp));
              char dn[80];
              mbedtls_x509_dn_gets(dn, sizeof(dn), &crt.subject);
              good = cpl == pubLen && !memcmp(cp, pub, pubLen) && String(dn) == "CN=" + id;
            }
            mbedtls_x509_crt_free(&crt);
            if (!good) {
              free(cert);
              fail = "the certificate is not for this device";
              break;
            }
            String sc;
            serializeJson(pr["body"]["scopes"], sc);
            nv.putBytes("ca", caBytes, caBytesLen);
            nv.putBytes("cert", cert, cl);
            nv.putString("id", id);
            nv.putString("addr", addr);
            nv.putString("hub", hubN);
            nv.putString("scopes", sc);
            free(cert);
            loadIdentity();
            Serial.printf("adp: paired with %s as %s\n", hubN.c_str(), id.c_str());
            done = true;
            break;
          }
          for (uint32_t w0 = millis(); millis() - w0 < POLL_MS && !cancelReq && pairReq == addr;) {
            if (pump(c, takeText) < 0) { fail = "connection lost"; ok = false; break; }
            free(nextText);
            nextText = nullptr;
          }
          if (!ok) break;
        }
      }
      free(nonceH);
    }
  }
  closeConn(c);
  mbedtls_x509_crt_free(&ca);
  free(caBytes);
  if (pairReq == addr) pairReq = "";
  cancelReq = false;
  if (done) {
    setState(CONNECTING);
  } else {
    Serial.printf("adp: pairing failed: %s\n", fail.c_str());
    setState(UNPAIRED, fail);
  }
}

// ------------------------------------------------------------------ the channel (§6)

static void fillManifest(JsonDocument &m) {
  m["level"] = 1;
  m["kind"] = A.kind;
  m["name"] = A.name();
  m["sw"] = A.sw;
  m["ui"] = A.ui();
  m["tools"].to<JsonArray>();
  JsonArray w = m["wants"].to<JsonArray>();
  for (int i = 0; i < A.nWants; i++) w.add(A.wants[i]);
  A.manifest(m);
}

static String manifestHash() {
  JsonDocument m;
  fillManifest(m);
  String s;
  serializeJson(m, s);
  uint8_t h[32];
  mbedtls_sha256((const uint8_t *)s.c_str(), s.length(), h, 0);
  char hex[65];
  for (int i = 0; i < 32; i++) sprintf(hex + 2 * i, "%02x", h[i]);
  return String(hex);
}

static void applyPrefs(JsonObjectConst p) {
  if (p.isNull()) return;
  lock();
  if (p["listen"].is<bool>()) st.listen = p["listen"];
  if (p["speak"].is<bool>()) st.speak = p["speak"];
  if (p["wake_word"].is<const char *>()) st.wakeWord = (const char *)p["wake_word"];
  if (p["language"].is<const char *>()) st.language = (const char *)p["language"];
  if (p["wake_model"].is<JsonObjectConst>()) {
    st.wakeModel = "";
    serializeJson(p["wake_model"], st.wakeModel);
  } else if (p["wake_word"].is<const char *>() || !p["wake_model"].isUnbound()) {
    st.wakeModel = "null";     // a new word without a model in this device's formats
  }
  Status s = st;
  unlock();
  if (A.prefs) A.prefs(s);
}

static bool giveWaiter(const String &re, char *raw, size_t len) {
  bool taken = false;
  lock();
  for (Waiter &w : waiters)
    if (w.active && w.id == re && !w.raw) {
      w.raw = raw;
      w.len = len;
      taken = true;
      xSemaphoreGive(w.sem);
      break;
    }
  unlock();
  return taken;
}

static void onChannelText(Conn &c, char *raw, size_t len) {
  JsonDocument filter, d;
  for (const char *k : {"t", "id", "re", "phase", "values", "scopes", "code", "message", "exp", "sig", "cert"})
    filter[k] = true;
  if (deserializeJson(d, raw, len, DeserializationOption::Filter(filter))) {
    free(raw);
    return;
  }
  String t = d["t"] | "", re = d["re"] | "";
  if (re.length() && (t == "answer" || t == "granted" || t == "reply" || t == "error") && giveWaiter(re, raw, len))
    return;
  if (t == "say" && A.say) {
    A.say(raw, len);
    return;
  }
  if (t == "hush") {
    if (A.hush) A.hush();
  } else if (t == "phase") {
    if (A.phase) A.phase(d["phase"] | "");
  } else if (t == "config") {
    JsonDocument prefs, rest;
    for (JsonPair kv : d["values"].as<JsonObject>()) {
      String k = kv.key().c_str();
      if (k.startsWith("aurora_")) prefs[k.substring(7)] = kv.value();
      else rest[k] = kv.value();
    }
    if (prefs.size()) applyPrefs(prefs.as<JsonObjectConst>());
    if (rest.size()) {
      if (A.apply) A.apply(rest.as<JsonObjectConst>());
      sendSettings = true;
    }
  } else if (t == "scopes") {
    String sc;
    serializeJson(d["scopes"], sc);
    scopes = sc;
    nv.putString("scopes", sc);
  } else if (t == "call" || t == "read") {
    JsonDocument q;
    q["t"] = "result";
    q["re"] = d["id"] | "";
    q["ok"] = false;
    q["error"]["code"] = "unknown_tool";
    q["error"]["message"] = "this device has no tools";
    sendDoc(c, q);
  } else if (t == "unpair") {
    // the hub unpaired this device; its CA key signs it (§8)
    int64_t exp = d["exp"] | 0LL;
    size_t sl = 0;
    uint8_t *sig = unb64url(d["sig"] | "", &sl);
    mbedtls_x509_crt ca;
    mbedtls_x509_crt_init(&ca);
    bool ok = false;
    if (sig && exp > hubNow() && parseCert(&ca, caDer, caLen)) {
      Framer f;
      f.s("adp-v1-unpair").s(devId).s(d["id"] | "").i(exp);
      uint8_t h[32];
      f.sha(h);
      ok = mbedtls_pk_verify(&ca.pk, MBEDTLS_MD_SHA256, h, 32, sig, sl) == 0;
    }
    mbedtls_x509_crt_free(&ca);
    free(sig);
    if (ok) {
      c.closeCode = 4403;            // the channel loop forgets the identity
      c.closeReason = "unpaired from the hub";
    }
  } else if (t == "renewed") {
    size_t cl = 0;
    uint8_t *cert = unb64url(d["cert"] | "", &cl);
    mbedtls_x509_crt crt, ca;
    bool good = parseCert(&crt, cert, cl) & parseCert(&ca, caDer, caLen) && issuedBy(&crt, &ca);
    if (good) {
      uint8_t a[200], b[200];
      size_t al = publicDer(&crt.pk, a, sizeof(a)), bl = publicDer(&devKey, b, sizeof(b));
      if (al == bl && !memcmp(a, b, al)) {
        nv.putBytes("cert", cert, cl);
        loadIdentity();
        Serial.println("adp: certificate renewed");
      }
    }
    mbedtls_x509_crt_free(&crt);
    mbedtls_x509_crt_free(&ca);
    free(cert);
  } else if (t == "error") {
    Serial.printf("adp: hub error %s: %s\n", (const char *)(d["code"] | ""), (const char *)(d["message"] | ""));
  }
  free(raw);
}

static void dropWaiters() {
  lock();
  for (Waiter &w : waiters)
    if (w.active) xSemaphoreGive(w.sem);
  unlock();
  Out o;
  while (xQueueReceive(outq, &o, 0)) free(o.buf);
}

static void sendSettingsNow(Conn &c) {
  JsonDocument q;
  q["t"] = "settings";
  q["id"] = newId();
  A.settings(q["values"].to<JsonObject>());
  sendDoc(c, q);
}

static void sendManifestMsg(Conn &c) {
  JsonDocument m, q;
  fillManifest(m);
  q["t"] = "manifest";
  q["id"] = newId();
  q["manifest"] = m;
  sendDoc(c, q);
}

// true when the channel was up (a welcome came)
static bool runChannel() {
  if (!ensureKey()) {
    setState(OFFLINE, "device key unreadable");
    return false;
  }
  setState(CONNECTING);
  Conn c;
  String err;
  if (!openConn(c, hubAddr, "/adp/v1/channel", true, err)) {
    closeConn(c);
    Serial.printf("adp: channel: %s\n", err.c_str());
    setState(OFFLINE, err);
    return false;
  }
  {
    JsonDocument q;
    q["t"] = "hello";
    q["versions"].to<JsonArray>().add(1);
    q["sw"] = A.sw;
    q["manifest_hash"] = manifestHash();
    q["name"] = A.name();
    A.settings(q["settings"].to<JsonObject>());
    sendDoc(c, q);
  }
  size_t ml = 0;
  char *m = readText(c, 10000, &ml);
  JsonDocument w;
  bool ok = m && !deserializeJson(w, m, ml);
  free(m);
  if (!ok || w["t"] == "revoked") {
    bool revoked = w["t"] == "revoked" ||
                   (c.closeCode == 4403 && (c.closeReason == "revoked" || c.closeReason == "replaced certificate"));
    String why = c.closeCode ? "closed " + String(c.closeCode) + " " + c.closeReason : "no welcome";
    closeConn(c);
    if (revoked) forget("revoked by the hub");
    else setState(OFFLINE, why);
    return false;
  }
  if (w["t"] != "welcome") {
    closeConn(c);
    setState(OFFLINE, String((const char *)(w["message"] | "no welcome")));
    return false;
  }
  timeOffset = (int64_t)(w["time"] | 0LL) - nowS();
  String sc;
  serializeJson(w["scopes"], sc);
  scopes = sc;
  applyPrefs(w["aurora"].as<JsonObjectConst>());
  if (w["need_manifest"] | false) sendManifestMsg(c);
  {   // renewal after 240 of the certificate's 365 days (§8.4)
    mbedtls_x509_crt crt;
    if (parseCert(&crt, certDer, certLen)) {
      const mbedtls_x509_time &f = crt.valid_from;
      if (hubNow() - days(f.year, f.mon, f.day) * 86400 > 240LL * 86400) {
        JsonDocument q;
        q["t"] = "renew";
        q["id"] = newId();
        sendDoc(c, q);
      }
    }
    mbedtls_x509_crt_free(&crt);
  }
  setState(CONNECTED);
  Serial.printf("adp: connected to %s as %s\n", hubName.c_str(), devId.c_str());
  uint32_t lastPing = millis();
  for (;;) {
    Out o;
    ok = true;
    while (ok && xQueueReceive(outq, &o, 0)) {
      ok = wsSend(c, 1, (const uint8_t *)o.buf, o.len);
      free(o.buf);
    }
    if (!ok) break;
    if (sendSettings) { sendSettings = false; sendSettingsNow(c); }
    if (sendManifest) { sendManifest = false; sendManifestMsg(c); }
    if (unpairReq) {           // the user unpaired on the device: tell the hub, signed
      unpairReq = false;
      String id = newId();
      int64_t exp = hubNow() + 300;
      Framer f;
      f.s("adp-v1-unpair").s(devId).s(id).i(exp);
      JsonDocument q;
      q["t"] = "unpair";
      q["id"] = id;
      q["exp"] = exp;
      q["sig"] = signB64(f);
      sendDoc(c, q);
      wsSend(c, 8, (const uint8_t *)"\x03\xe8", 2);
      closeConn(c);
      dropWaiters();
      forget("unpaired on the device");
      return true;
    }
    if (c.closeCode == 4403) break;          // a signed unpair from the hub
    if (pump(c, onChannelText) < 0) break;
    if (millis() - lastPing > PING_MS) {
      lastPing = millis();
      if (!wsSend(c, 9, (const uint8_t *)"p", 1)) break;
    }
    if (WiFi.status() != WL_CONNECTED) break;
  }
  bool revoked = c.closeCode == 4403;
  String why = c.closeCode ? "closed " + String(c.closeCode) + " " + c.closeReason : "connection lost";
  closeConn(c);
  dropWaiters();
  Serial.printf("adp: channel down (%s)\n", why.c_str());
  if (revoked) forget(why);
  else setState(OFFLINE, why);
  return true;
}

static void task(void *) {
  uint32_t backoff = 1000;
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    if (paired()) {
      if (runChannel()) backoff = 1000;
      if (!paired()) continue;
      uint32_t cap = min(backoff, (uint32_t)60000);
      uint32_t wait = cap / 2 + esp_random() % cap;
      backoff = min(backoff * 2, (uint32_t)60000);
      for (uint32_t t0 = millis(); millis() - t0 < wait && !unpairReq;) vTaskDelay(pdMS_TO_TICKS(100));
      if (unpairReq) {             // unpaired while the hub was away: forget here; the hub keeps a stale record
        unpairReq = false;
        forget("unpaired on the device");
      }
    } else if (pairReq.length()) {
      runPairing(pairReq);
    } else {
      unpairReq = false;
      vTaskDelay(pdMS_TO_TICKS(200));
    }
  }
}

// ------------------------------------------------------------------ the app's side

void begin(const App &app) {
  A = app;
  lk = xSemaphoreCreateMutex();
  outq = xQueueCreate(16, sizeof(Out));
  for (Waiter &w : waiters) w.sem = xSemaphoreCreateBinary();
  nv.begin("adp", false);
  mbedtls_entropy_init(&ent);
  mbedtls_ctr_drbg_init(&drbg);
  const char *pers = "aurora-adp";
  mbedtls_ctr_drbg_seed(&drbg, mbedtls_entropy_func, &ent, (const uint8_t *)pers, strlen(pers));
  loadIdentity();
  st.state = paired() ? OFFLINE : UNPAIRED;
  st.deviceId = devId;
  st.hubName = hubName;
  st.hubAddr = hubAddr;
  st.speak = true;
  xTaskCreatePinnedToCore(task, "adp", 16384, nullptr, 2, nullptr, 0);
}

void pair(const String &addr) {
  String a = addr;
  a.trim();
  for (const char *p : {"https://", "http://", "wss://"}) a.replace(p, "");
  int slash = a.indexOf('/');
  if (slash >= 0) a = a.substring(0, slash);
  cancelReq = false;
  pairReq = a;
}

void cancelPairing() {
  cancelReq = true;
  pairReq = "";
}

void unpair() {
  if (paired()) unpairReq = true;
}

void settingsChanged() { sendSettings = true; }
void manifestChanged() { sendManifest = true; }

bool sendRaw(char *buf, size_t len) {
  if (!connected()) {
    free(buf);
    return false;
  }
  Out o = {buf, len};
  if (xQueueSend(outq, &o, pdMS_TO_TICKS(1000)) != pdTRUE) {
    free(buf);
    return false;
  }
  return true;
}

bool send(JsonDocument &msg) {
  if (msg["id"].isNull()) msg["id"] = newId();
  size_t n = measureJson(msg);
  char *buf = (char *)ps_malloc(n + 1);
  if (!buf) return false;
  serializeJson(msg, buf, n + 1);
  return sendRaw(buf, n);
}

char *request(char *buf, size_t len, const String &id, uint32_t timeoutMs, size_t *outLen) {
  Waiter *w = nullptr;
  lock();
  for (Waiter &x : waiters)
    if (!x.active) {
      w = &x;
      w->active = true;
      w->id = id;
      w->raw = nullptr;
      w->len = 0;
      xSemaphoreTake(w->sem, 0);
      break;
    }
  unlock();
  *outLen = 0;
  if (!w) {
    free(buf);
    return nullptr;
  }
  if (sendRaw(buf, len)) xSemaphoreTake(w->sem, pdMS_TO_TICKS(timeoutMs));
  lock();
  char *raw = w->raw;
  *outLen = w->len;
  w->raw = nullptr;
  w->active = false;
  unlock();
  return raw;
}

const char *findString(const char *raw, size_t len, const char *key, size_t *outLen) {
  String k = String("\"") + key + "\"";
  const char *end = raw + len;
  for (const char *p = raw; p < end;) {
    p = strstr(p, k.c_str());
    if (!p) return nullptr;
    const char *q = p + k.length();
    while (q < end && (*q == ' ' || *q == '\n' || *q == '\t')) q++;
    if (q < end && *q == ':') {
      q++;
      while (q < end && (*q == ' ' || *q == '\n' || *q == '\t')) q++;
      if (q < end && *q == '"') {
        const char *s = q + 1, *e = s;
        while (e < end && *e != '"') e += *e == '\\' ? 2 : 1;
        *outLen = e - s;
        return s;
      }
      return nullptr;
    }
    p = q;
  }
  return nullptr;
}

}  // namespace adp
