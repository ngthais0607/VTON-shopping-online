import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Toaster } from 'sonner';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { QuickStatusModal, getNextStatuses } from '../app/orders/components/quick-status-modal';
import type { Order } from '../lib/types';

const { put } = vi.hoisted(() => ({ put: vi.fn() }));
vi.mock('@/lib/api', () => ({ apiPut: put }));
vi.mock('swr', () => ({ useSWRConfig: () => ({ mutate: vi.fn() }) }));

const order = (patch: Partial<Order>) => ({
  id: 5, user_id: 1, total: 1, total_amount: 1, currency: 'VND', status: 'confirmed',
  payment_method: 'cod', payment_status: 'unpaid', customer_name: 'A', customer_phone: '1',
  shipping_address: 'x', notes: null, expires_at: null, paid_at: null, created_at: null, ...patch,
}) as Order;

beforeEach(() => { put.mockReset(); });
afterEach(() => { vi.useRealTimers(); });

it('lists only the transitions the backend allows', () => {
  expect(getNextStatuses(order({ status: 'confirmed' }))).toEqual(['paid', 'shipped', 'cancelled']);
  expect(getNextStatuses(order({ payment_method: 'vietqr', status: 'pending' }))).toEqual(['paid', 'cancelled', 'expired']);
  expect(getNextStatuses(order({ status: 'cancelled' }))).toEqual([]);
  expect(getNextStatuses(order({ status: 'expired', payment_method: 'vietqr' }))).toEqual([]);
});

it.each([
  ['pending', ['cancelled']],
  ['paid', ['shipped', 'cancelled']],
  ['shipped', ['delivered', 'cancelled']],
  ['delivered', ['cancelled']],
] as const)('leaves payment and expiry of a %s card order to Stripe', (status, next) => {
  expect(getNextStatuses(order({ payment_method: 'stripe', status }))).toEqual(next);
});

it.each([
  ['paid', 'paid', /card payment of 470\.000\s₫ is refunded in full/i],
  ['shipped', 'paid', /card payment of 470\.000\s₫ is refunded in full/i],
  ['pending', 'pending', /if the customer has just paid, the payment is refunded/i],
] as const)('says what happens to the money before a %s card order is cancelled', (status, payment_status, text) => {
  const card = order({ payment_method: 'stripe', status, payment_status, total: 470000, total_amount: 470000 });
  render(<QuickStatusModal order={card} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }));
  expect(screen.getByText(text)).toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();
});

it.each([
  { payment_method: 'cod', status: 'paid', payment_status: 'paid' },
  { payment_method: 'vietqr', status: 'paid', payment_status: 'paid' },
  { payment_method: 'stripe', status: 'paid', payment_status: 'refunded' },
] as const)('promises no refund that the shop does not make: $payment_method $payment_status', patch => {
  render(<QuickStatusModal order={order(patch)} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }));
  expect(screen.getByText(/cannot be undone/)).toBeInTheDocument();
  expect(screen.queryByText(/refund/i)).toBeNull();
});

it('excludes manual payment once the VietQR deadline has passed', () => {
  const overdue = order({ payment_method: 'vietqr', status: 'pending', expires_at: '2021-05-01T00:00:00Z' });
  expect(getNextStatuses(overdue)).toEqual(['cancelled', 'expired']);
});

it('offers forward steps and hides invalid ones', () => {
  render(<QuickStatusModal order={order({ status: 'confirmed' })} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  expect(screen.getByRole('button', { name: /Mark as shipped/ })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Mark as delivered/ })).not.toBeInTheDocument();
});

it('keeps delivery actions but never charges an already paid COD order again', () => {
  expect(getNextStatuses(order({status:'shipped', payment_status:'paid'}))).toEqual(['delivered','cancelled']);
  expect(getNextStatuses(order({status:'delivered', paid_at:'2026-12-17T08:30:00Z'}))).toEqual(['cancelled']);
});

