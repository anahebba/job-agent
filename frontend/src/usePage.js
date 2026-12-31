import { useSyncExternalStore } from "react";

const listen = (onChange) => {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
};

// The page is in the address, like #/tracker. So F5 and the back button work
export const usePage = () => useSyncExternalStore(listen, () => window.location.hash.replace(/^#\/?/, ""));
