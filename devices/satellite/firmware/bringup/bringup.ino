// Step 1 bring-up for the YD-ESP32-S3 N16R8: on-board RGB LED, PSRAM, flash, Wi-Fi radio.
// Nothing else is connected. Output on the CH343 serial port (COM), 115200 baud.
#include <Adafruit_NeoPixel.h>
#include <WiFi.h>

#define RGB_PIN 48   // on-board WS2812; on YD boards the "RGB" solder pad may need bridging

Adafruit_NeoPixel rgb(1, RGB_PIN, NEO_GRB + NEO_KHZ800);

void report() {
  Serial.printf("\n=== bring-up ===\nchip %s rev %d, %d cores, %lu MHz\n", ESP.getChipModel(), ESP.getChipRevision(),
                ESP.getChipCores(), (unsigned long)ESP.getCpuFreqMHz());
  Serial.printf("flash %lu MB, psram %lu MB (free %lu KB), heap free %lu KB\n",
                (unsigned long)(ESP.getFlashChipSize() >> 20), (unsigned long)(ESP.getPsramSize() >> 20),
                (unsigned long)(ESP.getFreePsram() >> 10), (unsigned long)(ESP.getFreeHeap() >> 10));
  void *p = ps_malloc(4 << 20);   // 4 MB from PSRAM, write and read back
  bool ok = false;
  if (p) {
    memset(p, 0xA5, 4 << 20);
    ok = ((uint8_t *)p)[(4 << 20) - 1] == 0xA5;
    free(p);
  }
  Serial.printf("psram 4 MB write/read: %s\n", ok ? "OK" : "FAIL");
  WiFi.mode(WIFI_STA);
  int n = WiFi.scanNetworks();
  Serial.printf("wifi scan: %d networks\n", n);
  for (int i = 0; i < n && i < 8; i++)
    Serial.printf("  %-32s %4d dBm  ch %d\n", WiFi.SSID(i).c_str(), WiFi.RSSI(i), WiFi.channel(i));
  Serial.println("=== done ===");
}

void setup() {
  Serial.begin(115200);
  rgb.begin();
  rgb.setBrightness(40);
  delay(1500);
  report();
}

void loop() {
  static const uint32_t colors[] = {0xFF0000, 0x00FF00, 0x0000FF};
  static uint8_t i = 0;
  rgb.setPixelColor(0, colors[i++ % 3]);
  rgb.show();
  if (Serial.available() && Serial.read() == 'r') report();
  delay(700);
}
