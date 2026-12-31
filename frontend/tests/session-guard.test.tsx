import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axios, { AxiosError, type AxiosResponse } from 'axios';
import { renderToString } from 'react-dom/server';
import { SWRConfig } from 'swr';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as session from '../lib/session';

// The address and usePathname() change together, as they do when the Next router commits a page change.
const { router, watch } = vi.hoisted(() => {
  const watchers = new Set<() => void>();
  const go = (method: 'pushState' | 'replaceState') => (url: string) => {
    window.history[method](null, '', url);
    watchers.forEach(notify => notify());
  };
  return {
    router: { push: go('pushState'), replace: go('replaceState'), refresh: () => {} },
    watch: (notify: () => void) => { watchers.add(notify); return () => { watchers.delete(notify); }; },
  };
});
vi.mock('next/navigation', async () => {
  const { useSyncExternalStore } = await import('react');
  const address = () => window.location.pathname;
  return {
    usePathname: () => useSyncExternalStore(watch, address, address),
    useSelectedLayoutSegment: () => address().endsWith('/nowhere') ? '_not-found' : null,
    useRouter: () => router,
  };
});
vi.mock('@/components/sidebar', () => ({ Sidebar: () => null }));

const adapter = axios.defaults.adapter;
afterEach(() => {
  cleanup();
  session.clearAccessToken();
  axios.defaults.adapter = adapter;
  vi.resetModules();
});

/**
 * Opens `address` in the real layout. The server gives `refreshes` in turn as the status of each session refresh
 * (0: no answer at all), then 401; `me` is the answer to who is signed in.
 */
async function open(address: string, refreshes: number[], me: () => unknown) {
  window.history.replaceState(null, '', address);
  axios.defaults.adapter = async config => {
    const answer = (status: number, data: unknown = {}) => {
      const response = { config, data, status, statusText: '', headers: {} } as AxiosResponse;
      if (status !== 200) throw new AxiosError('failed', undefined, config, undefined, status ? response : undefined);
      return response;
    };
    if (config.url?.endsWith('/users/refresh')) return answer(refreshes.shift() ?? 401, { access_token: 'token' });
    if (config.url === '/users/login') return answer(200, { access_token: 'token' });
    return answer(200, await me());
  };
  const { LayoutClientWrapper } = await import('../components/layout-client-wrapper');
  const { AuthContainer } = await import('../components/auth/auth-container');
  const { usePathname } = await import('next/navigation');
  const Page = () => usePathname() === '/login' ? <AuthContainer defaultTab="signin" /> : <p>The page</p>;
  render(<SWRConfig value={{ provider: () => new Map() }}><LayoutClientWrapper><Page /></LayoutClientWrapper></SWRConfig>);
}

/** Signs in on the form. The form and the layout both ask who signed in; `order` is the order of the two answers. */
async function signInFrom(address: string, role: string, order: readonly number[]) {
  const answers: (() => void)[] = [];
  await open(address, [], () => new Promise(resolve => { answers.push(() => resolve({ id: 1, username: 'someone', role })); }));
  fireEvent.change(screen.getByPlaceholderText('Email or Username'), { target: { value: 'someone' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'any password' } });
  fireEvent.submit(screen.getByPlaceholderText('Password').closest('form')!);
  await waitFor(() => expect(answers).toHaveLength(2));
  for (const index of order) await act(async () => { answers[index](); await new Promise(done => setTimeout(done)); });
  return window.location.pathname;
}

describe.each([[[0, 1]], [[1, 0]]])('signing in, answers arriving in the order %j', order => {
  it('returns a shopper to the checkout', async () => {
    expect(await signInFrom('/login?next=%2Fstore%2Fcheckout', 'customer', order)).toBe('/store/checkout');
  });

  it('returns an admin to the admin page that asked for the sign-in', async () => {
    expect(await signInFrom('/login?next=%2Forders', 'admin', order)).toBe('/orders');
  });

  it('opens the dashboard for an admin when no page asked', async () => {
    expect(await signInFrom('/login', 'admin', order)).toBe('/dashboard');
  });
});

describe('a session the server could not check', () => {
  const admin = () => ({ id: 1, username: 'someone', role: 'admin' });

  it.each([
    [429, 'Too many requests. Please wait a minute and try again.'],
    [503, 'API Error: 503'],
    [0, 'Unable to reach the server. Please try again.'],
  ])('keeps the page and says why after %i', async (status, message) => {
    await open('/orders', [status], admin);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(message);
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeVisible();
    expect(within(alert).getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login?next=%2Forders');
    expect(window.location.pathname).toBe('/orders');
  });

  it('asks again on the next page', async () => {
    await open('/store', [429, 200], admin);
    expect(await screen.findByText('The page')).toBeVisible();
    expect(screen.queryByRole('alert')).toBeNull();
    act(() => router.push('/orders'));
    expect(await screen.findByText('The page')).toBeVisible();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(window.location.pathname).toBe('/orders');
  });

  it('still asks for a sign-in once the server says the session is over', async () => {
    await open('/orders', [401], admin);
    await waitFor(() => expect(window.location.pathname + window.location.search).toBe('/login?next=%2Forders'));
  });
});

describe('an address that matches no page', () => {
  it.each(['/nowhere', '/orders/nowhere', '/store/orders/nowhere'])('shows the page for %s without asking for a sign-in', async address => {
    await open(address, [401], () => ({}));
    expect(await screen.findByText('The page')).toBeVisible();
    expect(window.location.pathname).toBe(address);
  });

  // Next renders this page once, during the build. Checking access there first left the browser with another page.
  it('starts with the page itself on the server', async () => {
    window.history.replaceState(null, '', '/nowhere');
    const { LayoutClientWrapper } = await import('../components/layout-client-wrapper');
    expect(renderToString(<LayoutClientWrapper><p>The page</p></LayoutClientWrapper>)).toContain('The page');
  });
});

describe('landingPath', () => {
  it.each([
    ['customer', '/store/orders/TL-1?from=mail', '/store/orders/TL-1?from=mail'],
    ['customer', '/orders', '/store'],
    ['customer', null, '/store'],
    ['admin', '/orders', '/orders'],
    ['admin', '/store/checkout', '/store/checkout'],
    // The account icon is the sign-in link of the shop: an admin who uses it wants the dashboard.
    ['admin', '/store/account', '/dashboard'],
    ['admin', '/login', '/dashboard'],
    ['admin', null, '/dashboard'],
  ])('takes the %s who asked for %s to %s', (role, next, path) => {
    expect(session.landingPath(role, next)).toBe(path);
  });

  // Browsers drop tabs and line breaks from an address, read "\" as "/" and resolve "..".
  it.each(['//evil.example', '/\\evil.example', '/\t/evil.example', '/\n/evil.example', '/.//evil.example', '/x/..//evil.example', 'https://evil.example', '/\t/'])(
    'never leaves the site for %j', next => {
      expect(session.landingPath('admin', next)).toBe('/dashboard');
      expect(session.landingPath('customer', next)).toBe('/store');
    });
});