it('updates the status and closes', async () => {
  put.mockResolvedValue({});
  const updated = vi.fn();
  const closed = vi.fn();
  render(<QuickStatusModal order={order({ status: 'confirmed' })} isOpen onClose={closed} onStatusUpdated={updated} />);
  fireEvent.click(screen.getByRole('button', { name: /Mark as shipped/ }));
  await waitFor(() => expect(updated).toHaveBeenCalled());
  expect(put).toHaveBeenCalledWith('/orders/5/status', { status: 'shipped' });
  expect(closed).toHaveBeenCalled();
});

it('requires confirmation before cancelling', async () => {
  put.mockResolvedValue({});
  render(<QuickStatusModal order={order({ status: 'confirmed' })} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }));
  expect(put).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel order' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/orders/5/status', { status: 'cancelled' }));
});

it.each([
  { action: /Mark as paid/, confirm: 'Yes, mark as paid', status: 'paid' },
  { action: /Mark as expired/, confirm: 'Yes, mark as expired', status: 'expired' },
])('asks before marking an old transfer order as $status and shows the amount to match', async ({ action, confirm, status }) => {
  put.mockResolvedValue({});
  const pending = order({ payment_method: 'vietqr', status: 'pending', total: 1250000, total_amount: 1250000 });
  render(<QuickStatusModal order={pending} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: action }));
  expect(put).not.toHaveBeenCalled();
  expect(screen.getByText(/1\.250\.000/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: confirm }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/orders/5/status', { status }));
});

it('goes back to the list of steps without saving', () => {
  render(<QuickStatusModal order={order({ payment_method: 'vietqr', status: 'pending' })} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: /Mark as expired/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Go back' }));
  expect(screen.getByRole('button', { name: /Mark as paid/ })).toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();
});

it('shows the cash to check before marking a COD order as paid', () => {
  render(<QuickStatusModal order={order({ status: 'shipped', total: 300000, total_amount: 300000 })} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: /Mark as paid/ }));
  expect(screen.getByText(/300\.000/)).toBeInTheDocument();
});

it('withdraws the payment question when the transfer window closes meanwhile', () => {
  vi.useFakeTimers({ now: new Date('2026-12-22T03:00:00Z') });
  const pending = order({ payment_method: 'vietqr', status: 'pending', expires_at: '2026-12-22T03:00:05Z' });
  render(<QuickStatusModal order={pending} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: /Mark as paid/ }));
  expect(screen.getByRole('button', { name: 'Yes, mark as paid' })).toBeInTheDocument();
  act(() => { vi.advanceTimersByTime(5000); });
  expect(screen.queryByRole('button', { name: 'Yes, mark as paid' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Mark as expired/ })).toBeInTheDocument();
});

it('says what was saved', async () => {
  put.mockResolvedValue({});
  render(<><Toaster /><QuickStatusModal order={order({ status: 'confirmed' })} isOpen onClose={() => {}} onStatusUpdated={() => {}} /></>);
  fireEvent.click(screen.getByRole('button', { name: /Mark as shipped/ }));
  expect(await screen.findByText('Order #5 is now shipped.')).toBeInTheDocument();
});

it('shows a final state message for cancelled orders', () => {
  render(<QuickStatusModal order={order({ status: 'cancelled' })} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  expect(screen.getByText(/can no longer be changed/)).toBeInTheDocument();
});

it('shows the server error in an alert', async () => {
  put.mockRejectedValue(new Error('Not enough stock'));
  render(<QuickStatusModal order={order({ status: 'confirmed' })} isOpen onClose={() => {}} onStatusUpdated={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: /Mark as paid/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Yes, mark as paid' }));
  await waitFor(() => expect(put).toHaveBeenCalled());
  await waitFor(() => expect(screen.queryAllByRole('alert')).toHaveLength(1));
  expect(screen.getByRole('alert')).toHaveTextContent('Not enough stock');
});
