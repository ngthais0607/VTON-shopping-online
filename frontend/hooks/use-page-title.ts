import { useEffect } from "react";

/**
 * Names the browser tab after something only the browser knows, such as the product it has just loaded.
 * Pass the address as well when the name depends on it: Next writes the title of the route again when the address changes.
 */
export function usePageTitle(name: string | null | undefined, address = "") {
  useEffect(() => {
    if (!name) return;
    const title = `${name} | TrueLook`;
    let routeTitle = "";
    const replaceRouteTitle = () => {
      // No title yet: Next is about to add its own, and writing one now would leave the page with two.
      if (!document.title || document.title === title) return false;
      routeTitle = document.title;
      document.title = title;
      return true;
    };
    replaceRouteTitle();
    // A page built per request gets the title of its route a moment later. Answer that once only:
    // a browser extension may edit titles too, and the two would never stop correcting each other.
    const late = new MutationObserver(() => { if (replaceRouteTitle()) late.disconnect(); });
    late.observe(document.head, { childList: true, characterData: true, subtree: true });
    return () => {
      late.disconnect();
      // The next page normally brings its own title. When it does not, this one must not stay behind.
      if (routeTitle && document.title === title) document.title = routeTitle;
    };
  }, [name, address]);
}
