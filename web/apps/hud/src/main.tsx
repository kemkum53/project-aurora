import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "@ui/theme.css";
import { ToastProvider } from "@ui/components";
import { initI18n } from "@ui/i18n";
import { installTips } from "@ui/tips.js";

import "./hud.css";
import "./panels/panels.css";
import "./widgets/widgets.css";
import "./stage/stage.css";
import App from "./App";
import { startScale } from "./scale";
import { startPolling } from "./store";

// the pack kept from last time (the same key as the old page), so the page starts in the right language
initI18n("aurora_ui");
startScale();
startPolling();
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ToastProvider><App /></ToastProvider>
  </StrictMode>,
);
installTips();

// the service worker: notifications from the hub (Web Push) open /aurora; it caches nothing
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
