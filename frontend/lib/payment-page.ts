/** Leaves for Stripe. "Back" from there must show the new order: the bag it came from is empty by now. */
export function openPaymentPage(url: string, publicCode: string) {
  window.history.replaceState(null, "", `/store/orders/${publicCode}`);
  // Some browsers bring this page back just as it was left.
  window.addEventListener("pageshow", event => { if (event.persisted) window.location.reload(); });
  window.location.assign(url);
}
