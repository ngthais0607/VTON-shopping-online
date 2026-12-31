import type { Metadata } from "next";
import { StoreLayoutClient } from "./store-layout-client";

export const metadata: Metadata = {
  title: { absolute: "TrueLook | Premium E-Commerce" },
  description: "Explore premium fashion and accessories at TrueLook.",
};

export default function StoreLayout({ children }: { children: React.ReactNode }) {
  return <StoreLayoutClient>{children}</StoreLayoutClient>;
}
