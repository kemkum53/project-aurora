import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "@ui/theme.css";
import { installTips } from "@ui/tips.js";
import { initI18n } from "@ui/i18n";
import { ToastProvider } from "@ui/components";

import App from "./App";

initI18n("aurora_pc_ui");
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ToastProvider><App /></ToastProvider>
  </StrictMode>,
);

installTips();
