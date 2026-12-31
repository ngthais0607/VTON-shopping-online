import { OrderStatus } from "@/lib/types";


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

/** Money that reached the bank but did not settle the order. */
const PAYMENT_PROBLEMS: Record<string, string> = {
  late_payment: "Late payment",
  amount_mismatch: "Amount mismatch",
  duplicate_payment: "Duplicate payment",
};

/** Label and colour of an order or payment state, for every admin page. */
export function getAdminStatus(status: string): { label: string; tone: OrderStatusTone } {
  if (status in PAYMENT_PROBLEMS) return { label: PAYMENT_PROBLEMS[status], tone: "red" };
  const known = status as OrderStatus;
  return { label: ORDER_STATUS_LABELS[known] ?? status, tone: presentations[known]?.tone ?? "slate" };
}
