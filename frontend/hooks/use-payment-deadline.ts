import { useEffect, useReducer } from "react";
import type { Order } from "@/lib/types";

type PaymentWindow = Pick<Order, "payment_method" | "status"> & { expires_at?: string | null };

function deadline(order?: PaymentWindow | null) {
  if (!order || order.payment_method === "cod" || order.status !== "pending" || !order.expires_at) return null;
  return Date.parse(order.expires_at);
}

export function paymentDeadlinePassed(order: PaymentWindow) {
  const end = deadline(order);
  return end !== null && end <= Date.now();
}

// The server may still report pending until the next expiry job. Stop offering payment
// at the deadline even when polling is offline.
export function usePaymentDeadline(order?: PaymentWindow | null) {
  const end = deadline(order);
  const [, redraw] = useReducer((value: number) => value + 1, 0);
  useEffect(() => {
    if (end === null || !Number.isFinite(end)) return;
    const remaining = end - Date.now();
    const timer = setTimeout(redraw, Math.max(0, remaining));
    return () => clearTimeout(timer);
  }, [end]);
  return order ? paymentDeadlinePassed(order) : false;
}
