# aurora-adp

The Aurora Device Protocol, v1. A device (a camera, a voice satellite, a coffee machine bridge) pairs with an
Aurora hub once, with a six-digit code shown on both sides, and from then on talks to it over mutual TLS.

The protocol: [docs/adp-v1.md](../../docs/adp-v1.md). Status: in use. Pairing, the channel, tools,
events, renewal and unpairing work; streams, mDNS and the config messages are not done yet.

```
pip install -e packages/adp
cd packages/adp && python -m pytest tests
```
