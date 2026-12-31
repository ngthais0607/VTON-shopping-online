import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { VietQRModal } from "../app/store/components/VietQRModal";

// The page builds its date format on import, so the phone's zone has to be set before that.
vi.hoisted(() => vi.stubEnv("TZ", "America/New_York"));

const transfer = {
  qr_url: "https://img.vietqr.io/image/ICB-0000000000-compact2.png?amount=470000&addInfo=TL18",
  bank_id: "ICB", bank_name: "VietinBank", account_no: "0000000000", account_name: "TRUELOOK",
  memo: "TL18", amount: 470000,
};

const writeText = vi.fn();
const share = vi.fn();
const picture = vi.fn();
let downloads: string[];

function onNavigator(name: string, value: unknown) {
  Object.defineProperty(navigator, name, { configurable: true, value });
}

function openDialog(expiresAt: string | null = null) {
  render(<VietQRModal vietqrData={transfer} expiresAt={expiresAt} isOpen onClose={vi.fn()} onContinue={vi.fn()} />);
}

beforeEach(() => {
  downloads = [];
  writeText.mockReset().mockResolvedValue(undefined);
  share.mockReset().mockResolvedValue(undefined);
  picture.mockReset().mockImplementation(async () => new Response(new Blob(["png"], { type: "image/png" })));
  vi.stubGlobal("fetch", picture);
  onNavigator("clipboard", { writeText });
  URL.createObjectURL = vi.fn(() => "blob:code");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    downloads.push(this.download);
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  for (const name of ["clipboard", "canShare", "share"]) Reflect.deleteProperty(navigator, name);
});

it("writes the deadline in Vietnam time, whatever zone the phone is in, and counts down", async () => {
  vi.useFakeTimers();
  vi.setSystemTime("2026-12-23T07:05:19Z");
  openDialog("2026-12-23T07:35:00Z");
  expect(screen.getByText("23/12/2026 14:35").parentElement).toHaveTextContent(
    "Transfer before 23/12/2026 14:35 (Vietnam time)",
  );
  expect(screen.getByRole("timer")).toHaveTextContent("29 min 41 s left");
  await act(async () => { vi.advanceTimersByTime(1000); });
  expect(screen.getByRole("timer")).toHaveTextContent("29 min 40 s left");
});

it("counts in hours when the shop allows a longer window", () => {
  vi.useFakeTimers();
  vi.setSystemTime("2026-12-23T07:00:30Z");
  openDialog("2026-12-23T09:15:00Z");
  expect(screen.getByRole("timer")).toHaveTextContent("2 h 14 min left");
});

it("copies the amount as plain digits, which banking apps accept", async () => {
  openDialog();
  fireEvent.click(screen.getByRole("button", { name: "Copy Amount" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Copied amount."));
  expect(writeText).toHaveBeenCalledWith("470000");
});

it("names its button after the page it opens", () => {
  openDialog();
  expect(screen.getByRole("button", { name: "View your order" })).toBeVisible();
});

it("does not label the payment code as a demo", () => {
  openDialog();
  expect(screen.getByAltText("VietQR Payment Code")).toBeInTheDocument();
  expect(screen.queryByText(/demo/i)).toBeNull();
});

it("saves the code as a PNG through the shop's own address", async () => {
  openDialog();
  fireEvent.click(screen.getByRole("button", { name: "Save QR image" }));
  await waitFor(() => expect(downloads).toEqual(["VietQR-TL18.png"]));
  const [address, options] = picture.mock.calls[0];
  const requested = new URL(address, window.location.origin);
  expect(requested.origin).toBe(window.location.origin);
  expect(requested.searchParams.get("url")).toBe(transfer.qr_url);
  expect(options.headers).toEqual({ Accept: "image/png" });
});

it("offers the share sheet on an iPhone, where a download misses the photo library", async () => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
  );
  onNavigator("canShare", () => true);
  onNavigator("share", share);
  openDialog();
  fireEvent.click(screen.getByRole("button", { name: "Save QR image" }));
  await waitFor(() => expect(share).toHaveBeenCalledTimes(1));
  const [file] = share.mock.calls[0][0].files;
  expect([file.name, file.type]).toEqual(["VietQR-TL18.png", "image/png"]);
  expect(downloads).toEqual([]);

  share.mockRejectedValueOnce(new DOMException("Share canceled", "AbortError"));
  fireEvent.click(await screen.findByRole("button", { name: "Save QR image" }));
  await waitFor(() => expect(share).toHaveBeenCalledTimes(2));
  expect(await screen.findByRole("button", { name: "Save QR image" })).toBeEnabled();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("says how to keep the code when the picture cannot be saved", async () => {
  picture.mockResolvedValueOnce(new Response("upstream image response failed", { status: 502 }));
  openDialog();
  fireEvent.click(screen.getByRole("button", { name: "Save QR image" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/take a screenshot/i);
  expect(downloads).toEqual([]);
});
