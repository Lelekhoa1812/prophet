import { Moon, Sun } from "lucide-react";
import { toggleTheme, useTheme } from "../lib/theme";
import { IconButton } from "./ui";

// One control, in the chrome and in Settings. The label says the mode it will turn on.
export function ThemeToggle() {
  const theme = useTheme();
  const toLight = theme === "dark";
  return (
    <IconButton
      label={toLight ? "Use light mode" : "Use dark mode"}
      icon={toLight ? <Sun aria-hidden="true" className="size-5" /> : <Moon aria-hidden="true" className="size-5" />}
      onClick={() => toggleTheme()}
    />
  );
}
