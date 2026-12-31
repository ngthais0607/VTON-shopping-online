"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { AlertTriangle, Loader2, ShieldCheck, Sparkles, Trash2, Upload, X } from "lucide-react";
import { toast } from "sonner";

import { apiDelete, apiGet, apiGetBlob, apiUpload } from "@/lib/api";
import { useSession } from "@/hooks/use-session";
import type { VtonQuota, VtonTask, VtonTaskPage } from "@/lib/types";
import {
  VTON_MAX_PHOTO_BYTES,
  VTON_POLL_INTERVAL_MS,
  VTON_POLL_MAX_NETWORK_ERRORS,
  VTON_POLL_TIMEOUT_MS,
  isTransientVtonError,
  isVtonTerminal,
  newIdempotencyKey,
  vtonErrorMessage,
} from "@/lib/vton";

interface TryOnModalProps {
  isOpen: boolean;
  onClose: () => void;
  productId: number;
  productName: string;
  variantId?: number;
  imageId?: string;
  /** Photo being tried on, shown so shoppers can see which look they picked. */
  imageUrl?: string;
}

type Phase = "form" | "working" | "done" | "failed";

export function TryOnModal(props: TryOnModalProps) {
  const { user, isLoading } = useSession();
  // Never pair a prior shopper's or garment's submission with the new selection.
  return (
    <SessionTryOnModal
      key={JSON.stringify([user?.id, props.productId, props.variantId, props.imageId])}
      {...props}
      userId={user?.id}
      sessionLoading={isLoading}
    />
  );
}

