import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TryOnModal } from "../components/store/try-on-modal";
import { vtonErrorMessage } from "../lib/vton";

const api = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiGetBlob: vi.fn(),
  apiUpload: vi.fn(),
  apiDelete: vi.fn(),
}));
vi.mock("@/lib/api", () => ({
  ...api,
  ApiError: class ApiError extends Error {
    constructor(message: string, public status?: number, public code?: string) {
      super(message);
    }
  },
}));
const session = vi.hoisted(() => ({ user: { id: 1 } as { id: number } | null }));
vi.mock("@/hooks/use-session", () => ({
  useSession: () => ({ user: session.user, isLoading: false }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => ({ usePathname: () => "/store/products/basic-tee" }));

const baseProps = {
  isOpen: true,
  onClose: vi.fn(),
  productId: 5,
  productName: "Basic Tee",
  variantId: 9,
  imageId: "img-77",
};
const doneTask = {
  id: "t1", product_id: 5, variant_id: 9, cloth_type: "upper", status: "succeeded" as const,
  engine: "fashn-v1.5", error_code: null, has_result: true, has_person_image: true,
  created_at: "2026-01-01T00:00:00Z", finished_at: "2026-01-01T00:00:05Z",
};
const quota = {
  limit: 10, used: 2, remaining: 8, retention_hours: 24,
  processor: "fashn-ai-fashn-vton-1-5.hf.space", processor_key: "a".repeat(64),
};

beforeEach(() => {
  vi.clearAllMocks();
  session.user = { id: 1 };
  api.apiGet.mockImplementation(async (path: string) =>
    path === "/vton/quota" ? quota : { items: [], total: 0 },
  );
  URL.createObjectURL = vi.fn(() => "blob:test");
  URL.revokeObjectURL = vi.fn();
});

function pickPhoto() {
  const input = document.getElementById("vton-photo") as HTMLInputElement;
  const file = new File([new Uint8Array(10)], "me.png", { type: "image/png" });
  fireEvent.change(input, { target: { files: [file] } });
}

describe("TryOnModal guidance", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows the selected photo being tried on", () => {
    render(<TryOnModal {...baseProps} imageUrl="/img/look.jpg" />);
    expect(screen.getByAltText("Photo you are trying on")).toHaveAttribute("src", "/img/look.jpg");
  });

  it("rejects a photo that is too small before upload", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn(async () => ({ width: 100, height: 120, close: vi.fn() })));
    render(<TryOnModal {...baseProps} />);
    pickPhoto();
    expect(await screen.findByRole("alert")).toHaveTextContent(/too small/);
  });

  it.each([[896, 1280], [576, 864]])("fits the full %i×%i portrait in the preview and comparison", async (width, height) => {
    vi.stubGlobal("createImageBitmap", vi.fn(async () => ({ width, height, close: vi.fn() })));
    api.apiUpload.mockResolvedValue(doneTask);
    api.apiGetBlob.mockResolvedValue(new Blob(["result"], { type: "image/png" }));
    render(<TryOnModal {...baseProps} />);
    const consent = await screen.findByRole("checkbox");
    pickPhoto();
    const preview = await screen.findByAltText("Your photo");
    fireEvent.click(consent);
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    const result = await screen.findByAltText("Try-on result");
    for (const image of [preview, screen.getByAltText("Original photo"), result]) {
      expect.soft(image).toHaveClass("object-contain");
      expect.soft(image).not.toHaveClass("object-cover");
    }
  });

  it.each(["ready", "decoding"])("discards a %s photo when viewing a past try-on", async (state) => {
    api.apiGet.mockImplementation(async (path: string) => path === "/vton/quota"
      ? quota : { items: [doneTask], total: 1 });
    api.apiGetBlob.mockResolvedValue(new Blob(["result"]));
    let finish!: () => void;
    const decoding = new Promise<void>(resolve => { finish = resolve; });
    if (state === "decoding") {
      vi.stubGlobal("createImageBitmap", async () => {
        await decoding;
        return { width: 600, height: 800 };
      });
    }
    render(<TryOnModal {...baseProps} />);
    const previous = await screen.findByRole("button", { name: /View try-on from/ });
    pickPhoto();
    if (state === "ready") {
      await screen.findByAltText("Your photo");
      fireEvent.click(screen.getByRole("checkbox"));
    }
    fireEvent.click(previous);
    await act(async () => { finish(); await decoding; });
    expect(screen.queryByAltText("Original photo")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try another photo" }));
    await screen.findByAltText("Previous try-on");
    expect(screen.queryByAltText("Your photo")).toBeNull();
    expect(screen.getByRole("checkbox")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Try it on" })).toBeDisabled();
  });

  it("does not submit the previous file or a slower selection after replacing a photo", async () => {
    render(<TryOnModal {...baseProps} />);
    const consent = await screen.findByRole("checkbox");
    pickPhoto();
    fireEvent.click(consent);
    let finishSlow!: () => void;
    const slow = new Promise<void>(resolve => { finishSlow = resolve; });
    vi.stubGlobal("createImageBitmap", async (photo: File) => {
      if (photo.name === "slow.png") await slow;
      return { width: 600, height: 800 };
    });
    const input = document.getElementById("vton-photo")!;
    const choose = (name: string) => fireEvent.change(input, {
      target: { files: [new File(["x"], name, { type: "image/png" })] },
    });
    choose("slow.png");
    expect(screen.queryByAltText("Your photo")).toBeNull();
    expect(consent).toBeDisabled();
    choose("last.png");
    await screen.findByAltText("Your photo");
    await act(async () => { finishSlow(); await slow; });
    api.apiUpload.mockResolvedValue(doneTask);
    api.apiGetBlob.mockResolvedValue(new Blob(["test"]));
    fireEvent.click(consent);
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    await screen.findByAltText("Try-on result");
    expect(api.apiUpload.mock.calls[0][1].get("person_image").name).toBe("last.png");
  });

  it.each([1200, 801])("rejects landscape photos of width %i before upload", async (width) => {
    vi.stubGlobal("createImageBitmap", vi.fn(async () => ({ width, height: 800, close: vi.fn() })));
    render(<TryOnModal {...baseProps} />);
    pickPhoto();
    expect(await screen.findByRole("alert")).toHaveTextContent(/portrait/);
    expect(screen.getByRole("checkbox")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Try it on" })).toBeDisabled();
  });

  it("sets expectations about waiting time", () => {
    render(<TryOnModal {...baseProps} />);
    expect(screen.getByText(/can take several minutes/)).toBeInTheDocument();
  });
});

describe("TryOnModal", () => {
  it("does not show a result for the previous gallery photo as the new look", async () => {
    api.apiUpload.mockResolvedValue(doneTask);
    api.apiGetBlob.mockResolvedValue(new Blob(["result"]));
    const { rerender } = render(<TryOnModal {...baseProps} imageUrl="/old.jpg" />);
    const check = await screen.findByRole("checkbox");
    pickPhoto();
    fireEvent.click(check);
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    await screen.findByAltText("Try-on result");
    rerender(<TryOnModal {...baseProps} isOpen={false} imageUrl="/old.jpg" />);
    rerender(<TryOnModal {...baseProps} imageId="img-new" imageUrl="/new.jpg" />);
    expect(screen.queryByAltText("Try-on result")).toBeNull();
    expect(screen.queryByAltText("Your photo")).toBeNull();
    expect(await screen.findByRole("checkbox")).not.toBeChecked();
    expect(screen.getByAltText("Photo you are trying on")).toHaveAttribute("src", "/new.jpg");
  });

  it.each([true, false])("retries a lost reply with the original key only for the same photo (replace %s)", async replace => {
    api.apiUpload.mockRejectedValueOnce(new TypeError("offline")).mockResolvedValue(doneTask);
    api.apiGetBlob.mockResolvedValue(new Blob(["result"]));
    render(<TryOnModal {...baseProps} />);
    const check = await screen.findByRole("checkbox");
    pickPhoto();
    fireEvent.click(check);
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    await screen.findByRole("alert");
    if (replace) pickPhoto();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    await screen.findByAltText("Try-on result");
    const keys = api.apiUpload.mock.calls.map(call => call[2]["Idempotency-Key"]);
    expect(keys).toHaveLength(2);
    expect(keys[0] === keys[1]).toBe(!replace);
  });

  it("clears the previous shopper's result, photo and consent when switching accounts", async () => {
    api.apiUpload.mockResolvedValue(doneTask);
    api.apiGetBlob.mockResolvedValue(new Blob(["x"], { type: "image/png" }));
    const { rerender } = render(<TryOnModal {...baseProps} />);
    await screen.findByText(/8 of 10 try-ons left/);
    pickPhoto();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    await screen.findByAltText("Try-on result");
    expect(screen.getByAltText("Original photo")).toBeInTheDocument();
    rerender(<TryOnModal {...baseProps} isOpen={false} />);
    session.user = null;
    rerender(<TryOnModal {...baseProps} isOpen={false} />);
    session.user = { id: 2 };
    rerender(<TryOnModal {...baseProps} />);
    expect(screen.queryByAltText("Try-on result")).toBeNull();
    expect(screen.queryByAltText("Original photo")).toBeNull();
    expect(screen.queryByAltText("Your photo")).toBeNull();
    expect(await screen.findByRole("checkbox")).not.toBeChecked();
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
  });

  it("discards a history download returned after switching accounts", async () => {
    let resolve!: (blob: Blob) => void;
    api.apiGetBlob.mockReturnValue(new Promise<Blob>((done) => { resolve = done; }));
    api.apiGet.mockImplementation(async (path: string) => path === "/vton/quota"
      ? quota : { items: session.user?.id === 1 ? [doneTask] : [], total: 1 });
    const { rerender } = render(<TryOnModal {...baseProps} />);
    await waitFor(() => expect(api.apiGetBlob).toHaveBeenCalled());
    session.user = { id: 2 };
    rerender(<TryOnModal {...baseProps} />);
    await act(async () => resolve(new Blob(["private"])));
    expect(screen.queryByAltText("Previous try-on")).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });

  it("blocks upload if the consent destination is unavailable and lets the user retry", async () => {
    api.apiGet.mockImplementation(async (path: string) => {
      if (path !== "/vton/quota") return { items: [], total: 0 };
      throw new TypeError("offline");
    });
    render(<TryOnModal {...baseProps} />);
    pickPhoto();
    const retry = await screen.findByRole("button", { name: /retry/i });
    expect(screen.getByRole("button", { name: "Try it on" })).toBeDisabled();
    api.apiGet.mockResolvedValue(quota);
    fireEvent.click(retry);
    expect(await screen.findByRole("checkbox", { name: /Hugging Face/ })).toBeEnabled();
  });

  it("asks anonymous visitors to sign in and brings them back to this product", () => {
    session.user = null;
    render(<TryOnModal {...baseProps} />);
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href", `/login?next=${encodeURIComponent("/store/products/basic-tee")}`,
    );
  });

  it("lists earlier finished try-ons for this product and reopens one", async () => {
    api.apiGet.mockImplementation(async (path: string) => {
      if (path.startsWith("/vton/tasks")) {
        return {
          items: [doneTask, { ...doneTask, id: "other", product_id: 99 }, { ...doneTask, id: "gone", has_result: false }],
          total: 3,
        };
      }
      return quota;
    });
    api.apiGetBlob.mockResolvedValue(new Blob(["x"], { type: "image/png" }));
    render(<TryOnModal {...baseProps} imageUrl="/current.jpg" />);
    const thumbs = await screen.findAllByRole("button", { name: /View try-on from/ });
    expect(thumbs).toHaveLength(1);
    expect(api.apiGetBlob).toHaveBeenCalledWith("/vton/tasks/t1/result");
    fireEvent.click(thumbs[0]);
    expect(await screen.findByAltText("Try-on result")).toBeInTheDocument();
    expect(screen.queryByAltText("Photo you are trying on")).toBeNull();
  });

  it("blocks submit until photo and consent are given", async () => {
    render(<TryOnModal {...baseProps} />);
    await screen.findByText(/8 of 10 try-ons left/);
    const submit = screen.getByRole("button", { name: "Try it on" });
    expect(submit).toBeDisabled();
    pickPhoto();
    expect(submit).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(submit).toBeEnabled();
    await waitFor(() => expect(screen.getByText(/8 of 10 try-ons left/)).toBeInTheDocument());
  });

  it("uploads with consent and idempotency key, then shows the result", async () => {
    api.apiUpload.mockResolvedValue(doneTask);
    api.apiGetBlob.mockResolvedValue(new Blob(["x"], { type: "image/png" }));
    render(<TryOnModal {...baseProps} />);
    await screen.findByText(/8 of 10 try-ons left/);
    pickPhoto();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));

    expect(await screen.findByAltText("Try-on result")).toBeInTheDocument();
    const [path, form, headers] = api.apiUpload.mock.calls[0];
    expect(path).toBe("/vton/tasks");
    expect((form as FormData).get("consent")).toBe("true");
    expect((form as FormData).get("processor_key")).toBe(quota.processor_key);
    expect((form as FormData).get("product_id")).toBe("5");
    expect((form as FormData).get("variant_id")).toBe("9");
    expect((form as FormData).get("image_id")).toBe("img-77");
    expect(headers["Idempotency-Key"]).toBeTruthy();
    expect(api.apiGetBlob).toHaveBeenCalledWith("/vton/tasks/t1/result");
  });

  it("shows a friendly message for a failed task and lets the user retry", async () => {
    api.apiUpload.mockResolvedValue({ ...doneTask, status: "failed", error_code: "no_person_detected", has_result: false });
    render(<TryOnModal {...baseProps} />);
    await screen.findByText(/8 of 10 try-ons left/);
    pickPhoto();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not detect a person/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Try it on" })).toBeInTheDocument();
  });

  it("disables the form when the daily quota is exhausted", async () => {
    api.apiGet.mockResolvedValue({ ...quota, used: 10, remaining: 0 });
    render(<TryOnModal {...baseProps} />);
    expect(await screen.findByRole("button", { name: "No try-ons left today" })).toBeDisabled();
  });
});

