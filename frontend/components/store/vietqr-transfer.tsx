"use client";

import { useEffect, useState } from "react";
import Image, { getImageProps } from "next/image";
import { Check, Clock, Copy, Download } from "lucide-react";
import type { VietQRData } from "@/lib/types";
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

/** Shown while the shop waits for the money. The page around it must refresh the order by itself. */
export function AwaitingTransfer({ expiresAt }: { expiresAt?: string | null }) {
  return (
    <div className="border border-amber-200 bg-amber-50 p-4 text-amber-900">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <p className="flex items-center gap-2 text-sm font-semibold"><Clock className="h-4 w-4 shrink-0" />Waiting for your transfer</p>
        {expiresAt && <TimeLeft until={expiresAt} />}
      </div>
      {expiresAt && <p className="mt-2 text-xs leading-6">Transfer before <time dateTime={expiresAt} className="font-semibold">{vietnamTime(expiresAt)}</time> (Vietnam time). After that the order expires.</p>}
      <p className="mt-1 text-xs leading-6">This page updates by itself once the payment is confirmed.</p>
    </div>
  );
}

/** What to enter in the banking app when the code is not scanned. */
export function TransferFields({ vietqr }: { vietqr: VietQRData }) {
  const [copied, setCopied] = useState("");
  const [failed, setFailed] = useState(false);
  const copy = async (field: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(field);
      setFailed(false);
    } catch {
      setCopied("");
      setFailed(true);
    }
  };
  const fields = [
    { label: "Bank", text: vietqr.bank_name },
    { label: "Account number", text: vietqr.account_no, copy: vietqr.account_no, button: "Copy Account Number" },
    { label: "Account holder", text: vietqr.account_name },
    { label: "Amount", text: formatCurrency(vietqr.amount, "VND"), copy: String(vietqr.amount), button: "Copy Amount" },
    { label: "Payment memo", text: vietqr.memo, copy: vietqr.memo, button: "Copy Transfer Memo" },
  ];
  return (
    <div>
      <dl className="divide-y divide-border border-y border-border text-sm">
        {fields.map(field => (
          <div key={field.label} className="flex min-h-14 flex-wrap items-center justify-between gap-x-3 py-1.5">
            <dt className="text-muted-foreground">{field.label}</dt>
            <dd className="flex min-w-0 items-center gap-2 font-medium">
              <span className="break-all select-all">{field.text}</span>
              {field.copy && (
                <button type="button" aria-label={field.button} title={field.button} onClick={() => copy(field.label, field.copy)} className="flex h-11 w-11 shrink-0 items-center justify-center border border-border hover:bg-secondary">
                  {copied === field.label ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                </button>
              )}
            </dd>
          </div>
        ))}
      </dl>
      <p role="status" className="mt-2 text-xs text-muted-foreground">{copied && `Copied ${copied.toLowerCase()}.`}</p>
      {failed && <p role="alert" className="text-sm text-destructive">Unable to copy. Please select and copy the details manually.</p>}
    </div>
  );
}

async function saveCode(vietqr: VietQRData) {
  // A download link cannot save a picture from VietQR's domain, so this takes it from the shop's
  // own image route. Without the header that route answers with WebP.
  const { props } = getImageProps({ src: vietqr.qr_url, alt: "", width: 640, height: 640 });
  const response = await fetch(props.src, { headers: { Accept: "image/png" } });
  if (!response.ok) throw new Error("The payment code is unavailable");
  const file = new File([await response.blob()], `VietQR-${vietqr.memo}.png`, { type: "image/png" });

  // iPhone downloads land in Files, but banking apps look in Photos. Its share sheet saves there.
  if (/iPhone|iPad/.test(navigator.userAgent) && navigator.canShare?.({ files: [file] })) {
    await navigator.share({ files: [file] });
    return;
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = file.name;
  link.click();
}

/** The payment code. Saving it lets a customer who shops on the phone pay from the same phone. */
export function TransferCode({ vietqr }: { vietqr: VietQRData }) {
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const save = async () => {
    setSaving(true);
    setFailed(false);
    try {
      await saveCode(vietqr);
    } catch (error) {
      const closedShareSheet = error instanceof DOMException && error.name === "AbortError";
      setFailed(!closedShareSheet);
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="flex flex-col items-center justify-center border border-border bg-secondary/50 p-4 text-center">
      <div className="relative h-64 w-52 bg-white"><Image src={vietqr.qr_url} alt="VietQR Payment Code" fill sizes="208px" unoptimized className="object-contain p-2" /></div>
      <button type="button" onClick={save} disabled={saving} className="mt-4 inline-flex min-h-11 items-center gap-2 border border-border bg-background px-4 text-xs font-medium hover:bg-secondary disabled:opacity-50"><Download className="h-4 w-4" />Save QR image</button>
      <p className="mt-3 hidden max-w-xs text-xs leading-5 text-muted-foreground pointer-coarse:block">Paying on this phone? Save the code, then choose it from your photos in your banking app.</p>
      {failed && <p role="alert" className="mt-3 text-xs text-destructive">Unable to save the code. Take a screenshot of it instead.</p>}
    </div>
  );
}
