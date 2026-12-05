import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Root } from "./App";
import { loadDemoNotice } from "./demoNotice";
import { loadDemoStatus } from "./demoStatus";
import "./theme.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root element missing from index.html");

// OPS-1 part 2: the public-demo notice, when the gateway has one (404 otherwise: no notice).
void loadDemoNotice();
// H-1: the hosted demo's status (resting banner, Turnstile); 200 with `hosted: false` elsewhere.
void loadDemoStatus();

createRoot(root).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
