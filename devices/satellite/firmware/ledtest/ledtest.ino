// Step 5: WS2812B ring (12 LEDs, data on IO8, powered from 3V3 on the bench) and the button (IO9 to GND).
// Brightness is kept low: the ring shares the 3V3 regulator with the mics and the amp.
// The ring shows a slow rotating rainbow; every button press switches to the next mode and is printed.
// Serial 921600 on the CH343 port.
#include <Adafruit_NeoPixel.h>

const int LED_PIN = 8, BTN_PIN = 9, N = 12;
const uint8_t BRIGHT = 25;   // of 255

Adafruit_NeoPixel ring(N, LED_PIN, NEO_GRB + NEO_KHZ800);
int mode = 0, presses = 0;
const char *names[] = {"rainbow", "one by one red-green-blue", "listening (blue breathing)", "off"};

void show_mode(uint32_t t) {
  ring.clear();
  if (mode == 0) {
    for (int i = 0; i < N; i++) ring.setPixelColor(i, ring.ColorHSV((uint16_t)(i * 65536 / N + t * 20)));
  } else if (mode == 1) {
    // walks one LED around; colour changes every lap: checks every LED and every colour channel
    int step = (t / 150) % (N * 3);
    uint32_t col = step / N == 0 ? ring.Color(255, 0, 0) : step / N == 1 ? ring.Color(0, 255, 0) : ring.Color(0, 0, 255);
    ring.setPixelColor(step % N, col);
  } else if (mode == 2) {
    float b = 0.5f - 0.5f * cosf(t / 600.0f);
    for (int i = 0; i < N; i++) ring.setPixelColor(i, ring.Color(0, 60 * b, 255 * b));
  }
  ring.show();
}

void setup() {
  Serial.begin(921600);
  pinMode(BTN_PIN, INPUT_PULLUP);
  ring.begin();
  ring.setBrightness(BRIGHT);
  delay(500);
  Serial.printf("ledtest ready: ring on IO%d, button on IO%d, mode %s\n", LED_PIN, BTN_PIN, names[mode]);
}

void loop() {
  static bool last = HIGH;
  static uint32_t changed = 0;
  bool now = digitalRead(BTN_PIN);
  if (now != last && millis() - changed > 40) {   // debounce
    changed = millis();
    last = now;
    if (now == LOW) {
      presses++;
      mode = (mode + 1) % 4;
      Serial.printf("BUTTON pressed (%d), mode: %s\n", presses, names[mode]);
    }
  }
  if (Serial.available() && Serial.read() == 's') Serial.printf("button %s, presses %d, mode %s\n", now == LOW ? "DOWN" : "up", presses, names[mode]);
  show_mode(millis());
  delay(15);
}
