import { create } from "zustand";

export type Mode = "light" | "dark" | "system";
const KEY = "sq_theme";

function read(): Mode {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark" || v === "system") return v;
  } catch {
    /* storage unavailable */
  }
  return "system";
}

const mq = () => (typeof window !== "undefined" && window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null);
const resolve = (m: Mode): "light" | "dark" => (m === "system" ? (mq()?.matches ? "dark" : "light") : m);

function apply(r: "light" | "dark") {
  document.documentElement.classList.toggle("dark", r === "dark");
  document.documentElement.style.colorScheme = r;
}

interface ThemeState {
  mode: Mode;
  resolved: "light" | "dark";
  setMode: (m: Mode) => void;
  cycle: () => void;
}

export const useTheme = create<ThemeState>((set, get) => {
  const mode = read();
  const resolved = resolve(mode);
  apply(resolved);
  mq()?.addEventListener?.("change", () => {
    if (get().mode === "system") {
      const r = resolve("system");
      apply(r);
      set({ resolved: r });
    }
  });
  return {
    mode,
    resolved,
    setMode(m) {
      try {
        localStorage.setItem(KEY, m);
      } catch {
        /* ignore */
      }
      const r = resolve(m);
      apply(r);
      set({ mode: m, resolved: r });
    },
    cycle() {
      const order: Mode[] = ["light", "dark", "system"];
      get().setMode(order[(order.indexOf(get().mode) + 1) % order.length]);
    },
  };
});
