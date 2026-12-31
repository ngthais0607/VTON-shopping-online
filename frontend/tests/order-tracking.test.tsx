import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import OrderTrackingPage from "../app/store/orders/[id]/page";

// The page builds its date format on import, so the phone's zone has to be set before that.
vi.hoisted(() => vi.stubEnv("TZ", "America/New_York"));

const get = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ apiGet: get, apiPost: vi.fn(), ApiError: Error }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("../app/store/components/Header", () => ({ Header: () => null }));
vi.mock("../app/store/components/Footer", () => ({ Footer: () => null }));
vi.mock("next/image", () => ({ default: ({ alt }: { alt: string }) => <span>{alt}</span> }));

afterEach(() => {
  vi.useRealTimers();
  get.mockReset();
});

async function showOrder(fields: Record<string, unknown>) {
  get.mockResolvedValueOnce({
    public_code: "TEST01", total_amount: 100, currency: "VND", timeline: [], items: [], ...fields,
  });
  const params = Promise.resolve({ id: "TEST01" });
  await act(async () => { render(<OrderTrackingPage params={params} />); });
}

it("removes transfer details when time runs out even without another status response", async () => {
  vi.useFakeTimers();
  await showOrder({
    status: "pending", payment_method: "vietqr", payment_status: "pending",
    expires_at: new Date(Date.now() + 1000).toISOString(),
    vietqr: { qr_url: "/test.png", amount: 100, memo: "TL1" },
  });
  expect(screen.getByText("VietQR Payment Code")).toBeInTheDocument();
  await act(async () => { vi.advanceTimersByTime(1000); });
  expect(get).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("VietQR Payment Code")).toBeNull();
  expect(screen.queryByText("TL1")).toBeNull();
  expect(screen.getByText(/do not transfer/i)).toBeInTheDocument();
});

const unpaidTransfer = {
  status: "pending", payment_method: "vietqr", payment_status: "pending", total_amount: 470000,
  expires_at: "2026-12-23T07:35:00Z",
  vietqr: {
    qr_url: "/test.png", bank_id: "ICB", bank_name: "VietinBank", account_no: "0000000000",
    account_name: "TRUELOOK SHOP", amount: 470000, memo: "TL18",
  },
};

it("waits for the customer's transfer instead of claiming it is being verified", async () => {
  await showOrder({ ...unpaidTransfer, expires_at: null });
  expect(screen.getByText(/waiting for your transfer/i)).toBeInTheDocument();
  expect(screen.queryByText(/awaiting administrator verification/i)).toBeNull();
});

it("shows in Vietnam time when an unpaid transfer is due", async () => {
  vi.useFakeTimers();
  vi.setSystemTime("2026-12-23T07:05:00Z");
  await showOrder(unpaidTransfer);
  expect(screen.getByText("23/12/2026 14:35")).toBeInTheDocument();
  expect(screen.getByRole("timer")).toHaveTextContent("30 min 0 s left");
});

it("puts an unpaid transfer above the progress steps", async () => {
  await showOrder({ ...unpaidTransfer, expires_at: null });
  const transfer = screen.getByRole("heading", { name: "Bank transfer details" });
  const progress = screen.getByRole("heading", { name: "Order progress" });
  expect(transfer.compareDocumentPosition(progress)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("names the account holder, so the customer can check who receives the money", async () => {
  await showOrder({ ...unpaidTransfer, expires_at: null });
  expect(screen.getByText("TRUELOOK SHOP")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copy Amount" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save QR image" })).toBeInTheDocument();
});

it("shows a COD receipt separately from delivery progress", async () => {
  await showOrder({ status: "delivered", payment_method: "cod", payment_status: "paid" });
  expect(screen.getByText("Delivered")).toBeInTheDocument();
  expect(screen.getByText("Paid")).toBeInTheDocument();
});

it("does not reopen the transfer QR when an older poll returns after payment", async () => {
  vi.useFakeTimers();
  const pending = {
    status: "pending", payment_method: "vietqr", payment_status: "pending",
    public_code: "TEST01", total_amount: 100, currency: "VND", timeline: [], items: [],
    vietqr: { qr_url: "/test.png", amount: 100, memo: "TL1" },
  };
  await showOrder(pending);
  let finish!: (response: unknown) => void;
  get.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  await act(async () => { vi.advanceTimersByTime(5000); });
  get.mockResolvedValueOnce({ ...pending, status: "paid", payment_status: "paid", vietqr: null });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Refresh order status" })); });
  expect(screen.getByText("Payment Confirmed")).toBeInTheDocument();
  await act(async () => finish(pending));
  expect(screen.queryByText("VietQR Payment Code")).toBeNull();
  expect(screen.getByText("Payment Confirmed")).toBeInTheDocument();
});

it("reports a clipboard failure instead of indicating that payment information was copied", async () => {
  const original = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  Object.defineProperty(navigator, "clipboard", {
    configurable: true, value: { writeText: vi.fn().mockImplementation(() => { throw new Error("Clipboard unavailable"); }) },
  });
  try {
    await showOrder({
      status: "pending", payment_method: "vietqr", payment_status: "pending",
      vietqr: { qr_url: "/test.png", amount: 100, memo: "TL1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Copy Transfer Memo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to copy/i);
  } finally {
    if (original) Object.defineProperty(navigator, "clipboard", original);
    else Reflect.deleteProperty(navigator, "clipboard");
  }
});
