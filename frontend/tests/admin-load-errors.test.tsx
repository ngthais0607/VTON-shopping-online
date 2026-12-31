import { fireEvent, render, screen, within } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CategoriesPage from '../app/categories/page';
import CustomersPage from '../app/customers/page';
import Dashboard from '../app/dashboard/page';
import OrdersPage from '../app/orders/page';
import ProductsPage from '../app/products/page';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@/lib/api', () => ({ apiGet: get, apiPut: vi.fn(), apiPost: vi.fn(), apiPatch: vi.fn(), apiDelete: vi.fn() }));
vi.mock('@/components/header', () => ({ Header: () => null }));
vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });

const offline = new Error('Unable to reach the server. Please try again.');
const user = { id: 7, username: 'an', email: 'an@example.com', first_name: 'An', last_name: 'Lê', role: 'customer', created_at: null, updated_at: null };
const emptyPage = { items: [], total: 0, limit: 10, offset: 0 };

function open(page: React.ReactElement) {
  return render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0, shouldRetryOnError: false }}>{page}</SWRConfig>);
}

beforeEach(() => { get.mockReset(); });

describe('when the server does not answer', () => {
  it.each([
    ['orders', <OrdersPage key="orders" />, 'Retry'],
    ['customers', <CustomersPage key="customers" />, 'Retry'],
    ['products', <ProductsPage key="products" />, 'Retry products'],
    ['categories', <CategoriesPage key="categories" />, 'Retry'],
  ])('the %s page shows the error, not zeros or an empty list', async (_, page, retry) => {
    get.mockRejectedValue(offline);
    open(page);
    const alert = (await screen.findAllByRole('alert')).find(box => within(box).queryByRole('button', { name: retry }))!;
    expect(within(alert).getByText(offline.message)).toBeInTheDocument(); // on its own, so "try again." never runs into "Retry"
    expect(document.body).not.toHaveTextContent(/\(0\)|\b0 (to|of|records)\b|Total Customers0|No customers yet|No orders|No products found|No clothing categories/);
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('the customer order history offers another try', async () => {
    get.mockImplementation(async (url: string) => {
      if (url.startsWith('/users')) return { ...emptyPage, items: [user], total: 1 };
      throw offline;
    });
    open(<CustomersPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Orders' }));
    const alert = await screen.findByRole('alert');
    get.mockResolvedValue([]);
    fireEvent.click(within(alert).getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('No order history found for this customer.')).toBeInTheDocument();
  });
});

describe('when there is nothing yet', () => {
  it('the orders page still says zero', async () => {
    get.mockResolvedValue(emptyPage);
    open(<OrdersPage />);
    expect(await screen.findByRole('heading', { name: 'All Orders (0)' })).toBeInTheDocument();
  });

  it('the customers page still says so', async () => {
    get.mockResolvedValue(emptyPage);
    open(<CustomersPage />);
    expect(await screen.findByText('No customers yet.')).toBeInTheDocument();
  });
});

it('keeps the rows already loaded when a refresh fails', async () => {
  get.mockResolvedValue({ ...emptyPage, items: [user], total: 1 });
  const provider = new Map();
  const config = { provider: () => provider, dedupingInterval: 0, shouldRetryOnError: false };
  const view = render(<SWRConfig value={config}><CustomersPage /></SWRConfig>);
  await screen.findByText('an@example.com');
  view.unmount();
  get.mockRejectedValue(offline);
  render(<SWRConfig value={config}><CustomersPage /></SWRConfig>);
  expect(await screen.findByRole('alert')).toHaveTextContent(offline.message);
  expect(screen.getByText('an@example.com')).toBeInTheDocument();
});

it('uses the same error box on the dashboard', async () => {
  get.mockRejectedValue(offline);
  open(<Dashboard />);
  const alert = await screen.findByRole('alert');
  expect(within(alert).getByText(offline.message)).toBeInTheDocument();
  expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument();
});
