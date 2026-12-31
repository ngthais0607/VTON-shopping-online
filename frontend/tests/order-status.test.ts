import { describe, expect, it } from "vitest";

import { getAdminStatus, getOrderStatusPresentation } from "@/lib/order-status";
import { OrderStatus } from "@/lib/types";


describe("getOrderStatusPresentation", () => {
  it("presents confirmed as a successful COD order", () => {
    expect(getOrderStatusPresentation("confirmed")).toEqual({
      label: "COD Confirmed",
      tone: "blue",
    });
  });

  it("tells returned money apart from received money and from a problem", () => {
    expect(getAdminStatus("refunded")).toEqual({ label: "Refunded", tone: "slate" });
    expect(getAdminStatus("paid").tone).toBe("green");
    expect(getAdminStatus("amount_mismatch")).toEqual({ label: "Amount mismatch", tone: "red" });
  });

  it("returns metadata for every order status", () => {
    const statuses: OrderStatus[] = [
      "pending",
      "confirmed",
      "paid",
      "shipped",
      "delivered",
      "cancelled",
      "expired",
    ];

    for (const status of statuses) {
      const presentation = getOrderStatusPresentation(status);
      expect(presentation.label).toBeTruthy();
      expect(presentation.tone).toBeTruthy();
    }
  });
});
