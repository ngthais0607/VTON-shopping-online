import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SWRConfig } from 'swr';
import CustomerAccountPage from '../app/store/account/page';
import { clearAccessToken, setAccessToken } from '../lib/session';
import { LayoutClientWrapper } from '../components/layout-client-wrapper';

const { get, patch, restore, replace } = vi.hoisted(() => ({
  get: vi.fn(), patch: vi.fn(), restore: vi.fn(), replace: vi.fn(),
}));
vi.mock('@/lib/api', () => ({ apiGet: get, apiPatch: patch, silentRefresh: restore, ApiError: class extends Error {} }));
vi.mock('next/navigation', () => ({ usePathname: () => '/store/account', useSelectedLayoutSegment: () => null, useRouter: () => ({ replace }) }));
vi.mock('@/components/sidebar', () => ({ Sidebar: () => null }));
vi.mock('../app/store/context/CartContext', () => ({ useCart: () => ({ totalCount: 0 }) }));
vi.mock('../app/store/components/Footer', () => ({ Footer: () => null }));

const buyer = { id: 1, username: 'buyer', first_name: 'An', email: 'an@example.com', role: 'customer' };

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation(async (url: string) => url === '/users/me'
    ? buyer
    : { items: [{ id: 41, public_code: 'public-order-code', product_name: 'Áo sơ mi', total: 250000, total_amount: 250000, currency: 'VND', quantity: 1, status: 'confirmed' }], total: 1 });
});
afterEach(() => { act(() => clearAccessToken()); });

function account() {
  return render(<SWRConfig value={{ provider: () => new Map() }}><CustomerAccountPage /></SWRConfig>);
}

it('shows VND prices and tracks the public order code from account history', async () => {
  act(() => setAccessToken('buyer'));
  account();
  fireEvent.click(await screen.findByRole('button', { name: /Order History/ }));
  expect((await screen.findByText(/250\.000/)).textContent).toContain('₫');
  expect(screen.getByRole('link', { name: /Track Order/ })).toHaveAttribute('href', '/store/orders/public-order-code');
});

it('shares the restored profile with the layout and header and updates it without a second GET', async () => {
  let finish!: () => void;
  restore.mockImplementation(() => new Promise<void>(resolve => { finish = resolve; }));
  render(<SWRConfig value={{ provider: () => new Map() }}>
    <LayoutClientWrapper><CustomerAccountPage /></LayoutClientWrapper>
  </SWRConfig>);
  expect(get).not.toHaveBeenCalled();
  expect(replace).not.toHaveBeenCalled();
  await act(async () => { setAccessToken('restored'); finish(); });
  const name = await screen.findByLabelText('First name');
  expect(name).toHaveValue('An');
  expect(get.mock.calls.filter(([url]) => url === '/users/me')).toHaveLength(1);
  patch.mockResolvedValueOnce({ ...buyer, first_name: 'Linh' });
  fireEvent.change(name, { target: { value: 'Linh' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
  await waitFor(() => expect(document.querySelector('header details')).toHaveTextContent('Linh'));
  expect(get.mock.calls.filter(([url]) => url === '/users/me')).toHaveLength(1);
});

it('does not load private data for a guest', async () => {
  account();
  expect(await screen.findByRole('link', { name: 'Sign In to Your Account' })).toBeVisible();
  expect(get).not.toHaveBeenCalled();
});

it('resets unsaved profile details and order history on account change', async () => {
  act(() => setAccessToken('buyer'));
  account();
  fireEvent.change(await screen.findByLabelText('First name'), { target: { value: 'Private draft' } });
  get.mockImplementation(async (url: string) => url === '/users/me'
    ? { ...buyer, id: 2, first_name: 'Bao', email: 'bao@example.com' }
    : []);
  await act(async () => setAccessToken('buyer2'));
  expect(screen.queryByDisplayValue('Private draft')).toBeNull();
  expect(await screen.findByLabelText('First name')).toHaveValue('Bao');
  fireEvent.click(screen.getByRole('button', { name: /Order History/ }));
  expect(await screen.findByText('You have no orders yet')).toBeVisible();
  expect(screen.queryByText('Áo sơ mi')).toBeNull();
});
