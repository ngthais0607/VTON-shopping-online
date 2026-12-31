"use client";
import { useEffect, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { useRouter, usePathname, useSelectedLayoutSegment } from 'next/navigation';
import { Toaster } from 'sonner';
import { Sidebar } from '@/components/sidebar';
import { SkipLink, SkipTarget } from '@/components/skip-link';
import { useSession } from '@/hooks/use-session';
import { ApiError, silentRefresh } from '@/lib/api';
import { getAccessToken, getSessionNotice, landingPath, subscribeSession } from '@/lib/session';
export function LayoutClientWrapper({ children }: { children: React.ReactNode }) {
  const notice = useSyncExternalStore(subscribeSession, getSessionNotice, () => null);
  const pathname = usePathname();
  const [restored, setRestored] = useState<{ pathname: string; error: Error | null } | null>(null);
  // A server that is busy or away has not said who this is, so the next page asks again.
  const sessionReady = !!restored && (!restored.error || restored.pathname === pathname);
  useEffect(() => {
    if (sessionReady) return;
    let mounted = true;
    const settle = (error: Error | null) => { if (mounted) setRestored({ pathname, error }); };
    Promise.resolve(getAccessToken() ?? silentRefresh()).then(() => settle(null), settle);
    return () => { mounted = false; };
  }, [sessionReady, pathname]);
  // The only Toaster of the app. It comes before the pages so that it is listening when they raise their first notice,
  // and sits below the fixed header of the shop (106 px, 64 px on a phone) so that the bag and account buttons stay free.
  return <><Toaster position="top-right" offset={{ top: 116 }} mobileOffset={{ top: 76 }} richColors closeButton />{notice && <p role="alert" className="p-4 bg-amber-50">{notice}</p>}<GuardedLayout sessionReady={sessionReady} restoreError={sessionReady ? restored.error : null}>{children}</GuardedLayout></>;
}
function GuardedLayout({ children, sessionReady, restoreError }: { children: React.ReactNode; sessionReady: boolean; restoreError: Error | null }) {
  const router = useRouter();
  const pathname = usePathname();
  const {user, isLoading, error: accountError} = useSession();
  const error = accountError ?? (user ? null : restoreError);
  const signIn = `/login?next=${encodeURIComponent(pathname)}`;
  const isAuth = pathname === '/login' || pathname === '/register';
  const customerPage = pathname === '/store/checkout' || pathname === '/store/account' || pathname.startsWith('/store/orders');
  // Next's own name for the 404 page. It is built once, for no address, so the address alone cannot tell.
  const notFound = useSelectedLayoutSegment() === '_not-found';
  const isPublic = notFound || pathname === '/' || isAuth || (pathname.startsWith('/store') && !customerPage);
  const adminPage = !isPublic && !customerPage;
  useEffect(() => {
    if (!sessionReady || isLoading) return;
    if (!user && !isPublic && (!error || (error instanceof ApiError && error.status === 401))) {
      router.replace(signIn);
    } else if (user && adminPage && user.role !== 'admin') router.replace('/store');
    else if (user && isAuth) router.replace(landingPath(user.role, new URLSearchParams(window.location.search).get('next')));
  }, [user, isLoading, error, isPublic, adminPage, isAuth, signIn, router, sessionReady]);
  if (!isPublic && error && !(error instanceof ApiError && error.status === 401)) {
    return <div role="alert" className="flex flex-wrap items-center gap-x-6 p-8"><p>{error.message}</p><button onClick={() => window.location.reload()} className="min-h-11 underline underline-offset-4">Retry</button>{!user && <Link href={signIn} className="inline-flex min-h-11 items-center underline underline-offset-4">Sign in</Link>}</div>;
  }
  if (!isPublic && (!sessionReady || isLoading || !user || (adminPage && user.role !== 'admin'))) return <div className="p-8">Verifying access...</div>;
  if (adminPage) return <div className="admin-workspace flex min-h-screen flex-col lg:flex-row"><SkipLink /><Sidebar/><div className="min-w-0 flex-1"><SkipTarget />{children}</div></div>;
  return <div className="w-full min-h-screen bg-background">{children}</div>;
}