describe("TryOnModal long-running generation", () => {
  const running = { ...doneTask, status: "processing" as const, has_result: false };

  it("does not pair an unrelated photo with a resumed task", async () => {
    let resolve!: (page: unknown) => void;
    const history = new Promise(done => { resolve = done; });
    api.apiGet.mockImplementation(async (path: string) => {
      if (path === "/vton/quota") return quota;
      return path.startsWith("/vton/tasks?") ? history : doneTask;
    });
    api.apiGetBlob.mockResolvedValue(new Blob(["result"]));
    render(<TryOnModal {...baseProps} />);
    await screen.findByRole("checkbox");
    pickPhoto();
    await screen.findByAltText("Your photo");
    await act(async () => { resolve({ items: [running], total: 1 }); await history; });
    await screen.findByAltText("Try-on result", undefined, { timeout: 5000 });
    expect(screen.queryByAltText("Original photo")).toBeNull();
  }, 12000);

  it.each(["succeeded", "failed"])("resolves an existing task that %s while closed", async (status) => {
    let closed = false;
    api.apiGet.mockImplementation(async (path: string) => {
      if (path === "/vton/quota") return quota;
      if (path.startsWith("/vton/tasks?")) return { items: closed ? [] : [running], total: 1 };
      if (path === "/vton/tasks/t1") return status === "succeeded" ? doneTask : {
        ...doneTask, status: "failed", error_code: "no_person_detected", has_result: false,
      };
      throw new Error("Unknown task");
    });
    api.apiGetBlob.mockResolvedValue(new Blob(["x"], { type: "image/png" }));
    const { rerender } = render(<TryOnModal {...baseProps} />);
    await screen.findByRole("status");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    rerender(<TryOnModal {...baseProps} isOpen={false} />);
    closed = true;
    rerender(<TryOnModal {...baseProps} />);
    if (status === "succeeded") {
      expect(await screen.findByAltText("Try-on result", undefined, { timeout: 5000 })).toBeInTheDocument();
    } else {
      expect(await screen.findByRole("alert", undefined, { timeout: 5000 })).toHaveTextContent(/could not detect/);
    }
  }, 12000);

  it("resumes an in-flight task when the modal is reopened", async () => {
    api.apiGet.mockImplementation(async (path: string) => {
      if (path.startsWith("/vton/quota")) return { ...quota, used: 1, remaining: 9 };
      if (path.startsWith("/vton/tasks?")) return { items: [running], total: 1 };
      return { ...doneTask };
    });
    api.apiGetBlob.mockResolvedValue(new Blob(["x"], { type: "image/png" }));
    render(<TryOnModal {...baseProps} />);
    expect(await screen.findByRole("status")).toHaveTextContent(/Creating your try-on|Waiting in queue/);
    expect(await screen.findByAltText("Try-on result", undefined, { timeout: 5000 })).toBeInTheDocument();
  }, 12000);

  it("stops polling when closed while a status request is in flight", async () => {
    let release: (value: unknown) => void = () => {};
    let taskPolls = 0;
    api.apiGet.mockImplementation(async (path: string) => {
      if (path.startsWith("/vton/quota")) return { ...quota, used: 1, remaining: 9 };
      if (path.startsWith("/vton/tasks?")) return { items: [running], total: 1 };
      taskPolls += 1;
      return new Promise((resolve) => {
        release = () => resolve({ ...running });
      });
    });
    render(<TryOnModal {...baseProps} />);
    await waitFor(() => expect(taskPolls).toBe(1), { timeout: 5000 });
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    release(null);
    await new Promise((resolve) => setTimeout(resolve, 2600));
    expect(taskPolls).toBe(1);
  }, 12000);

  it("explains a long wait without telling the shopper to submit again", async () => {
    vi.useFakeTimers();
    try {
      const waiting = { ...running, status: "queued" };
      api.apiGet.mockImplementation(async (path: string) => {
        if (path.startsWith("/vton/quota")) return quota;
        return path.startsWith("/vton/tasks?") ? { items: [waiting], total: 1 } : waiting;
      });
      render(<TryOnModal {...baseProps} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
      expect(screen.getByRole("status")).not.toHaveTextContent(/one at a time/);
      await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
      expect(screen.getByRole("status")).toHaveTextContent(/one at a time/);
      // A second request is refused while this one waits.
      expect(screen.getByRole("status")).not.toHaveTextContent(/try again|worker/i);
    } finally {
      vi.useRealTimers();
    }
  });

  it("closes on Escape", async () => {
    const onClose = vi.fn();
    render(<TryOnModal {...baseProps} onClose={onClose} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });

  it("keeps polling through a transient network error", async () => {
    let polls = 0;
    api.apiUpload.mockResolvedValue({ ...doneTask, status: "queued", has_result: false });
    api.apiGetBlob.mockResolvedValue(new Blob(["x"], { type: "image/png" }));
    api.apiGet.mockImplementation(async (path: string) => {
      if (path.startsWith("/vton/quota")) return quota;
      if (path.startsWith("/vton/tasks?")) return { items: [], total: 0 };
      polls += 1;
      if (polls === 1) throw new TypeError("Failed to fetch");
      return { ...doneTask };
    });
    render(<TryOnModal {...baseProps} />);
    await screen.findByText(/8 of 10 try-ons left/);
    pickPhoto();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Try it on" }));
    expect(await screen.findByAltText("Try-on result", undefined, { timeout: 8000 })).toBeInTheDocument();
    expect(polls).toBeGreaterThanOrEqual(2);
  }, 12000);
});

describe("TryOnModal photo validation", () => {
  it("drops a previously chosen photo when the next pick is rejected", async () => {
    render(<TryOnModal {...baseProps} />);
    await screen.findByText(/8 of 10 try-ons left/);
    pickPhoto();
    fireEvent.click(screen.getByRole("checkbox"));
    const button = screen.getByRole("button", { name: "Try it on" });
    expect(button).toBeEnabled();
    const big = new File([new Uint8Array(6 * 1024 * 1024)], "big.png", { type: "image/png" });
    fireEvent.change(document.getElementById("vton-photo") as HTMLInputElement, { target: { files: [big] } });
    expect(await screen.findByRole("alert")).toHaveTextContent(/5MB/);
    expect(button).toBeDisabled();
  });
});

describe("vtonErrorMessage", () => {
  it("distinguishes service limits from user quota and unclear photos", () => {
    expect(vtonErrorMessage("engine_rate_limited")).toMatch(/service.*limit/i);
    expect(vtonErrorMessage("engine_error")).not.toMatch(/front-facing/);
    expect(vtonErrorMessage("engine_timeout")).toMatch(/too long/);
  });

  it("has messages for the new backend codes", () => {
    for (const code of ["idempotency_key_conflict", "vton_erase_failed", "expired", "cancelled", "superseded", "worker_stopped"]) {
      expect(vtonErrorMessage(code)).not.toMatch(/Unable to run/);
    }
  });

  it("maps known codes and falls back for unknown ones", () => {
    expect(vtonErrorMessage("vton_quota_exceeded")).toMatch(/come back tomorrow/);
    expect(vtonErrorMessage("zzz")).toMatch(/Unable to run/);
  });
});