function SessionTryOnModal({
  isOpen,
  onClose,
  productId,
  productName,
  variantId,
  imageId,
  imageUrl,
  userId,
  sessionLoading,
}: TryOnModalProps & { userId?: number; sessionLoading: boolean }) {
  const pathname = usePathname();
  const [phase, setPhase] = useState<Phase>("form");
  const [file, setFile] = useState<File | null>(null);
  const fileSelection = useRef(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [resultUrl, setResultUrl] = useState<string | null>(null);
  const [consentKey, setConsentKey] = useState<string | null>(null);
  const [task, setTask] = useState<VtonTask | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [quota, setQuota] = useState<VtonQuota | null>(null);
  const [quotaError, setQuotaError] = useState(false);
  const quotaRequest = useRef(0);
  const idempotencyKey = useRef<string | null>(null);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancelled = useRef(false);
  // Bumped whenever polling is stopped or restarted so an in-flight request of an older loop cannot reschedule.
  const pollGeneration = useRef(0);
  const [history, setHistory] = useState<{ task: VtonTask; url: string; blob: Blob }[]>([]);

  const clearPhoto = useCallback(() => {
    // Invalidate any pending decode as well as the visible selection.
    fileSelection.current += 1;
    setFile(null);
    setPreviewUrl(null);
    setConsentKey(null);
    idempotencyKey.current = null;
    setError(null);
  }, []);

  const stopPolling = useCallback(() => {
    pollGeneration.current += 1;
    if (pollTimer.current) clearTimeout(pollTimer.current);
    pollTimer.current = null;
  }, []);

  const loadQuota = useCallback(async () => {
    const request = ++quotaRequest.current;
    setQuotaError(false);
    try {
      const next = await apiGet<VtonQuota>("/vton/quota");
      if (cancelled.current || request !== quotaRequest.current) return;
      if (!next.processor || !next.processor_key) throw new Error("Missing photo processor");
      setConsentKey(key => key === next.processor_key ? key : null);
      setQuota(next);
    } catch {
      if (cancelled.current || request !== quotaRequest.current) return;
      setQuota(null);
      setConsentKey(null);
      setQuotaError(true);
    }
  }, []);

  useEffect(() => {
    cancelled.current = false;
    return () => {
      cancelled.current = true;
      stopPolling();
    };
  }, [stopPolling]);

  useEffect(() => {
    if (isOpen && userId) void loadQuota();
  }, [isOpen, userId, loadQuota]);

  // Discover a job from another visit only on the form. A known active job
  // is always resumed by ID, even if it finished while the dialog was closed.
  useEffect(() => {
    if (!isOpen || !userId || phase !== "form") return;
    let active = true;
    const urls: string[] = [];
    const loadHistory = async () => {
      const page = await apiGet<VtonTaskPage>("/vton/tasks?limit=20");
      if (!active) return;
      const items = Array.isArray(page?.items) ? page.items : [];
      const running = items.find(t => t.product_id === productId && !isVtonTerminal(t.status));
      if (running) {
        clearPhoto();
        setTask(running);
        setPhase("working");
        return;
      }
      const done = items
        .filter((t) => t.product_id === productId && t.status === "succeeded" && t.has_result)
        .slice(0, 6);
      const loaded = await Promise.all(
        done.map(async (t) => {
          try {
            const blob = await apiGetBlob(`/vton/tasks/${t.id}/result`);
            if (!active) return null;
            const url = URL.createObjectURL(blob);
            urls.push(url);
            return { task: t, blob, url };
          } catch {
            return null;
          }
        }),
      );
      if (active) setHistory(loaded.filter(x => x !== null));
    };
    void loadHistory().catch(() => { /* History is optional. */ });
    return () => {
      active = false;
      urls.forEach(url => URL.revokeObjectURL(url));
      setHistory([]);
    };
  }, [isOpen, userId, productId, phase, clearPhoto]);

  // Object URLs hold the (private) photo in memory: always revoke them.
  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  useEffect(() => {
    return () => {
      if (resultUrl) URL.revokeObjectURL(resultUrl);
    };
  }, [resultUrl]);

  const finish = useCallback(async (finished: VtonTask, generation: number) => {
    setTask(finished);
    if (finished.status === "failed") {
      setError(vtonErrorMessage(finished.error_code));
      setPhase("failed");
      void loadQuota();
      return;
    }
    try {
      const blob = await apiGetBlob(`/vton/tasks/${finished.id}/result`);
      if (cancelled.current || generation !== pollGeneration.current) return;
      setResultUrl(URL.createObjectURL(blob));
      setPhase("done");
    } catch (err) {
      if (cancelled.current || generation !== pollGeneration.current) return;
      setError(vtonErrorMessage(err));
      setPhase("failed");
    }
    void loadQuota();
  }, [loadQuota]);

  const taskId = phase === "working" ? task?.id : undefined;
  const finishedTask = taskId && task && isVtonTerminal(task.status) ? task : null;
  useEffect(() => {
    if (!isOpen || !taskId || !userId) return;
    const generation = ++pollGeneration.current;
    if (finishedTask) {
      void finish(finishedTask, generation);
      return stopPolling;
    }
    const startedAt = Date.now();
    let networkErrors = 0;
    const poll = async () => {
      if (generation !== pollGeneration.current) return;
      try {
        const current = await apiGet<VtonTask>(`/vton/tasks/${taskId}`);
        if (generation !== pollGeneration.current) return;
        networkErrors = 0;
        setTask(current);
        if (isVtonTerminal(current.status)) return;
      } catch (err) {
        if (generation !== pollGeneration.current) return;
        if (!isTransientVtonError(err) || ++networkErrors > VTON_POLL_MAX_NETWORK_ERRORS) {
          setError(vtonErrorMessage(err));
          setPhase("failed");
          return;
        }
      }
      if (Date.now() - startedAt > VTON_POLL_TIMEOUT_MS) {
        setError(vtonErrorMessage("engine_timeout"));
        setPhase("failed");
        return;
      }
      pollTimer.current = setTimeout(poll, VTON_POLL_INTERVAL_MS);
    };
    pollTimer.current = setTimeout(poll, VTON_POLL_INTERVAL_MS);
    return stopPolling;
  }, [isOpen, userId, taskId, finishedTask, finish, stopPolling]);

  const dialogRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  // Dialog a11y: Escape closes, Tab stays inside, focus returns to the opener.
  useEffect(() => {
    if (!isOpen) return;
    const opener = document.activeElement as HTMLElement | null;
    const focusables = () =>
      Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );
    focusables()[0]?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onCloseRef.current();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusables();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      opener?.focus?.();
    };
  }, [isOpen]);

  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!isOpen || phase !== "working") return;
    const started = Date.now();
    setElapsed(0);
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [isOpen, phase]);

  const onPickFile = async (picked: File | null) => {
    clearPhoto();
    const selection = fileSelection.current;
    if (picked && picked.size > VTON_MAX_PHOTO_BYTES) {
      setError(vtonErrorMessage("image_too_large"));
      return;
    }
    if (picked && typeof createImageBitmap === "function") {
      try {
        const bitmap = await createImageBitmap(picked);
        const { width, height } = bitmap;
        bitmap.close?.();
        if (selection !== fileSelection.current || cancelled.current) return;
        if (Math.min(width, height) < 256) {
          setError(`This photo is too small (${width}×${height}). Use one at least 256 px on each side.`);
          return;
        }
        if (width > height) {
          setError(vtonErrorMessage("person_image_not_portrait"));
          return;
        }
      } catch {
        if (selection !== fileSelection.current || cancelled.current) return;
        setError("This file cannot be read as an image. Try a different photo.");
        return;
      }
    }
    setFile(picked);
  };

  const consent = Boolean(consentKey && quota?.processor_key === consentKey);
  const submit = async () => {
    if (!file || !consent || !consentKey || !quota || quota.remaining <= 0) return;
    setError(null);
    setPhase("working");
    const form = new FormData();
    form.append("person_image", file);
    form.append("product_id", String(productId));
    if (variantId) form.append("variant_id", String(variantId));
    if (imageId) form.append("image_id", imageId);
    form.append("consent", "true");
    form.append("processor_key", consentKey);
    idempotencyKey.current ??= newIdempotencyKey();
    try {
      const created = await apiUpload<VtonTask>("/vton/tasks", form, {
        "Idempotency-Key": idempotencyKey.current,
      });
      if (!cancelled.current) setTask(created);
    } catch (err) {
      if (cancelled.current) return;
      setError(vtonErrorMessage(err));
      setConsentKey(null);
      void loadQuota();
      setPhase("form");
      // A lost response may have already used a quota slot. Reuse that
      // request key until the shopper changes the photo or starts over.
      if (!isTransientVtonError(err)) idempotencyKey.current = null;
    }
  };

  const reset = () => {
    stopPolling();
    setPhase("form");
    setError(null);
    setTask(null);
    setConsentKey(null);
    setResultUrl(null);
    idempotencyKey.current = null;
  };

  const eraseData = async () => {
    if (!task) return;
    try {
      await apiDelete(`/vton/tasks/${task.id}`);
      if (cancelled.current) return;
      toast.success("Your photo has been deleted.");
      clearPhoto();
      reset();
    } catch (err) {
      if (!cancelled.current) toast.error(vtonErrorMessage(err));
    }
  };

  const close = () => {
    stopPolling();
    onClose();
  };

  if (!isOpen) return null;

  const outOfQuota = quota !== null && quota.remaining <= 0;
  // Recovered and historical tasks do not include their original gallery ID.
  const selectedLook = phase === "form" || file ? imageUrl : undefined;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Virtual try-on"
      ref={dialogRef}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm"
    >
      <div className="relative max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-3xl bg-white p-6 shadow-2xl sm:p-8">
        <button
          type="button"
          onClick={close}
          aria-label="Close"
          className="absolute right-4 top-4 rounded-full p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
        >
          <X className="h-5 w-5" />
        </button>

        <div className="mb-5 flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-sky-600" />
          <h2 className="text-lg font-extrabold text-slate-900">Virtual try-on</h2>
        </div>
        <div className="mb-4 flex items-center gap-3">
          {selectedLook && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={selectedLook} alt="Photo you are trying on" className="h-16 w-12 rounded-lg border border-slate-200 object-cover" />
          )}
          <p className="text-sm text-slate-600">
            {productName}
            {selectedLook && <span className="block text-xs text-slate-400">Trying on the photo you selected</span>}
          </p>
        </div>

        {sessionLoading && !userId ? (
          <p role="status">Loading account…</p>
        ) : !userId ? (
          <div className="rounded-2xl bg-slate-50 p-6 text-center">
            <p className="mb-4 text-sm text-slate-700">Sign in to use virtual try-on.</p>
            <Link
              href={`/login?next=${encodeURIComponent(pathname)}`}
              className="inline-block rounded-xl bg-sky-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-sky-700"
            >
              Sign in
            </Link>
          </div>
        ) : phase === "form" ? (
          <div className="space-y-5">
            <div className="grid gap-5 sm:grid-cols-2">
              <label
                htmlFor="vton-photo"
                className="flex aspect-[3/4] cursor-pointer flex-col items-center justify-center gap-2 overflow-hidden rounded-2xl border-2 border-dashed border-slate-300 bg-slate-50 text-center text-sm text-slate-500 hover:border-sky-400 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring"
              >
                {previewUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={previewUrl} alt="Your photo" className="h-full w-full object-contain" />
                ) : (
                  <>
                    <Upload className="h-6 w-6" />
                    <span className="px-4">Choose your photo (PNG, JPEG or WebP, up to 5MB)</span>
                  </>
                )}
                <input
                  id="vton-photo"
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="sr-only"
                  onChange={(e) => onPickFile(e.target.files?.[0] ?? null)}
                />
              </label>
              <ul className="space-y-2 text-xs text-slate-600">
                <li>• Portrait photo showing your upper body (full body for pants and skirts).</li>
                <li>• Stand straight, plain background, good lighting, nothing blocking your body.</li>
                <li>• Fitted or simple clothing gives more natural results.</li>
                <li>• Only upload photos of yourself.</li>
                {quota && (
                  <li className="pt-2 font-semibold text-slate-800">
                    {quota.remaining} of {quota.limit} try-ons left today.
                  </li>
                )}
              </ul>
            </div>

            {quota ? (
              <label className="flex items-start gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  disabled={!file}
                  checked={consent}
                  onChange={(e) => setConsentKey(e.target.checked ? quota.processor_key : null)}
                  className="mt-0.5"
                />
                <span>
                  I agree that TrueLook may send my photo to FASHN at {quota.processor}
                  {quota.processor.endsWith(".hf.space") && " (hosted by Hugging Face)"} to generate my try-on.
                  TrueLook stores my photo and result privately for {quota.retention_hours} hours.
                  Deletion requests and this retention period apply only to TrueLook’s copies.
                </span>
              </label>
            ) : quotaError ? (
              <p role="alert" className="text-xs text-rose-700">
                Unable to verify where your photo will be processed.{" "}
                <button type="button" className="underline" onClick={loadQuota}>Retry</button>
              </p>
            ) : <p className="text-xs text-slate-500">Checking the photo processor…</p>}

            {error && <p role="alert" className="text-sm font-medium text-rose-600">{error}</p>}
            <p className="text-xs text-slate-500">
              Real AI try-on can take several minutes. You can close this window and come back; your result will be waiting here.
            </p>

            {history.length > 0 && (
              <div>
                <p className="mb-2 text-xs font-semibold text-slate-800">
                  Your recent try-ons (kept {quota?.retention_hours ?? 24} hours)
                </p>
                <ul className="flex gap-3 overflow-x-auto pb-1">
                  {history.map(({ task: past, url, blob }) => (
                    <li key={past.id} className="shrink-0">
                      <button
                        type="button"
                        onClick={() => {
                          clearPhoto();
                          setResultUrl(URL.createObjectURL(blob));
                          setTask(past);
                          setPhase("done");
                        }}
                        aria-label={`View try-on from ${new Date(past.finished_at ?? past.created_at).toLocaleString()}`}
                        className="block overflow-hidden rounded-xl border border-slate-200 hover:border-sky-400"
                      >
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={url} alt="Previous try-on" className="h-28 w-20 object-cover" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <button
              type="button"
              onClick={submit}
              disabled={!file || !consent || outOfQuota}
              className="w-full rounded-2xl bg-gradient-to-r from-sky-500 to-cyan-600 py-3 text-sm font-bold text-white disabled:cursor-not-allowed disabled:opacity-40"
            >
              {outOfQuota ? "No try-ons left today" : "Try it on"}
            </button>
          </div>
        ) : phase === "working" ? (
          <div className="flex flex-col items-center gap-3 py-12 text-center" role="status">
            <Loader2 className="h-8 w-8 animate-spin text-sky-600" />
            <p className="text-sm font-semibold text-slate-800">
              {task?.status === "processing" ? "Creating your try-on…" : "Waiting in queue…"}
            </p>
            <p className="text-xs tabular-nums text-slate-500">
              Elapsed {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}
            </p>
            {task?.status !== "processing" && elapsed >= 60 && (
              <p className="max-w-sm text-xs font-medium text-amber-700">
                Try-ons are created one at a time, so there may be others ahead of you. If yours does not start,
                the service may be temporarily unavailable; it will start by itself once the service is back.
              </p>
            )}
            <p className="text-xs text-slate-500">
              This can take several minutes. You can close this window and reopen Virtual try-on later; your result will be waiting.
            </p>
          </div>
        ) : phase === "done" ? (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              {previewUrl && (
                <figure>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={previewUrl} alt="Original photo" className="aspect-[3/4] w-full rounded-2xl bg-slate-50 object-contain" />
                  <figcaption className="mt-1 text-center text-xs text-slate-500">Original</figcaption>
                </figure>
              )}
              {resultUrl && (
                <figure>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={resultUrl} alt="Try-on result" className="aspect-[3/4] w-full rounded-2xl bg-slate-50 object-contain" />
                  <figcaption className="mt-1 text-center text-xs text-slate-500">Result</figcaption>
                </figure>
              )}
            </div>
            <p className="flex items-center gap-1.5 text-xs text-slate-500">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              Results are for reference only; fit and colour may differ from the real garment.
            </p>
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                onClick={reset}
                className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
              >
                Try another photo
              </button>
              <button
                type="button"
                onClick={eraseData}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Trash2 className="h-4 w-4" /> Delete my photo
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-4 py-6 text-center">
            <AlertTriangle className="mx-auto h-8 w-8 text-rose-500" />
            <p role="alert" className="text-sm font-medium text-slate-800">{error}</p>
            <button
              type="button"
              onClick={reset}
              className="rounded-xl bg-sky-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-sky-700"
            >
              Try again
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
