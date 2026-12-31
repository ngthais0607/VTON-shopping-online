import { useState } from "react";

/** The control that is opening a dialog. A menu closes when its item opens one, so its button is what stays on the page. */
function findOpener() {
  const active = document.activeElement;
  if (!active || active === document.body) return null;
  const menuButton = active.closest('[role="menu"]')?.getAttribute("aria-labelledby");
  return menuButton ? document.getElementById(menuButton) : (active as HTMLElement);
}

/**
 * `onCloseAutoFocus` for a Radix dialog. Radix only goes back to the dialog's own trigger, and most dialogs here are opened
 * by state and have none. Call it in a component that mounts with the open dialog: the opener still has the focus then.
 */
export function useReturnFocus() {
  const [opener] = useState(findOpener);
  return (event: Event) => {
    opener?.focus();
    // Without the opener (its row was deleted, say) Radix does what it always did.
    if (opener && document.activeElement === opener) event.preventDefault();
  };
}
