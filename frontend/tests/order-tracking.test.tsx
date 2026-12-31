import { act, fireEvent, render, screen } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import OrderTrackingPage from "../app/store/orders/[id]/page";

// The page builds its date format on import, so the phone's zone has to be set before that.
vi.hoisted(() => vi.stubEnv("TZ", "America/New_York"));

const { get, post, push, leave } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), push: vi.fn(), leave: vi.fn() }));
vi.mock("@/lib/api", () => ({ apiGet: get, apiPost: post, ApiError: Error }));
vi.mock("next/navigation", () => {
  const router = { push };
  return { useRouter: () => router };
});
vi.mock("../app/store/components/Header", () => ({ Header: () => null }));
vi.mock("../app/store/components/Footer", () => ({ Footer: () => null }));

const base = { public_code: "TEST01", total_amount: 470000, currency: "VND", timeline: [], items: [] };
const unpaid = {
  ...base, status: "pending", payment_method: "stripe", payment_status: "pending",
  expires_at: "2026-12-23T07:35:00Z", paid_at: null as string | null,
};
const paid = { ...unpaid, status: "paid", payment_status: "paid", paid_at: "2026-12-23T07:05:20Z" };
const payPage = "https://checkout.stripe.com/c/pay/cs_test_1";
const canPay = { status: "pending", payment_status: "pending", checkout_url: payPage };
const refused = (status: number, message: string) => Object.assign(new Error(message), { status });

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime("2026-12-23T07:05:00Z");
  post.mockResolvedValue(canPay);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  for (const mock of [get, post, push, leave]) mock.mockReset();
});

