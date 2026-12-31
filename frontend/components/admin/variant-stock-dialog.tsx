"use client";

import React, { useState, useEffect, useRef } from "react";
import { Package, AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { ProductVariant } from "@/lib/types";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';

type Adjustment = { delta: number; reason: string } | { counted_quantity: number; reason: string };
type Mode = "change" | "count";

interface VariantStockDialogProps {
  variant: ProductVariant | null;
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (data: Adjustment) => void | Promise<void>;
}

// The stored total includes every unit ever sold, so nobody can read it off a shelf.
// Staff enter what they do know: how many units came or went, or how many are there.
const MODES: { value: Mode; label: string; example: string }[] = [
  { value: "change", label: "Add or remove", example: "Delivery, return, damaged items" },
  { value: "count", label: "Shelf count", example: "What is in the shop right now" },
];

export function VariantStockDialog({ variant, isOpen, onClose, onSubmit }: VariantStockDialogProps) {
  const [mode, setMode] = useState<Mode>("change");
  const [quantity, setQuantity] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const submitting = useRef(false); // state updates are async, and a second click would add the units twice

  useEffect(() => {
    setMode("change");
    setQuantity("");
    setReason("");
    setError(null);
  }, [variant, isOpen]);

  if (!isOpen || !variant) return null;

  const units = quantity.trim() === "" ? NaN : Number(quantity);
  const available = variant.available_stock;
  const availableAfter = mode === "change" && Number.isInteger(units) && units !== 0 ? available + units : null;

  const findProblem = (): string | null => {
    if (!reason.trim()) return "Please enter a reason for the stock adjustment.";
    if (mode === "count") {
      return Number.isInteger(units) && units >= 0 ? null : "Enter the number of units you counted.";
    }
    if (availableAfter === null) return "Enter a whole number other than 0.";
    if (availableAfter < 0) return `You can remove at most ${available} units. The others are reserved or sold.`;
    return null;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting.current) return;
    const problem = findProblem();
    setError(problem);
    if (problem) return;

    submitting.current = true;
    setIsLoading(true);
    try {
      await onSubmit(
        mode === "count"
          ? { counted_quantity: units, reason: reason.trim() }
          : { delta: units, reason: reason.trim() }
      );
    } finally {
      submitting.current = false;
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={open => { if (!open && !isLoading) onClose(); }}>
      <DialogContent showCloseButton={!isLoading} className="max-h-[90dvh] max-w-md overflow-y-auto bg-card">
        <DialogHeader className="border-b border-border pb-4">
          <div className="flex items-center gap-2">
            <Package aria-hidden="true" className="w-5 h-5 text-primary" />
            <DialogTitle className="font-semibold text-base text-foreground">
              Adjust Variant Stock
            </DialogTitle>
          </div>
          <DialogDescription>Record what changed on the shelf, and why.</DialogDescription>
        </DialogHeader>

        {/* Variant summary info */}
        <div className="bg-background rounded p-4 border border-border text-xs space-y-1.5">
          <div className="flex justify-between">
            <span className="text-muted-foreground">SKU:</span>
            <span className="font-mono font-bold text-foreground">{variant.sku}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">Size / Color:</span>
            <span className="font-semibold text-foreground">
              Size {variant.size} · {variant.color_name}
            </span>
          </div>
          <div className="flex justify-between pt-1 border-t border-border/60">
            <span className="text-muted-foreground">Available to sell:</span>
            <span className="font-bold text-foreground">{available}</span>
          </div>
          <p className="text-muted-foreground text-[11px]">
            {`${variant.stock_quantity} in total, with ${variant.reserved_quantity} reserved and ${variant.sold_quantity} already sold.`}
          </p>
        </div>

        {error && (
          <div role="alert" className="p-3 bg-rose-50 border border-rose-200 rounded-md text-rose-600 text-xs font-semibold flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <fieldset>
            <legend className="text-xs font-bold text-foreground mb-1.5">What do you want to record?</legend>
            <div className="grid grid-cols-2 gap-2">
              {MODES.map(({ value, label, example }) => (
                <label
                  key={value}
                  className="flex cursor-pointer items-start gap-2 rounded-md border border-border p-3 text-xs has-[:checked]:border-primary has-[:checked]:bg-primary/5"
                >
                  <input
                    type="radio"
                    name="stock-mode"
                    value={value}
                    checked={mode === value}
                    onChange={() => { setMode(value); setQuantity(""); setError(null); }}
                    className="mt-0.5 accent-primary"
                  />
                  <span>
                    <span className="block font-semibold text-foreground">{label}</span>
                    <span className="text-muted-foreground">{example}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <div>
            <label htmlFor="stock-quantity" className="text-xs font-bold text-foreground block mb-1.5">
              {mode === "count" ? "Units counted" : "Units to add or remove"}
            </label>
            <Input
              id="stock-quantity"
              aria-describedby="stock-quantity-help"
              type="number"
              step={1}
              min={mode === "count" ? 0 : undefined}
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              className="text-sm h-10 rounded-md"
              required
            />
            <p id="stock-quantity-help" className="mt-1.5 text-[11px] text-muted-foreground">
              {mode === "count"
                ? "Count everything in the shop, including units set aside for orders that have not been shipped yet."
                : "Use a minus sign to remove units, for example -2."}
            </p>
            {availableAfter !== null && availableAfter >= 0 && (
              <p className="mt-1 text-[11px] font-semibold text-foreground">{`Available to sell afterwards: ${availableAfter}`}</p>
            )}
          </div>

          <div>
            <label htmlFor="adjust-reason" className="text-xs font-bold text-foreground block mb-1.5">
              Adjustment reason (required for audit)
            </label>
            <Input
              id="adjust-reason"
              aria-label="Adjustment reason"
              placeholder="e.g. Stock count, restock, damaged items..."
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="text-sm h-10 rounded-md"
              required
            />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              disabled={isLoading}
              className="rounded-md text-xs font-semibold"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={isLoading}
              className="bg-primary hover:bg-primary/90 text-white rounded-md text-xs font-bold px-5"
            >
              {isLoading ? "Saving..." : "Confirm Adjustment"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
