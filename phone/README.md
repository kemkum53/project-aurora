# Aurora phone app

The phone as one of Aurora's devices: it pairs with the hub over ADP (see `docs/adp-v1.md`) and brings
the HUD, notifications, Yes/No answers, a home-screen widget and phone events
(see `docs/phone-events.md`).

<p align="center">
  <img src="../docs/images/phone-home.webp" alt="The phone app's home: a timer Aurora put on the screen" width="270">
  <img src="../docs/images/phone-settings.webp" alt="The phone app's settings: sound, privacy, background and widget" width="270">
  <img src="../docs/images/hud-phone.webp" alt="The hub's home screen in a phone's browser" width="270">
</p>

```sh
flutter pub get
flutter run            # an Android device or emulator; iOS needs a Mac
```

The code lives in `lib/`: `adp/` is the protocol client and `ui/` holds the pages.