async function showOrder(fields: Record<string, unknown>) {
  get.mockResolvedValue({ ...base, ...fields });
  const params = Promise.resolve({ id: "TEST01" });
  await act(async () => {
    render(<SWRConfig value={{ provider: () => new Map() }}><OrderTrackingPage params={params} /></SWRConfig>);
  });
}
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it("offers the payment page of an unpaid card order, above the progress steps", async () => {
  await showOrder(unpaid);
  expect(post).toHaveBeenCalledWith("/orders/track/TEST01/payment", {});
  expect(screen.getByText(/waiting for your card payment/i)).toBeInTheDocument();
  const pay = screen.getByRole("link", { name: "Pay now" });
  expect(pay).toHaveAttribute("href", payPage);
  const progress = screen.getByRole("heading", { name: "Order progress" });
  expect(pay.compareDocumentPosition(progress)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("says in Vietnam time when an unpaid order is due, whatever zone the phone is in", async () => {
  await showOrder(unpaid);
  expect(screen.getByText("23/12/2026 14:35")).toBeInTheDocument();
  expect(screen.getByRole("timer")).toHaveTextContent("30 min 0 s left");
  await pass(1000);
  expect(screen.getByRole("timer")).toHaveTextContent("29 min 59 s left");
});

it("counts in hours when the shop allows a longer window", async () => {
  await showOrder({ ...unpaid, expires_at: "2026-12-23T09:19:30Z" });
  expect(screen.getByRole("timer")).toHaveTextContent("2 h 14 min left");
});

it("confirms the payment as soon as Stripe reports it, to a shopper coming back from there", async () => {
  let answer!: (payment: unknown) => void;
  post.mockReturnValue(new Promise(resolve => { answer = resolve; }));
  await showOrder(unpaid);
  // They may have just paid, so the page does not ask for money before Stripe has answered.
  expect(screen.queryByRole("link", { name: "Pay now" })).toBeNull();
  expect(screen.getByText(/checking your payment/i)).toBeInTheDocument();
  get.mockResolvedValue(paid);
  await act(async () => answer({ status: "paid", payment_status: "paid", checkout_url: null }));
  expect(screen.getByText("Payment successful")).toBeInTheDocument();
  expect(screen.getByText("23/12/2026 14:05")).toBeInTheDocument();
  expect(screen.queryByText(/waiting for your card payment/i)).toBeNull();
});

it("notices by itself that the payment was reported elsewhere", async () => {
  await showOrder(unpaid);
  get.mockResolvedValue(paid);
  await pass(5000);
  expect(screen.getByText("Payment successful")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Pay now" })).toBeNull();
});

it("asks Stripe again when the shopper returns to this tab", async () => {
  await showOrder(unpaid);
  await pass(6000);
  expect(post).toHaveBeenCalledTimes(1);
  get.mockResolvedValue(paid);
  post.mockResolvedValue({ status: "paid", payment_status: "paid", checkout_url: null });
  window.dispatchEvent(new Event("focus"));
  await pass(1);
  expect(post).toHaveBeenCalledTimes(2);
  expect(screen.getByText("Payment successful")).toBeInTheDocument();
});

it("stops offering payment when time runs out, even without another answer from the shop", async () => {
  await showOrder({ ...unpaid, expires_at: "2026-12-23T07:05:01Z" });
  expect(screen.getByRole("link", { name: "Pay now" })).toBeInTheDocument();
  await pass(1000);
  expect(get).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("link", { name: "Pay now" })).toBeNull();
  expect(screen.queryByRole("timer")).toBeNull();
  expect(screen.getByText(/deadline has passed/i)).toBeInTheDocument();
});

it("still asks Stripe about an order past its deadline: it may have been paid at the last moment", async () => {
  post.mockResolvedValue({ status: "pending", payment_status: "pending", checkout_url: null });
  await showOrder({ ...unpaid, expires_at: "2026-12-23T07:04:00Z" });
  expect(post).toHaveBeenCalledWith("/orders/track/TEST01/payment", {});
  expect(screen.getByText(/deadline has passed/i)).toBeInTheDocument();
});

it("says that card payment is unavailable and lets the shopper try again", async () => {
  post.mockRejectedValueOnce(refused(503, "Card payment is not available right now."));
  await showOrder(unpaid);
  expect(screen.getByRole("alert")).toHaveTextContent("Card payment is not available right now.");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Try again" })); });
  expect(screen.getByRole("link", { name: "Pay now" })).toHaveAttribute("href", payPage);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("tells how to go on when the payment page was closed early", async () => {
  post.mockResolvedValue({ ...canPay, checkout_url: null });
  await showOrder(unpaid);
  expect(screen.getByText(/cancel it in my orders and place it again/i)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Pay now" })).toBeNull();
});

it("offers nobody else to pay, and shows them no error", async () => {
  post.mockRejectedValue(refused(403, "You do not have permission to pay for this order"));
  await showOrder(unpaid);
  expect(screen.queryByRole("link", { name: "Pay now" })).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("does not offer payment again when an older poll returns after the payment", async () => {
  await showOrder(unpaid);
  let finish!: (response: unknown) => void;
  get.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  await pass(5000);
  get.mockResolvedValueOnce(paid);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Refresh order status" })); });
  expect(screen.getByText("Payment Confirmed")).toBeInTheDocument();
  await act(async () => finish(unpaid));
  expect(screen.queryByRole("link", { name: "Pay now" })).toBeNull();
  expect(screen.getByText("Payment Confirmed")).toBeInTheDocument();
});

it("shows a COD receipt separately from delivery progress, and never asks Stripe about it", async () => {
  await showOrder({ status: "delivered", payment_method: "cod", payment_status: "paid" });
  expect(screen.getByText("Delivered")).toBeInTheDocument();
  expect(screen.getByText("Paid")).toBeInTheDocument();
  expect(screen.getByText("Cash on delivery")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("shows that the money of a cancelled order was returned", async () => {
  await showOrder({ ...paid, status: "cancelled", payment_status: "refunded" });
  expect(screen.getByText("Refunded")).toBeInTheDocument();
  expect(screen.getByText(/card payment of 470\.000\s₫ was refunded in full/i)).toBeInTheDocument();
  expect(screen.queryByText(/no longer open for payment/i)).toBeNull();
  expect(screen.queryByText("Payment successful")).toBeNull();
});

it("still names the method of an order from before card payment", async () => {
  await showOrder({ status: "delivered", payment_method: "vietqr", payment_status: "paid" });
  expect(screen.getByText("VietQR transfer")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each(["stripe", "vietqr"])("places an expired %s order again, once, and goes on to pay", async method => {
  vi.stubGlobal("location", { assign: leave });
  await showOrder({ ...unpaid, status: "expired", payment_status: "expired", payment_method: method });
  post.mockReset().mockRejectedValueOnce(new Error("Unable to reach the server. Please try again."))
    .mockResolvedValueOnce({ orders: [{ public_code: "NEW01" }], payment_method: "stripe", checkout_url: payPage });
  const again = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Order again" })); });
  await again();
  expect(screen.getByRole("alert")).toHaveTextContent("Unable to reach the server");
  await again();
  expect(leave).toHaveBeenCalledWith(payPage);
  expect(document.location.pathname).toBe("/store/orders/NEW01");
  const [first, second] = post.mock.calls;
  expect(first[0]).toBe("/orders/track/TEST01/reorder");
  // The first answer may have been lost after the order was placed.
  expect(first[2]["Idempotency-Key"]).toMatch(/^[a-f0-9-]{36}$/);
  expect(second[2]).toEqual(first[2]);
});

it("opens the new order when its payment page is not ready", async () => {
  await showOrder({ ...unpaid, status: "cancelled", payment_status: "cancelled" });
  post.mockReset().mockResolvedValueOnce({ orders: [{ public_code: "NEW01" }], payment_method: "stripe", checkout_url: null });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Order again" })); });
  expect(push).toHaveBeenCalledWith("/store/orders/NEW01");
});
