import { Component, StrictMode, type ErrorInfo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import logo from "./public/logo.png";
import { ROOT_FALLBACK, rootErrorDetail } from "./lib/rootError";
import "@fontsource/cormorant-garamond/400.css";
import "@fontsource/cormorant-garamond/600.css";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/700.css";
import "@fontsource/ibm-plex-mono/400.css";
import "./index.css";

// If anything in the console throws while drawing, the person sees a short message instead of a blank page. The detail
// goes to the browser console for whoever is looking into it.
class RootBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("Prophet console failed to draw:", rootErrorDetail(error), info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main role="alert" className="grid min-h-dvh place-items-center bg-night-0 p-6 text-sand-0">
        <div className="grid max-w-md gap-2">
          <h1 className="text-base font-bold">{ROOT_FALLBACK.heading}</h1>
          <p className="text-caption text-sand-1">{ROOT_FALLBACK.action}</p>
        </div>
      </main>
    );
  }
}

// The Prophet logo is the favicon too, so the browser tab matches the app.
{
  const icon = document.querySelector<HTMLLinkElement>('link[rel="icon"]') ?? document.createElement("link");
  icon.rel = "icon";
  icon.type = "image/png";
  icon.href = logo;
  document.head.appendChild(icon);
}

const root = document.getElementById("root");
if (!root) throw new Error("missing #root element");

createRoot(root).render(
  <StrictMode>
    <RootBoundary>
      <App />
    </RootBoundary>
  </StrictMode>,
);
