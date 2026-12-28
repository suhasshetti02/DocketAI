const STORAGE_KEY = "docketai-theme";
const VALID_PREFS = new Set(["light", "dark", "system"]);

export function getThemePref() {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && VALID_PREFS.has(saved)) return saved;
  } catch {
    // localStorage may be unavailable in restricted contexts
  }
  return "system";
}

export function resolveDark(pref) {
  if (pref === "dark") return true;
  if (pref === "light") return false;
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function applyTheme(pref) {
  const next = VALID_PREFS.has(pref) ? pref : "system";
  if (typeof document !== "undefined") {
    const useDark = resolveDark(next);
    document.documentElement.classList.toggle("dark", useDark);
    document.documentElement.dataset.themePref = next;
    document.documentElement.style.colorScheme = useDark ? "dark" : "light";
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // Ignore storage write failures
  }
  return next;
}

export function subscribeSystemTheme(onChange) {
  if (typeof window === "undefined" || !window.matchMedia) return () => {};
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const handler = () => {
    if (getThemePref() === "system") {
      applyTheme("system");
      onChange?.();
    }
  };
  if (mq.addEventListener) {
    mq.addEventListener("change", handler);
    return () => mq.removeEventListener("change", handler);
  }
  mq.addListener(handler);
  return () => mq.removeListener(handler);
}
