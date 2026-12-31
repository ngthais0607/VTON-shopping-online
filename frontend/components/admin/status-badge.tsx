import { Badge } from "@/components/ui/badge";
import { getAdminStatus, type OrderStatusTone } from "@/lib/order-status";
import type { ReactNode } from "react";

const TONES: Record<OrderStatusTone, string> = {
  amber: "border-amber-200 bg-amber-50 text-amber-700",
  blue: "border-blue-200 bg-blue-50 text-blue-700",
  green: "border-emerald-200 bg-emerald-50 text-emerald-700",
  red: "border-rose-200 bg-rose-50 text-rose-700",
  slate: "border-border bg-secondary text-muted-foreground",
};

export function ToneBadge({ tone, children }: { tone: OrderStatusTone; children: ReactNode }) {
  return <Badge variant="outline" className={TONES[tone]}>{children}</Badge>;
}

/** The one badge for order and payment states, so a state looks the same on every admin page. */
export function StatusBadge({ status }: { status: string }) {
  const { label, tone } = getAdminStatus(status);
  return <ToneBadge tone={tone}>{label}</ToneBadge>;
}
