# Aurora store

Plugins that do not come with Aurora. A fresh install has none of them. A home adds the ones it wants, and from
then on each one is the user's own: it can be turned off and removed, and it is not updated with Aurora.

Until the store opens in Aurora's settings, add one by hand. Each plugin follows the same standard as any plugin
([docs/PLUGINS.md](../docs/PLUGINS.md)). To write your own, start with [tutorials/plugins](../tutorials/plugins).

<p align="center"><img src="../docs/images/pc-plugins.webp" alt="Store plugins (OBS Studio, Steam) next to the built-in ones on Aurora PC’s page" width="80%"></p>

## For Aurora PC (`pc/`)

Add one under Plugins > Add plugin > A zip file (zip the folder), or copy the folder into
`%LOCALAPPDATA%\Aurora\plugins` and press Rescan.

- `obs/`: screen recording and the replay buffer in OBS Studio (obs-websocket 5).
- `steam/`: steps for saved-task scripts (`script_tools`).
  - It signs the Steam client in as another account in the background.
  - It skips an account that is in a game.
  - It opens a page of the Steam client behind your own window.
  - Only scripts use it; the assistant does not get its tools. Older scripts' `{"do": "steam", ...}` steps run
    through it.

## For the hub (`hub/`)

Add one under Settings > Plugins > Add (a zip or a GitHub folder such as `.../tree/main/store/hub/mail`).

- `mail/`: the user's mailboxes over IMAP, read-only.
  - It lists recent mail and searches Gmail.
  - Each mail is read by a model that has no tools (`guard.py`), so a mail cannot give Aurora orders.
