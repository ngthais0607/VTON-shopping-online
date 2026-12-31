import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import OrdersPage from '../app/orders/page';
import { ExportCSVButton } from '../app/orders/components/export-csv-button';
import type { Order } from '../lib/types';

const { state } = vi.hoisted(() => ({ state: { orders: [] as unknown[] } }));
vi.mock('@/hooks/use-orders', () => ({
  useOrders: () => ({ orders: state.orders, total: state.orders.length, error: null, isLoading: false, mutate: vi.fn() }),
}));
vi.mock('@/components/header', () => ({ Header: () => null }));
vi.mock('@/lib/api', () => ({ apiPut: vi.fn(), apiPost: vi.fn(), apiGet: vi.fn() }));

const order: Order = {
  id: 41,
  user_id: 7,
  product_name: 'Áo sơ mi',
  quantity: 1,
  unit_price: 250000,
  total: 250000,
  total_amount: 250000,
  currency: 'VND',
  status: 'confirmed',
  payment_method: 'cod',
  payment_status: 'pending',
  customer_name: 'Nguyễn An',
  customer_phone: '0901234567',
  shipping_address: '12 Lý Thường Kiệt, Hà Nội',
  notes: 'Gọi trước khi giao',
  expires_at: null,
  paid_at: null,
  created_at: '2026-12-22T03:00:00Z',
};

describe('order details', () => {
  function openDetails(patch: Partial<Order> = {}) {
    state.orders = [{ ...order, ...patch }];
    render(<OrdersPage />);
    fireEvent.click(screen.getByRole('button', { name: 'View' }));
    return within(screen.getByRole('region', { name: 'Deliver to' }));
  }

  it('shows who to deliver to, where, and what the customer asked for', () => {
    const delivery = openDetails();
    expect(delivery.getByText('Nguyễn An')).toBeInTheDocument();
    expect(delivery.getByText('0901234567')).toBeInTheDocument();
    expect(delivery.getByText('12 Lý Thường Kiệt, Hà Nội')).toBeInTheDocument();
    expect(delivery.getByText('Gọi trước khi giao')).toBeInTheDocument();
  });

  it('leaves the note out when there is none', () => {
    expect(openDetails({ notes: null }).queryByText(/note/i)).not.toBeInTheDocument();
  });
});

describe('order export', () => {
  let file: Blob;
  beforeEach(() => {
    URL.createObjectURL = vi.fn((blob: Blob) => { file = blob; return 'blob:orders'; }) as typeof URL.createObjectURL;
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });
  afterEach(() => vi.restoreAllMocks());

  async function exported(patch: Partial<Order> = {}) {
    render(<ExportCSVButton orders={[{ ...order, ...patch }]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Export current page' }));
    const bytes = await new Promise<ArrayBuffer>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.readAsArrayBuffer(file);
    });
    return new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes);
  }

  it('lists the delivery details after the existing columns', async () => {
    const [header, row] = (await exported()).split('\n');
    expect(header.endsWith('Created At,Recipient,Phone,Shipping Address,Notes')).toBe(true);
    // Spaces keep a spreadsheet from reading the phone as a number and dropping its first 0.
    expect(row.endsWith('"Nguyễn An","0901 234 567","12 Lý Thường Kiệt, Hà Nội","Gọi trước khi giao"')).toBe(true);
  });

  it('starts with a byte order mark, which Excel needs to read Vietnamese', async () => {
    expect((await exported()).charCodeAt(0)).toBe(0xfeff);
  });

  it.each(['=1+1', '+1', '-1', '@SUM(A1)', '\t=1+1', '\n=1+1'])('does not let the customer text %j run as a formula', async (text) => {
    expect(await exported({ notes: text })).toContain(`,"'${text}"`);
  });

  it('keeps quotes and an empty note inside their cells', async () => {
    expect(await exported({ customer_name: 'An "Bi" Trần', notes: null })).toMatch(/"An ""Bi"" Trần",.*,""$/);
  });
});
