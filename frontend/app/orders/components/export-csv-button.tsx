"use client";

import { Button } from "@/components/ui/button";
import { Order } from "@/lib/types";
import { Download } from "lucide-react";

interface ExportCSVButtonProps {
  orders: Order[];
}

/** Customers write some of these cells, and a spreadsheet runs a leading = + - @ as a formula. */
function textCell(value: string | null | undefined): string {
  const text = value ?? "";
  const safe = /^[=+\-@\t\r\n]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

/** Without the spaces a spreadsheet reads a number and drops the first 0. */
function phoneCell(phone: string): string {
  return textCell(phone.replace(/^(\d{4})(\d{3})(\d{3})$/, "$1 $2 $3"));
}

export function ExportCSVButton({ orders }: ExportCSVButtonProps) {
  const handleExport = () => {
    if (!orders || orders.length === 0) {
      alert("No order data available to export.");
      return;
    }

    // Prepare CSV headers & rows
    const headers = [
      "Order ID", "Product", "Quantity", "Total Amount", "Status", "Payment Status", "Created At",
      "Recipient", "Phone", "Shipping Address", "Notes",
    ];
    const rows = orders.map((o) => [
      textCell(`#${o.id}`),
      textCell(o.product_name),
      o.quantity,
      o.total_amount,
      textCell(o.status),
      textCell(o.payment_status),
      textCell(o.created_at),
      textCell(o.customer_name),
      phoneCell(o.customer_phone),
      textCell(o.shipping_address),
      textCell(o.notes),
    ]);

    const csvContent = [headers.join(","), ...rows.map((r) => r.join(","))].join("\n");
    // Excel assumes another encoding, and garbles Vietnamese, without the byte order mark.
    const blob = new Blob(["\uFEFF", csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    const dateStr = new Date().toISOString().split("T")[0];
    link.setAttribute("download", `orders-report-${dateStr}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  return (
    <Button
      onClick={handleExport}
      variant="outline"
      className="flex items-center gap-2 bg-white text-foreground hover:bg-background border-border shadow-none text-xs font-semibold"
    >
      <Download className="w-3.5 h-3.5 text-primary" />
      Export current page
    </Button>
  );
}
