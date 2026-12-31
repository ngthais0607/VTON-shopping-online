import type { Metadata } from 'next';
import Link from 'next/link';
import { Footer } from './store/components/Footer';
import { Header } from './store/components/Header';
import { StoreLayoutClient } from './store/store-layout-client';

export const metadata: Metadata = { title: 'Page not found' };

/** Shown for every address that matches no page, outside the shop too, so it brings the shop layout along. */
export default function NotFound() {
  return (
    <StoreLayoutClient>
      <div className="flex min-h-screen flex-col">
        <Header />
        <main className="flex flex-1 flex-col items-center justify-center px-6 pb-20 pt-24 text-center lg:pt-36">
          <h1 className="text-4xl font-medium tracking-tight sm:text-5xl" style={{ fontFamily: 'var(--font-display)' }}>Page not found</h1>
          <p className="mt-4 max-w-sm text-sm leading-7 text-[#6B6761]">This address does not exist, or the page has moved.</p>
          <Link href="/store" className="mt-7 inline-flex min-h-12 items-center bg-[#1C1C1C] px-6 text-sm font-medium text-white hover:opacity-90">Back to store</Link>
        </main>
        <Footer />
      </div>
    </StoreLayoutClient>
  );
}
