# Error codes

Aurora notes what goes wrong with a code. They show up on the hub's **Settings > Problems** page with what to do,
and in the diagnostics file there (**Download diagnostics**): send that file to whoever helps you. It has no keys or
passwords (they are masked); it has your home network's addresses.

On Windows, when the hub does not start at all (so the settings page does not open), the same information comes
from `install/windows/diagnose.ps1`: see [tutorials/install](../tutorials/install/README.md#when-the-hub-does-not-start).

The codes are defined in [`hub/app/problems.py`](../hub/app/problems.py).

## The hub

| Code | What happened | What to do |
|---|---|---|
| **AUR-101** | The hub stopped unexpectedly and was started again | If it keeps happening, look at the hub's log in the diagnostics file (Download diagnostics) for the last lines before the stop. A stop right after speech recognition loads points to the graphics card: set Voice > Speech recognition > Device to CPU. |
| **AUR-102** | The hub could not start | The hub's log in the diagnostics file shows why. On Windows run install/windows/diagnose.ps1. |

## Speech recognition

| Code | What happened | What to do |
|---|---|---|
| **AUR-201** | Speech recognition could not load | Check the detail: a model download that failed needs the internet once; not enough memory needs a smaller model (Voice > Speech recognition > Model: small or base). |
| **AUR-202** | The graphics card could not run speech recognition: it runs on the CPU | Nothing to do: the CPU works, only slower. To try the card again, update the NVIDIA driver and choose Device: GPU under Voice > Speech recognition. |
| **AUR-203** | Speech recognition is not installed | Install the hub again (the setup puts faster-whisper in), or use the PC's speech recognition. |

## Services (memory, voice)

| Code | What happened | What to do |
|---|---|---|
| **AUR-301** | The memory service keeps stopping | The detail has the last lines of its log. A second copy of Aurora on this computer, or another program on port 8095, stops it: close that one, or turn memory off under Services. |
| **AUR-302** | The voice service keeps stopping | The detail has the last lines of its log. A voice that did not download needs the internet once; a program on port 10200 stops it too. |
| **AUR-303** | A service's program is not installed | Install the hub again, or turn the service off under Services. |

## The language model

| Code | What happened | What to do |
|---|---|---|
| **AUR-401** | The language model's key was refused | The key is wrong, expired or has no access to this model: enter it again under Language model. |
| **AUR-402** | The language model's limit is used up | Free models have a daily limit (OpenRouter: 50 a day without credit). Wait until tomorrow, add credit, or choose another model or provider under Language model. |
| **AUR-403** | The language model cannot be reached | The internet, the provider's address under Language model, or the provider itself is down. |
| **AUR-404** | The language model answered with an error | The detail has the provider's answer. A model name that does not exist (anymore) is the most common cause: choose the model again under Language model. |
| **AUR-405** | No language model is set up | Choose a provider, key and model under Language model. |

## Speech recognition on a graphics card

An NVIDIA card is tried in a separate process before the hub uses it (a broken CUDA library or driver can end
the process that loads it, and the hub would go with it). A card that fails the test is noted as **AUR-202** and
speech recognition runs on the CPU; the test runs again after a day, or when the driver or the model changes.

| Card | Model | Precision |
|---|---|---|
| 6 GB or more (RTX 3060 and up) | large-v3-turbo | float16 |
| 3.5 to 6 GB (GTX 1650, RTX 3050 4 GB) | small | int8 (int8_float16 on RTX) |
| GTX 16 series, MX | as above | int8 (no float16: slow or wrong there) |
| less, or no NVIDIA card | small on the CPU | int8 |

The model and the device can be chosen under **Voice > Speech recognition**.
