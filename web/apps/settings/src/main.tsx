import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "@ui/theme.css";
import "./settings.css";
import { installTips } from "@ui/tips.js";
import { initI18n } from "@ui/i18n";
import { ToastProvider } from "@ui/components";

import App from "./App";

// the same key as the old page and the home screen: the pack of the interface language, kept from last time
initI18n("aurora_ui");
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ToastProvider><App /></ToastProvider>
  </StrictMode>,
);

installTips();
