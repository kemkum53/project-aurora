# web: Aurora's interfaces

The frontend, apart from the backends: React + TypeScript, built with Vite into plain files that the Python
servers only serve. One set of components and one theme for every interface.

<p align="center">
  <img src="../docs/images/hud-timer.webp" alt="apps/hud: the home screen" width="32%">
  <img src="../docs/images/settings-overview.webp" alt="apps/settings: the hub’s settings" width="32%">
  <img src="../docs/images/pc-overview.webp" alt="apps/pc: Aurora PC’s page" width="32%">
</p>

```
web/
  ui/            shared: theme.css, components.tsx, icons.tsx, i18n.ts
  apps/pc/       Aurora PC's page (served by pc/agent.py at http://127.0.0.1:8790/)
  apps/hud/      the hub's home screen (served by hub/app/web.py at /aurora)
  apps/settings/ the hub's settings and first-start setup (/settings, /setup)
  dist/<app>/    the build (not in git); the hub's apps keep their files in assets/<app>/
```

Until the hub's pages are built, /aurora and /settings answer 503 with the command that builds them.

## Develop

```
cd web
npm install
npm run dev:pc        # hot reload; /api goes to the running Aurora PC (127.0.0.1:8790)
npm run build:pc      # web/dist/pc, which pc/agent.py serves from the repository
AURORA_HUB=http://127.0.0.1:8090 npm run dev:settings   # the hub's pages with hot reload, the API from a hub
npm run build:hub     # web/dist/hud and web/dist/settings, which hub/app/web.py serves from the repository
```

Who builds them: the hub's Docker image (a Node stage in `hub/Dockerfile`), `install.sh --service` and
`install/windows/build.ps1` for the hub; `pc/install/build.ps1` and `pc/install/install.sh` for Aurora PC. Node.js is
needed only for building; the installers fetch it for the build when the system has none.

Aurora PC's installer (`pc/install/build.ps1`) builds the page itself, so building the installer needs Node.js;
the installed app does not.

## Text and languages

Every text goes through `t("English text", { vars })` (`useT()` in components, `tr()` elsewhere). The English
text is the key; the translations are Aurora's language packs: `packages/lang/locales/<code>/*ui.json`
(`{"ui": {"English": "translation"}}`, placeholders `{name}`). A text without a translation shows in English.
The backend sends the pack of the interface language (Aurora PC: `ui` in `/api/state`), so a new language needs
no rebuild.
