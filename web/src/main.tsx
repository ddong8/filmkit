import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";

const sid = new URLSearchParams(location.search).get("screening");
const ScreeningPlayer = lazy(() => import("./components/theater/ScreeningPlayer"));

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      {sid && /^[a-f0-9]{32}$/.test(sid)
        ? <Suspense fallback={null}><ScreeningPlayer sid={sid} /></Suspense>
        : <App />}
    </ErrorBoundary>
  </StrictMode>
);
