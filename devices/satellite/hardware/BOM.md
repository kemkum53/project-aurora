# The satellite's parts: sizes the case was designed from

No caliper was used: every size below comes from a manufacturer drawing, a dimensioned seller image or a datasheet.
**drawing** = a manufacturer's dimension drawing, **seller** = a dimensioned seller image or text, **estimate** =
read off a photo. The case keeps a tolerance band around every value and holds parts with spring fingers, ribs,
slots or cable ties instead of tight press fits.

## ESP32-S3 board: YD-ESP32-S3 N16R8

A VCC-GND Studio design, also sold as "ESP32-S3-DevKitC-1 N16R8". Source: the vcc-gnd/YD-ESP32-S3 drawing.
- PCB 57.15 x 27.94 mm; 63.39 mm long with the WROOM-1 module overhanging the far end (**drawing**). Espressif's own
  DevKitC-1 (62.74 x 25.40) is a different board.
- Header rows 25.40 mm apart, 2 x 22 pins at 2.54 mm, the first pin 1.91 mm from the PCB end. No mounting holes.
- Two USB-C ports on the short end opposite the antenna, flush with the PCB edge, about 8.0 and 19.9 mm from the
  left long edge (**estimate**). The right one is the CH343 serial port (programming, serial, power: "COM"), the
  left one native USB (GPIO 19/20).
- RST and BOOT buttons and an RGB LED (GPIO 48) on top.
- **The 5V pin has no USB power** until the IN-OUT pad on the back is bridged (a diode blocks USB VBUS).
- Keep the antenna end free of metal, at least 5 mm from walls.

## INMP441 microphone module (2)

Source: components101 dimension and pinout images (**seller/drawing**).
- Round PCB, 14 mm, with two flat notches; about 1 mm thick.
- 6 pins in two rows of 3 at 2.54 mm, rows about 7 mm apart: L/R, WS, SCK / GND, VDD, SD.
- A **bottom-port** microphone: sound enters through a hole in the PCB under the chip, from the side without
  components. That side faces the case's sound hole, flat against it; the wires leave on the component side.
- VDD is 3.3 V only.

## MAX98357A amplifier

Source: a dimensioned seller image (**seller**).
- 18 x 19 mm, 2 mounting holes in the top corners, a 2-pin speaker terminal on top, a 7-pin header on the bottom
  edge: LRC, BCLK, DIN, GAIN, SD, GND, Vin. (Adafruit's original is 19.4 x 17.8 x 3.0 mm.)
- GAIN and SD stay unconnected: 9 dB gain, always on.

## WS2812B ring, 12 LEDs

Source: seller text and image (**seller**).
- 50 mm outside, 36 mm inside, black PCB about 1.6 mm, 5050 LEDs on the front.
- 4 pads on the back at one edge: DI, 5V, GND, DO. Runs from 3V3 here; the firmware keeps it dim while the
  amplifier plays.

## Speaker, 50 mm 8 Ω 5 W

Source: seller text (**seller**).
- 50 mm across, about 20 mm deep, 17 g, a metal frame without mounting ears: the case clamps it under the LED ring.
- Two solder tabs at the rear edge, sticking out sideways a little. Resonance about 170 Hz.

## Tact button, 6 x 6 x 4.3 mm

## Pins

| Function | GPIO |
|---|---|
| Microphones I2S SCK / WS / SD (both INMP441 on one bus; L/R: mic A to GND, mic B to 3V3) | 4 / 5 / 6 |
| Amplifier I2S BCLK / LRC / DIN | 15 / 16 / 17 |
| LED ring data | 8 |
| Button (to GND) | 9 |
| On-board RGB LED | 48 |
| Avoid | 0, 3, 45, 46 (strapping), 19/20 (USB), 35-37 (PSRAM), 43/44 (UART0) |
