# Aurora phone app

The phone as one of Aurora's devices: it pairs with the hub over ADP (see `docs/adp-v1.md`) and brings
the HUD, notifications, Yes/No answers, a home-screen widget and phone events
(see `docs/phone-events.md`).

```sh
flutter pub get
flutter run            # an Android device or emulator; iOS needs a Mac
```

The code lives in `lib/`: `adp/` is the protocol client and `ui/` holds the pages.
