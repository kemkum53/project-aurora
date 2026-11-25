"""ADP: Aurora Device Protocol v1 (see docs/adp-v1.md).

    import adp
    dev = adp.Device(kind="camera", name="Living room camera")      # a device
    hub = adp.Hub(adp.store.FileStore("/state/adp"))            # the hub (Aurora)
"""

from . import crypto, pairing, store
from .device import CallInfo, Device
from .hub import AdpError, Hub
from .pairing import DevicePairing, Identity, PairingDesk, PairingError
from .tools import Enum, Image

__version__ = "0.1.0.dev0"
PROTOCOL = 1

__all__ = ["Device", "CallInfo", "Hub", "AdpError", "Enum", "Image", "crypto", "store", "pairing", "DevicePairing", "Identity",
           "PairingDesk", "PairingError", "PROTOCOL"]
