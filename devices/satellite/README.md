# Aurora voice satellite (ESP32-S3)

A DIY smart speaker for Aurora: it hears the wake word itself, records what you say, and plays Aurora's answer.
Put one in every room. Common hobby parts, a soldering iron, and a 3D-printed case.

<p align="center">
  <img src="images/puck_render.webp" width="70%" alt="A render of the puck: dark case, the LED ring glowing around the speaker grille">
</p>

<p align="center">
  <img src="images/puck_front.webp" width="32%" alt="The puck enclosure">
  <img src="images/puck_exploded.webp" width="32%" alt="The enclosure's parts, exploded">
  <img src="images/puck_section.webp" width="32%" alt="A section through the enclosure: speaker under the LED ring, ESP32 at the back">
</p>

**What it does**
- **Wake word on the device.** It runs microWakeWord on the ESP32-S3. Aurora picks the word in Settings > Voice:
  Hey Jarvis, Alexa and Hey Mycroft are built in. Any other word is fetched from the hub into the flash, including
  your own trained one ([tutorials/wake-word](../../tutorials/wake-word)).
- **One device answers.** When several devices hear you, the hub picks the one that heard you best.
- **Talking to Aurora.** It records until you stop, sends the recording to the hub, which recognises it, and plays the
  spoken reply. Saying the wake word while Aurora speaks stops it, and it listens again.
- **Notices.** Aurora's announcements (a timer, a job that finished) play on it.
- **Pairing.** It pairs once with a six-digit code over ADP, the Aurora Device Protocol
  ([docs/adp-v1.md](../../docs/adp-v1.md)). After that it uses one channel to the hub with mutual TLS.
- **Its own settings page** at `http://<satellite>:8091/`: volume, LED brightness and colour, what the button does,
  wake word sensitivity, microphone and speaker. Aurora's Settings > Devices card links to it and switches its
  microphone and speaker.
- **Updates over Wi-Fi.** The settings page accepts a new firmware file, protected by the device's own update key.

Status: in daily use by the author, one unit. Firmware 0.5.2.

## Parts

| Part | What | Count |
|---|---|---|
| Microcontroller | ESP32-S3 dev board **N16R8** (16 MB flash, 8 MB PSRAM), e.g. YD-ESP32-S3 / "ESP32-S3-DevKitC-1 N16R8" with two USB-C ports | 1 |
| Microphones | INMP441 I2S MEMS microphone module | 2 |
| Amplifier | MAX98357A I2S class-D amplifier module | 1 |
| Speaker | 50 mm, 8 Ω, 3–5 W | 1 |
| LED ring | WS2812B ring, 12 LEDs, 50 mm outer | 1 |
| Button | 6 x 6 mm tact switch | 1 |
| Wiring | perfboard, pin headers, dupont wires; a 470 µF capacitor near the amplifier's power is recommended | |
| Case | the puck below, PLA or PETG; 8 small self-tapping screws (M2.5 into the posts, about M3 for the base) | |

Power is a single USB-C cable into the board's COM port, from a 5 V 2 A phone charger.

Module sizes, pin rows and the notes the enclosure was designed from are in [hardware/BOM.md](hardware/BOM.md).

## Wiring

| Signal | ESP32-S3 pin | Module pin |
|---|---|---|
| Microphones I2S clock | GPIO 4 | both INMP441: SCK |
| Microphones word select | GPIO 5 | both INMP441: WS |
| Microphones data | GPIO 6 | both INMP441: SD |
| Microphone channel | – | mic A: L/R to GND, mic B: L/R to 3V3 |
| Microphones power | 3V3, GND | VDD (3.3 V only), GND |
| Amplifier bit clock | GPIO 15 | MAX98357A: BCLK |
| Amplifier word select | GPIO 16 | MAX98357A: LRC |
| Amplifier data | GPIO 17 | MAX98357A: DIN |
| Amplifier power | **5V pin** (see below), GND | Vin, GND |
| LED ring data | GPIO 8 | WS2812B: DI (power from 3V3 and GND) |
| Button | GPIO 9 | one leg; the other to GND |

**The 5 V pin.** On the YD board, the 5V header pin gets no USB power until the solder pad marked **IN-OUT** on the
back is bridged with a blob of solder. Bridge it, then feed the amplifier from the 5V pin: at full volume a 3V3-fed
amplifier pulls the supply down and the chip resets. For a first test on the bench, the amplifier also runs from 3V3
at low volume.

