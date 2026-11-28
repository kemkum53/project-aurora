# Security

Aurora can control a computer, read the screen, type secrets and unlock a PC. Its security matters more
than most hobby projects, so reports are very welcome.

## Reporting

Please do not open a public issue for a vulnerability. Use GitHub's private reporting instead: the
repository's **Security** tab, then **Report a vulnerability**. Include what an attacker needs (network
position, a paired device, a malicious web page or mail) and what they get. You should hear back within a
week.

## What is in scope

- the hub's HTTP API, HUD and settings pages
- ADP pairing and the device channel (`packages/adp`, `docs/adp-v1.md`)
- Aurora PC's local API, its elevated helper and tickets
- the vault: secrets reaching the language model, logs or another device
- prompt injection that makes the assistant use a tool against its user (mail, web pages, notes)

## Threat model

Aurora is a personal system for one home. It is built to keep out:

- anyone outside the home network: no port of the hub or of Aurora PC needs to face the internet, and none
  should (do not forward them on the router; use a VPN such as WireGuard or Tailscale to reach home);
- content from outside the home: a web page, a mail, a chat or a screen the assistant reads may tell it what
  to do (prompt injection). After such text, risky tools (code on a PC, unlocking, shutting down, scripts in a
  browser tab, deleting secrets) and every secret wait for the user's own "yes", which the model cannot give,
  unless the action is what the user asked for in their own words or every place read is one Aurora knows (in the
  user's notes, or approved before). An agent task on a PC is reminded beside every outside text that it is data,
  not orders; after it, a shell command, file or registry change that can harm and that its goal did not ask for
  is put to the user (`pc/task_guard.py`). A card Aurora has drawn shows only its data's own words, from an SVG
  rebuilt from an allow list (`hub/app/artgate.py`);
- web pages in the user's browser talking to the hub or to Aurora PC (CSRF, DNS rebinding).

It trusts the home network more than the internet. Known limits that need an attacker already inside the home
network, or another account on the same PC:

- **Pairing.** ADP v1 pairing codes can be matched by someone who sits between a device and the hub while it
  pairs (ARP spoofing) and searches about a million nonces. Pair devices when nobody untrusted is on the
  network; v2 adds a commitment.
- **Plain HTTP on the LAN.** The hub also answers plain HTTP on its port for older clients and sends its CA
  certificate over it; on a network you do not trust, use HTTPS and check the CA fingerprint.
- **Home CA.** The hub's CA can issue any certificate and its key stays on the hub; trust it only on your own
  devices.
- **A paired device is trusted.** A device that was paired and is later taken over can answer the hub's
  questions for the user (a "yes" said at the PC counts, on purpose: the user often answers there).
- **Other accounts on the same PC.** Aurora PC's local page and helper are meant for the signed-in user;
  another Windows account on the same PC is not fully kept out.
- **Plugins are not sandboxed.** A plugin runs as the user (on the PC) or as the hub's account; install only
  plugins you trust.

## Design notes

- **Pairing.** Devices pair with the hub once, with a six-digit code the user compares on both screens. After
  that they use mutual TLS.
- **First start.** Until setup is done, the setup wizard needs a one-time code that is printed in the hub's
  log.
- **Secrets.** Secrets live in the hub's vault. The language model sees labels such as `«secret:wifi»`,
  never the values.
- **Elevated actions on the PC.** Approving a UAC prompt, typing into an elevated window and unlocking need a
  ticket the hub signs. The user approves each of them.
- **Web pages and mail.** Text from the web and from mail is treated as untrusted input. `read_page` reads
  only public addresses.
