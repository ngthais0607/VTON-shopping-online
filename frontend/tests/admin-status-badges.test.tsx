import { fireEvent, render, screen, within } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CustomersPage from '../app/customers/page';
import Dashboard from '../app/dashboard/page';
import { RecentOrders } from '../app/dashboard/components/recent-orders';
import OrdersPage from '../app/orders/page';
import type { LowStockProductSummary, Order, OrderStatus, RecentOrderSummary } from '../lib/types';

const { get, state } = vi.hoisted(() => ({ get: vi.fn(), state: { orders: [] as unknown[] } }));
vi.mock('@/lib/api', () => ({ apiGet: get, apiPut: vi.fn(), apiPost: vi.fn(), apiDelete: vi.fn() }));
vi.mock('@/components/header', () => ({ Header: () => null }));
vi.mock('@/hooks/use-orders', () => ({
  useOrders: () => ({ orders: state.orders, total: state.orders.length, error: null, isLoading: false, mutate: vi.fn() }),
}));
vi.mock('@/hooks/use-users', () => ({
  useUsers: () => ({
    users: [{ id: 7, username: 'an', email: 'an@example.com', first_name: 'An', last_name: 'Lê', role: 'customer', created_at: null, updated_at: null }],
    total: 1, error: null, isLoading: false, mutate: vi.fn(),
  }),
}));
vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });

const names: Record<OrderStatus, string> = {
  pending: 'Pending', confirmed: 'Confirmed', paid: 'Paid', shipped: 'Shipped',
  delivered: 'Delivered', cancelled: 'Cancelled', expired: 'Expired',
};
const statuses = Object.keys(names) as OrderStatus[];
const orders = statuses.map((status, index) => ({
  id: index + 1, product_name: `Item ${index + 1}`, quantity: 1, total: 100000, total_amount: 100000, currency: 'VND', status,
  payment_method: 'cod', payment_status: 'n/a', customer_name: 'An', customer_phone: '0901234567', shipping_address: 'Hà Nội',
  notes: null, expires_at: null, paid_at: null, created_at: null, user_id: 7,
})) as Order[];

/** The colour classes of the state shown in one table row. */
function colour(status: OrderStatus) {
  const row = screen.getByText(`Item ${statuses.indexOf(status) + 1}`).closest('tr')!;
  const classes = within(row).getByText(names[status]).className.split(/\s+/);
  return classes.filter(name => /^(bg|border|text)-[a-z]+(-\d+)?$/.test(name)).sort().join(' ');
}

beforeEach(() => { get.mockReset(); state.orders = orders; });

describe('order states', () => {
  it('look the same on the order, dashboard and customer pages', async () => {
    const orderPage = render(<OrdersPage />);
    const expected = Object.fromEntries(statuses.map(status => [status, colour(status)]));
    orderPage.unmount();

    const dashboard = render(<RecentOrders orders={orders as RecentOrderSummary[]} />);
    expect(Object.fromEntries(statuses.map(status => [status, colour(status)]))).toEqual(expected);
    dashboard.unmount();

    get.mockResolvedValue(orders);
    render(<CustomersPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Orders' }));
    await screen.findByText('Item 1');
    expect(Object.fromEntries(statuses.map(status => [status, colour(status)]))).toEqual(expected);
  });

  it('never show a good order in the colour of a cancelled one', async () => {
    get.mockResolvedValue(orders);
    render(<CustomersPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Orders' }));
    await screen.findByText('Item 1');
    for (const status of ['confirmed', 'paid', 'shipped', 'delivered'] as const) expect(colour(status)).not.toBe(colour('cancelled'));
  });
});

it.each([['stripe', 'Card'], ['cod', 'COD'], ['vietqr', 'VietQR transfer']] as const)('says how a %s order is paid', (payment_method, label) => {
  state.orders = [{ ...orders[0], payment_method, payment_status: 'refunded' }];
  render(<OrdersPage />);
  expect(screen.getByText('Refunded').parentElement).toHaveTextContent(`${label} · Refunded`);
});

it('writes a payment problem as words, not as a code', () => {
  state.orders = [{ ...orders[0], payment_status: 'late_payment' }];
  render(<OrdersPage />);
  expect(screen.getByText('Late payment')).toBeInTheDocument();
});

it('separates sold-out products and drafts from products that are running low', async () => {
  const product = (patch: Partial<LowStockProductSummary>) => ({
    id: 1, name: 'x', is_active: true, stock_quantity: 0, reserved_quantity: 0, sold_quantity: 0, available_stock: 0, category: null, ...patch,
  });
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/metrics')
    ? { total_products: 3, active_products: 2, low_stock: 3, pending_orders: 0, revenue: 0 }
    : path.endsWith('/low-stock-products')
      ? [product({ id: 1, name: 'Empty shelf' }), product({ id: 2, name: 'Draft', is_active: false }), product({ id: 3, name: 'Nearly gone', available_stock: 4 })]
      : []));
  render(<SWRConfig value={{ provider: () => new Map() }}><Dashboard /></SWRConfig>);
  const label = async (name: string) => within((await screen.findByText(name)).closest('tr')!);
  expect((await label('Empty shelf')).getByText('Sold out')).toBeInTheDocument();
  expect((await label('Draft')).getByText('Inactive')).toBeInTheDocument();
  expect((await label('Nearly gone')).getByText('Low Stock')).toBeInTheDocument();
});
