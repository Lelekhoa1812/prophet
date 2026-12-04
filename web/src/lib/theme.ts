import { useEffect, useState } from "react";

// The same key is read by the script in index.html, before the page paints.
export const THEME_KEY = "prophet.theme";
const THEME_EVENT = "prophet-theme";

export type ThemeChoice = "light" | "dark";

export function systemTheme(): ThemeChoice {
  try {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function storedTheme(): ThemeChoice | null {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

// A saved choice wins. Otherwise the page follows the system setting.
export function resolveTheme(): ThemeChoice {
  return storedTheme() ?? systemTheme();
}

export function applyTheme(theme: ThemeChoice) {
  const root = document.documentElement;
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
}

export function toggleTheme(): ThemeChoice {
  const next: ThemeChoice = resolveTheme() === "light" ? "dark" : "light";
  try {
    localStorage.setItem(THEME_KEY, next);
  } catch {
    // Private mode keeps the choice until the next reload.
  }
  applyTheme(next);
  window.dispatchEvent(new Event(THEME_EVENT));
  return next;
}

export function useTheme(): ThemeChoice {
  const [theme, setTheme] = useState<ThemeChoice>(() => resolveTheme());

  useEffect(() => {
    const sync = () => {
      const next = resolveTheme();
      applyTheme(next);
      setTheme(next);
    };
    sync();
    const media = window.matchMedia("(prefers-color-scheme: light)");
    const onMedia = () => {
      if (!storedTheme()) sync();
    };
    media.addEventListener("change", onMedia);
    window.addEventListener(THEME_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      media.removeEventListener("change", onMedia);
      window.removeEventListener(THEME_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  return theme;
}
