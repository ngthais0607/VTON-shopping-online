"use client";

import { Button } from "@/components/ui/button";
import {
Dialog,
DialogContent,
DialogDescription,
DialogHeader,
DialogTitle,
} from "@/components/ui/dialog";
import { apiPut } from "@/lib/api";
import { paymentDeadlinePassed, usePaymentDeadline } from "@/hooks/use-payment-deadline";
import { ORDER_STATUS_LABELS, PAYMENT_METHOD_LABELS } from "@/lib/order-status";
import { Order, OrderPaymentMethod, OrderStatus } from "@/lib/types";
import { formatCurrency } from "@/lib/utils";
import { Banknote, Check, CheckCircle2, Loader2, Truck, XCircle } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useSWRConfig } from 'swr';

interface QuickStatusModalProps {
  order: Order | null;
  isOpen: boolean;
  onClose: () => void;
  onStatusUpdated: () => void;
}

/** Mirrors backend/app/features/orders/domain.py `_ALLOWED_TRANSITIONS`; the server stays authoritative. */
const ALLOWED_TRANSITIONS: Record<OrderPaymentMethod, Partial<Record<OrderStatus, OrderStatus[]>>> = {
  // A card order becomes paid or expired by itself, as Stripe reports it.
  stripe: {
    pending: ["cancelled"],
    paid: ["shipped", "cancelled"],
    shipped: ["delivered", "cancelled"],
    delivered: ["cancelled"],
  },
  vietqr: {
    pending: ["paid", "cancelled", "expired"],
    paid: ["shipped", "cancelled"],
    shipped: ["delivered", "cancelled"],
    delivered: ["cancelled"],
  },
  cod: {
    pending: ["confirmed", "cancelled"],
    confirmed: ["paid", "shipped", "cancelled"],
    shipped: ["paid", "delivered", "cancelled"],
    paid: ["shipped", "delivered", "cancelled"],
    delivered: ["paid", "cancelled"],
  },
};

const ACTIONS: Partial<Record<OrderStatus, { label: string; hint: string; icon: typeof Check }>> = {
  confirmed: { label: "Confirm order", hint: "Accept this COD order", icon: CheckCircle2 },
  paid: { label: "Mark as paid", hint: "Payment has been received", icon: Banknote },
  shipped: { label: "Mark as shipped", hint: "Handed over to the carrier", icon: Truck },
  delivered: { label: "Mark as delivered", hint: "Customer received the order", icon: Check },
  expired: { label: "Mark as expired", hint: "Payment window has passed", icon: XCircle },
};

/** Cancelling a card order also gives back what was paid for it. */
function refundNote(order: Order) {
  if (order.payment_method !== "stripe") return "";
  if (order.payment_status === "paid") return ` The card payment of ${formatCurrency(order.total_amount, order.currency)} is refunded in full.`;
  return order.payment_status === "pending" ? " If the customer has just paid, the payment is refunded in full." : "";
}

/** Steps nothing leads back from: they are saved only after a second click. */
const CONFIRMATIONS: Partial<Record<OrderStatus, { question: (order: Order) => string; back: string; confirm: string; danger?: boolean }>> = {
  cancelled: {
    question: order => `Cancel order #${order.id}? Reserved stock is released and this cannot be undone.${refundNote(order)}`,
    back: "Keep order",
    confirm: "Yes, cancel order",
    danger: true,
  },
  expired: {
    question: order => `Mark order #${order.id} as expired? Check that this transfer has not arrived. Reserved stock is released and this cannot be undone.`,
    back: "Go back",
    confirm: "Yes, mark as expired",
    danger: true,
  },
  paid: {
    question: order => `Mark order #${order.id} as paid? Check that you received this amount. This cannot be undone.`,
    back: "Go back",
    confirm: "Yes, mark as paid",
  },
};

export function getNextStatuses(
  order: Pick<Order, "payment_method" | "status"> & Partial<Pick<Order, "paid_at" | "payment_status" | "expires_at">>,
): OrderStatus[] {
  const next = ALLOWED_TRANSITIONS[order.payment_method]?.[order.status] ?? [];
  return order.paid_at || order.payment_status === "paid" || paymentDeadlinePassed(order)
    ? next.filter(status => status !== "paid")
    : next;
}

