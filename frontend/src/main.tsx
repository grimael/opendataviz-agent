import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import { applyDocumentSettings, loadSettings } from "./lib/storage";
import "./styles/app.css";

// Apply the stored theme/language before the first paint.
try {
  applyDocumentSettings(loadSettings());
} catch {
  // ignore storage failures
}

const container = document.getElementById("root");
if (container) {
  createRoot(container).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
