"use client";

import { type ReactNode, useEffect, useState } from "react";
import useSWR from "swr";
import { ArrowRight, CheckCircle2, Clock, Loader2 } from "lucide-react";
import { usePaymentDeadline } from "@/hooks/use-payment-deadline";
import { apiPost, type ApiError } from "@/lib/api";
import type { OrderPayment, TrackingResponse } from "@/lib/types";
import { formatCurrency, vietnamTime } from "@/lib/utils";

function TimeLeft({ until }: { until: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const left = Math.max(0, Math.ceil((Date.parse(until) - now) / 1000));
  const hours = Math.floor(left / 3600);
  const minutes = Math.floor(left / 60) % 60;
  return (
    <p role="timer" className="text-sm font-semibold tabular-nums">
      {hours ? `${hours} h ${minutes} min left` : `${minutes} min ${left % 60} s left`}
    </p>
  );
}

/**
 * A card order that the shop has no payment for yet. The shop asks Stripe when this appears and
 * whenever the shopper returns to the tab, so a payment is found even if Stripe reports it to nobody.
 */
export function AwaitingPayment({ order, onSettled }: { order: TrackingResponse; onSettled: () => void }) {
  const closed = usePaymentDeadline(order);
  const { data, error, mutate } = useSWR<OrderPayment, ApiError>(
    `/orders/track/${order.public_code}/payment`,
    (path: string) => apiPost<OrderPayment>(path, {}),
    { shouldRetryOnError: false, onSuccess: payment => { if (payment.status !== "pending") onSettled(); } },
  );

  if (closed) return (
    <p role="status" className="flex items-start gap-3 border border-amber-200 bg-amber-50 p-4 text-xs leading-6 text-amber-900">
      <Clock className="mt-1 h-4 w-4 shrink-0" />
      The payment deadline has passed. If you have just paid, your payment appears here in a moment.
    </p>
  );

  let next: ReactNode = <p role="status" className="flex min-h-12 items-center gap-2 text-sm"><Loader2 className="h-4 w-4 animate-spin" />Checking your payment...</p>;
  if (data?.status === "pending") {
    next = data.checkout_url
      ? <a href={data.checkout_url} className="flex min-h-12 items-center justify-between gap-4 bg-[#1C1C1C] px-5 text-sm font-medium text-white sm:inline-flex sm:min-w-60">Pay now <ArrowRight aria-hidden="true" className="h-4 w-4" /></a>
      : <p className="text-sm leading-7">This order can no longer be paid by card. Cancel it in My orders and place it again.</p>;
  } else if (error) {
    // Not their order: there is nothing for them to do here.
    next = error.status === 403 ? null : (
      <div role="alert" className="flex flex-wrap items-center gap-x-4 text-sm">
        <p>{error.message}</p>
        <button type="button" onClick={() => void mutate()} className="min-h-11 font-medium underline underline-offset-4">Try again</button>
      </div>
    );
  }

  return (
    <div className="border border-amber-200 bg-amber-50 p-4 text-amber-900 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <p className="flex items-center gap-2 text-sm font-semibold"><Clock className="h-4 w-4 shrink-0" />Waiting for your card payment</p>
        {order.expires_at && <TimeLeft until={order.expires_at} />}
      </div>
      {order.expires_at && <p className="mb-4 mt-2 text-xs leading-6">Pay before <time dateTime={order.expires_at} className="font-semibold">{vietnamTime(order.expires_at)}</time> (Vietnam time). After that the order expires.</p>}
      {next}
    </div>
  );
}

export function PaymentReceived({ order }: { order: TrackingResponse }) {
  return (
    <div role="status" className="border border-emerald-200 bg-emerald-50 p-5 text-emerald-900">
      <p className="flex items-center gap-3 text-xl font-semibold"><CheckCircle2 className="h-6 w-6 shrink-0" />Payment successful</p>
      <p className="mt-2 text-sm leading-7">We received your card payment of {formatCurrency(order.total_amount, order.currency)}{order.paid_at && <> on <time dateTime={order.paid_at} className="font-semibold">{vietnamTime(order.paid_at)}</time> (Vietnam time)</>}.</p>
    </div>
  );
}
