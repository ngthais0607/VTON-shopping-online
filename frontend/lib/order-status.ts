import { OrderPaymentMethod, OrderStatus } from "@/lib/types";


export type OrderStatusTone = "amber" | "blue" | "green" | "red" | "slate";

const presentations: Record<OrderStatus, { label: string; tone: OrderStatusTone }> = {
  pending: { label: "Awaiting Payment", tone: "amber" },
  confirmed: { label: "COD Confirmed", tone: "blue" },
  paid: { label: "Paid", tone: "green" },
  shipped: { label: "Shipped", tone: "blue" },
  delivered: { label: "Delivered", tone: "green" },
  cancelled: { label: "Cancelled", tone: "red" },
  expired: { label: "Expired", tone: "slate" },
};

export function getOrderStatusPresentation(status: OrderStatus) {
  return presentations[status];
}

/** Admin pages use the short name of a state; shoppers read the wording above. */
export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  pending: "Pending",
  confirmed: "Confirmed",
  paid: "Paid",
  shipped: "Shipped",
  delivered: "Delivered",
  cancelled: "Cancelled",
  expired: "Expired",
};

export const PAYMENT_METHOD_LABELS: Record<OrderPaymentMethod, string> = {
  stripe: "Card",
  cod: "Cash on delivery",
  vietqr: "VietQR transfer",
};

const PAYMENT_STATES: Record<string, { label: string; tone: OrderStatusTone }> = {
  refunded: { label: "Refunded", tone: "slate" },
  // Money that arrived but did not settle the order.
  late_payment: { label: "Late payment", tone: "red" },
  amount_mismatch: { label: "Amount mismatch", tone: "red" },
  duplicate_payment: { label: "Duplicate payment", tone: "red" },
};

/** Label and colour of an order or payment state, for every admin page. */
export function getAdminStatus(status: string): { label: string; tone: OrderStatusTone } {
  if (status in PAYMENT_STATES) return PAYMENT_STATES[status];
  const known = status as OrderStatus;
  return { label: ORDER_STATUS_LABELS[known] ?? status, tone: presentations[known]?.tone ?? "slate" };
}
