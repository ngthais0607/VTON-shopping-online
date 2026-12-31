"use client";
import { ArrowRight } from "lucide-react";
import { StoreDialog } from "@/components/store/store-dialog";
import { AwaitingTransfer, TransferCode, TransferFields } from "@/components/store/vietqr-transfer";
import type { VietQRData } from "@/lib/types";
export type { VietQRData } from "@/lib/types";
interface VietQRModalProps { vietqrData: VietQRData; expiresAt: string | null; isOpen: boolean; onClose: () => void; onContinue: () => void; }
export function VietQRModal({ vietqrData, expiresAt, isOpen, onClose, onContinue }: VietQRModalProps) {
  return <StoreDialog open={isOpen} onClose={onClose} title="VietQR payment" description="Scan the code with your banking app, or copy the details below it.">
    <div className="min-h-0 space-y-5 overflow-y-auto p-5 sm:p-6">
      <AwaitingTransfer expiresAt={expiresAt} />
      <TransferCode vietqr={vietqrData} />
      <TransferFields vietqr={vietqrData} />
      <div><button onClick={onContinue} className="flex min-h-12 w-full items-center justify-between bg-primary px-5 text-sm font-medium text-primary-foreground hover:bg-foreground">View your order <ArrowRight className="h-4 w-4" /></button>
        <p className="mt-3 text-center text-xs leading-6 text-muted-foreground">You can close this window. Your order keeps the code until the deadline.</p>
      </div>
    </div>
  </StoreDialog>;
}
