import { useSyncExternalStore } from "react";

// A tiny router. The app has a handful of pages, so a library is not needed.

const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());
window.addEventListener("popstate", tell);

export function go(path: string) {
  if (path !== location.pathname + location.search) history.pushState(null, "", path);
  window.scrollTo(0, 0);
  tell();
}

export function usePath(): string {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => location.pathname,
  );
}
