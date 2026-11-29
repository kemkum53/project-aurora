# aurora-adp

The Aurora Device Protocol, v1. A device (a camera, a voice satellite, a coffee machine bridge) pairs with an
Aurora hub once, with a six-digit code shown on both sides, and from then on talks to it over mutual TLS.

```mermaid
sequenceDiagram
  participant D as Your device
  participant H as Hub
  participant U as You (Settings › Devices)
  D->>H: pair_request (device key, kind, name, nonce)
  H-->>D: pair_answer (home CA, nonce)
  Note over D,U: both show the same six-digit code, e.g. 482 913
  U->>H: Approve
  D->>H: pair_poll (signed with the device key)
  H-->>D: pair_status: approved + certificate
  D->>H: mutual TLS channel: tools, events, audio
```

The protocol: [docs/adp-v1.md](../../docs/adp-v1.md). Status: in use. Pairing, the channel, tools,
events, renewal and unpairing work; streams, mDNS and the config messages are not done yet.

```
pip install -e packages/adp
cd packages/adp && python -m pytest tests
```
