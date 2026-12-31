import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SWRConfig } from 'swr';
import CustomerOrdersPage from '../app/store/orders/page';
import { clearAccessToken, setAccessToken } from '../lib/session';

const { post, get } = vi.hoisted(() => ({ post: vi.fn(), get: vi.fn() }));
vi.mock('@/lib/api', () => ({ apiGet: get, apiPost: post, ApiError: class extends Error {} }));
vi.mock('next/navigation', () => {
  const router = { push: vi.fn() };
  return { useRouter: () => router };
});
vi.mock('../app/store/context/CartContext', () => ({ useCart: () => ({ totalCount: 0 }) }));
vi.mock('../app/store/components/Footer', () => ({ Footer: () => null }));

const order = { id: 41, public_code: 'demo-cod', status: 'confirmed', payment_method: 'cod', total: 250000, currency: 'VND', product_name: 'Demo shirt', quantity: 1 };
beforeEach(() => {
  vi.clearAllMocks();
  post.mockReset().mockResolvedValue({});
  act(() => setAccessToken('buyer'));
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 } : { items: [order], total: 1 });
});
afterEach(() => {
  act(() => clearAccessToken());
  vi.restoreAllMocks();
});
function orders() {
  return render(<SWRConfig value={{ provider: () => new Map() }}><CustomerOrdersPage /></SWRConfig>);
}

it('lets the customer reach and track older orders beyond the first 20', async () => {
  const older = { ...order, id: 1, public_code: 'oldest-code', product_name: 'Earlier purchase' };
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 }
    : { items: url.endsWith('offset=20') ? [older] : [order], total: 21 });
  orders();
  await screen.findByText('Demo shirt');
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(await screen.findByText('Earlier purchase')).toBeVisible();
  expect(get).toHaveBeenCalledWith('/orders/user/1?limit=20&offset=20');
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Previous' }));
  expect(await screen.findByText('Demo shirt')).toBeVisible();
});

it('does not label the first line price as the unit price of a mixed order', async () => {
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 } : {
    items: [{ ...order, unit_price: 100000, quantity: 2, items: [
      { product_name: 'Shirt', quantity: 1, unit_price: 100000 },
      { product_name: 'Trousers', quantity: 1, unit_price: 150000 },
    ] }], total: 1,
  });
  orders();
  await screen.findByText('Demo shirt');
  expect(screen.queryByText(/Unit price/i)).toBeNull();
  expect(screen.getByText('2 items')).toBeVisible();
});

it('lets a customer cancel a confirmed COD order before shipment', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true);
  orders();
  await screen.findByText('Demo shirt');
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 } : [{ ...order, status: 'cancelled' }]);
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel Order' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/orders/41/cancel', {}));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Cancel Order' })).toBeNull());
  expect(screen.getByText('Demo shirt')).toBeVisible();
  expect(get.mock.calls.filter(([url]) => url === '/users/me')).toHaveLength(1);
});

it('shows the payment that Stripe took just before the customer cancelled', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true);
  const alert = vi.spyOn(window, 'alert').mockImplementation(() => {});
  let card = { ...order, status: 'pending', payment_method: 'stripe' };
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 } : { items: [card], total: 1 });
  post.mockImplementation(async (url: string) => {
    if (url === '/orders/41/cancel') throw Object.assign(new Error('This order has just been paid.'), { status: 409, code: 'order_already_paid' });
    card = { ...card, status: 'paid' };
  });
  orders();
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel Order' }));
  expect(await screen.findByText('Paid')).toBeVisible();
  expect(post).toHaveBeenLastCalledWith('/orders/track/demo-cod/payment', {});
  expect(alert).toHaveBeenCalledWith('This order has just been paid.');
  expect(screen.queryByRole('button', { name: 'Cancel Order' })).toBeNull();
});

it.each([
  ['stripe', 'Card'], ['cod', 'Cash on delivery'], ['vietqr', 'VietQR transfer'],
])('names the payment method of a %s order', async (payment_method, label) => {
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 } : { items: [{ ...order, payment_method }], total: 1 });
  orders();
  expect(await screen.findByText(label)).toBeVisible();
});

it('refreshes orders without refetching the customer from the API', async () => {
  orders();
  await screen.findByText('Demo shirt');
  expect(get.mock.calls.filter(([url]) => url === '/users/me')).toHaveLength(1);
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 } : { items: [], total: 0 });
  fireEvent.click(screen.getByRole('button', { name: 'Refresh order history' }));
  expect(await screen.findByText('No orders yet.')).toBeVisible();
  expect(get.mock.calls.filter(([url]) => url === '/users/me')).toHaveLength(1);
});

it('drops a late order response when the signed-in customer changes', async () => {
  let finish!: (items: unknown[]) => void;
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 1 }
    : new Promise(resolve => { finish = resolve; }));
  orders();
  await waitFor(() => expect(get).toHaveBeenCalledWith('/orders/user/1?limit=20&offset=0'));
  get.mockImplementation(async (url: string) => url === '/users/me' ? { id: 2 } : [{ ...order, product_name: 'New buyer shirt' }]);
  await act(async () => setAccessToken('buyer2'));
  await act(async () => finish([order]));
  expect(screen.queryByText('Demo shirt')).toBeNull();
  expect(await screen.findByText('New buyer shirt')).toBeVisible();
  act(() => clearAccessToken());
  expect(screen.queryByText('New buyer shirt')).toBeNull();
  expect(screen.getByRole('link', { name: 'Sign in to view orders' })).toBeVisible();
});
