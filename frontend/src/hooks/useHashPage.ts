import { useCallback, useSyncExternalStore } from "react";

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

/** Current page from the URL hash, so refresh, back and shared links work. */
export function useHashPage<Page extends string>(pages: readonly Page[]) {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash.slice(1));
  const page = pages.find((candidate) => candidate === hash) ?? pages[0];
  const goTo = useCallback((next: Page) => {
    window.location.hash = next;
    window.scrollTo(0, 0);
  }, []);
  return [page, goTo] as const;
}