<p align="center">
  <img src="images/wiring_schematic.webp" width="80%" alt="Wiring: both microphones, the amplifier with its speaker, the LED ring and the button on the ESP32-S3's left header">
</p>

The diagram above is the final build, made by `hardware/wiring/wiring_overview.py`. The detailed diagrams open in a
browser, with a wire list; the first two show the bench build, with the amplifier on 3V3:
[the circuit](hardware/wiring/wiring_schematic.html), [the perfboard step by step](hardware/wiring/wiring_steps.html)
and [the LED ring and button](hardware/wiring/wiring_led_button.html).

## The case

`hardware/cad/stl/` has the printable parts of the puck: 110 mm across and 62.5 mm high. Every part prints without
supports.

| File | Part |
|---|---|
| `1_shell_top_down.stl` | the top and wall, printed top down (the LED skin and the grille are the first layers) |
| `2_base.stl` | the bottom plate with the holders for the electronics; 3 screws into the shell |
| `3_holder_flat_down.stl` | holds the LED ring and the speaker under the top |
| `4_shim_x2.stl` | 1 mm plates between the ring and the holder (stop rattling) |
| `5_button.stl`, `6_button_bridge.stl` | the button cap and the plate carrying its switch |

GitHub shows each part in 3D: open [the shell](hardware/cad/stl/1_shell_top_down.stl), [the base](hardware/cad/stl/2_base.stl)
or [the holder](hardware/cad/stl/3_holder_flat_down.stl) and turn it with the mouse.

The source is `hardware/cad/puck_v1.py` ([build123d](https://github.com/gumyr/build123d)): change a size and export
the parts again. Inside the puck, the speaker faces up under the LED ring. The ESP32 stands at the back, with its
COM port at one opening. Not yet checked on a print: the height of the ESP32's USB ports and the length of the dupont
plugs.

## Firmware

Arduino IDE 2 or `arduino-cli`, the **esp32** core 3.3 (Espressif), and the libraries **ArduinoJson** 7 and
**Adafruit NeoPixel**.

```sh
arduino-cli core install esp32:esp32 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli lib install ArduinoJson "Adafruit NeoPixel"
cd devices/satellite/firmware/satellite
arduino-cli compile --fqbn "esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB,CDCOnBoot=cdc" .
arduino-cli upload  --fqbn "esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB,CDCOnBoot=cdc" -p COM4 .
```

In the Arduino IDE use the same settings: board ESP32S3 Dev Module, Flash Size 16MB, PSRAM OPI, Partition Scheme
"16M Flash (3MB APP/9.9MB FATFS)", USB CDC On Boot Enabled. The FAT partition holds the wake word models the hub
sends.

`firmware/bringup`, `mictest`, `amptest` and `ledtest` are small sketches for testing one part at a time while you
solder. `tools/mic_test.py` shows the microphones' live levels from `mictest` and records each one to a WAV file.

## Setting it up

1. **Wi-Fi.** Open a serial monitor at 921600 baud and send `wifi <name><TAB><password>`. The credentials stay in
   the device's flash, never in the code. It restarts and prints its address.
2. **Pair.** Open `http://<satellite>:8091/` and enter Aurora's address in the Aurora card. The page shows a six-digit
   code. Approve it on Aurora's home screen or in **Settings > Devices**, where the same code shows.
3. **Talk.** Say the wake word, or press the button. The ring lights while it listens.

Serial commands: `status`, `pair <address>`, `forget` (unpair), `talk`, `wake`, `volume <0-1>`, `chime`, `otakey`.

**Updates** go through the settings page. From a computer:

```sh
curl -H "Authorization: Bearer <update key>" -F firmware=@satellite.ino.bin http://<satellite>:8091/api/update
```

The update key is made on the first start and printed by the serial command `otakey`.

**Security.** The settings page has no password, like the rest of Aurora's pages it is meant for the home network
only (see [SECURITY.md](../../SECURITY.md)). Everything between the satellite and the hub goes over mutual TLS. A
firmware update needs the update key.

## License

The firmware, the case and the tools: MIT, like the rest of Aurora. `firmware/satellite/src/microfrontend` is
TensorFlow Lite Micro's audio frontend (Apache-2.0, its LICENSE is next to it). The built-in Hey Jarvis, Alexa
and Hey Mycroft models are from [esphome/micro-wake-word-models](https://github.com/esphome/micro-wake-word-models)
(Apache-2.0). The Hey Aurora model is CC BY-NC-SA 4.0 and still in development, see
[packages/wakewords](../../packages/wakewords/README.md).
