import type { CheckoutCommand } from "./types";

const SEED = "truelook_checkout_seed";
export type CheckoutAttempt = { key: string; seed?: string; localBody?: string };

// Only a random nonce is shared across tabs. No addresses, identifiers or form
// data are written to browser storage.
function getSeed(): string {
  const existing = localStorage.getItem(SEED);
  if (existing) return existing;
  const seed = crypto.randomUUID();
  localStorage.setItem(SEED, seed);
  return seed;
}

export function resetCheckout(seed?: string) {
  try {
    if (!seed || localStorage.getItem(SEED) === seed) localStorage.removeItem(SEED);
  } catch { /* Storage is optional. */ }
}

export async function checkoutAttempt(
  buyer: number, payload: CheckoutCommand, previous: CheckoutAttempt | null,
): Promise<CheckoutAttempt> {
  const body = JSON.stringify([buyer, payload]);
  if (previous?.localBody === body) return previous;
  if (crypto.subtle) {
    try {
      const seed = navigator.locks?.request
        ? await navigator.locks.request(SEED, getSeed)
        : getSeed();
      const data = new TextEncoder().encode(seed + body);
      const digest = await crypto.subtle.digest("SHA-256", data);
      const key = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
      return { seed, key };
    } catch { /* Private browsing may block storage or locks. */ }
  }
  // Keep retries idempotent in the mounted form even without shared storage.
  return { key: crypto.randomUUID(), localBody: body };
}