export function QuickStatusModal({ order, isOpen, onClose, onStatusUpdated }: QuickStatusModalProps) {
  const {mutate} = useSWRConfig();
  const [error, setError] = useState<string | null>(null);
  const [loadingStatus, setLoadingStatus] = useState<string | null>(null);
  const [asking, setAsking] = useState<OrderStatus | null>(null);
  usePaymentDeadline(isOpen ? order : null);

  if (!order) return null;

  const next = getNextStatuses(order);
  const forward = next.filter((status) => status !== "cancelled");
  const canCancel = next.includes("cancelled");
  // The payment window can close while the question is on screen.
  const target = asking && next.includes(asking) ? asking : null;
  const confirmation = target && CONFIRMATIONS[target];

  const close = () => {
    setError(null);
    setAsking(null);
    onClose();
  };

  const handleSelectStatus = async (newStatus: OrderStatus) => {
    setLoadingStatus(newStatus);
    setError(null);
    try {
      await apiPut(`/orders/${order.id}/status`, { status: newStatus });
      await mutate(key => typeof key === "string" && key.startsWith("/dashboard"));
      onStatusUpdated();
      close();
      toast.success(`Order #${order.id} is now ${ORDER_STATUS_LABELS[newStatus].toLowerCase()}.`);
    } catch (err: any) {
      setError(err.message || "Failed to update order status.");
    } finally {
      setLoadingStatus(null);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent className="admin-dialog max-w-md bg-white rounded p-6 shadow-none">
        <DialogHeader>
          <DialogTitle className="text-lg font-bold text-foreground">
            Update Order #{order.id}
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground">
            Current status: <span className="font-semibold text-foreground">{ORDER_STATUS_LABELS[order.status]}</span>
            {" · "}
            {PAYMENT_METHOD_LABELS[order.payment_method]}
          </DialogDescription>
        </DialogHeader>

        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
            {error}
          </p>
        )}

        {next.length === 0 ? (
          <p className="py-4 text-sm text-muted-foreground">
            This order is {ORDER_STATUS_LABELS[order.status].toLowerCase()} and can no longer be changed.
          </p>
        ) : target && confirmation ? (
          <div className="space-y-3 py-4">
            <p className="text-sm text-foreground">{confirmation.question(order)}</p>
            {target !== "cancelled" && (
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 rounded border border-border bg-background p-3 text-sm">
                <dt className="text-muted-foreground">Amount</dt>
                <dd className="text-right font-semibold text-foreground">{formatCurrency(order.total ?? order.total_amount, order.currency)}</dd>
              </dl>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="outline" disabled={loadingStatus !== null} onClick={() => setAsking(null)}>
                {confirmation.back}
              </Button>
              <Button
                disabled={loadingStatus !== null}
                onClick={() => handleSelectStatus(target)}
                className={confirmation.danger ? "bg-red-600 hover:bg-red-700" : undefined}
              >
                {loadingStatus === target && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                {confirmation.confirm}
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-2.5 py-4">
            {forward.map((status) => {
              const action = ACTIONS[status];
              const Icon = action?.icon ?? Check;
              return (
                <button
                  key={status}
                  type="button"
                  disabled={loadingStatus !== null}
                  onClick={() => CONFIRMATIONS[status] ? setAsking(status) : handleSelectStatus(status)}
                  className="flex w-full items-center justify-between rounded border border-border p-3.5 text-left text-sm transition-all hover:border-primary/40 hover:bg-background/80 disabled:opacity-60"
                >
                  <span className="flex items-center gap-3">
                    <Icon className="h-4 w-4" />
                    <span>
                      <span className="block font-semibold text-foreground">{action?.label ?? ORDER_STATUS_LABELS[status]}</span>
                      {action && <span className="block text-xs text-muted-foreground">{action.hint}</span>}
                    </span>
                  </span>
                  {loadingStatus === status && <Loader2 className="h-4 w-4 animate-spin text-primary" />}
                </button>
              );
            })}
          </div>
        )}

        {!target && (
          <div className="flex items-center justify-between">
            {canCancel ? (
              <Button
                variant="ghost"
                disabled={loadingStatus !== null}
                onClick={() => setAsking("cancelled")}
                className="text-xs font-semibold text-red-600 hover:bg-red-50 hover:text-red-700"
              >
                Cancel order
              </Button>
            ) : <span />}
            <Button variant="outline" onClick={close} className="rounded-md text-xs font-semibold">
              Close
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
