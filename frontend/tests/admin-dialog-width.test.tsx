import { fireEvent, render, screen, within } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CustomersPage from '../app/customers/page';
import ProductsPage from '../app/products/page';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@/lib/api', () => ({ apiGet: get, apiPut: vi.fn(), apiPost: vi.fn(), apiPatch: vi.fn(), apiDelete: vi.fn() }));
vi.mock('@/components/header', () => ({ Header: () => null }));

const product = {
  id: 1, name: 'Áo thun', slug: 'ao-thun', price: 100000, currency: 'VND', is_active: true, stock_quantity: 5, reserved_quantity: 0,
  sold_quantity: 0, description: '', images: [], category: null, created_at: null, updated_at: null, variants: [],
};
const user = { id: 7, username: 'an', email: 'an@example.com', first_name: 'An', last_name: 'Lê', role: 'customer', created_at: null, updated_at: null };
const page = (items: unknown[]) => ({ items, total: items.length, limit: 20, offset: 0 });

function open(view: React.ReactElement) {
  render(<SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}>{view}</SWRConfig>);
}

/** jsdom has no layout: look at the one class that decides the width on a desktop. */
async function desktopWidth() {
  return [...(await screen.findByRole('dialog')).classList].filter(name => name.startsWith('sm:max-w-'));
}

beforeEach(() => {
  get.mockReset();
  get.mockImplementation(async (url: string) => {
    if (url.startsWith('/users')) return page([user]);
    if (url === '/products/by-slug/ao-thun') return product;
    if (url.startsWith('/products')) return page([product]);
    return page([]);
  });
});

describe('the customer profile', () => {
  it('wraps a long email or username instead of pushing the button out of the dialog', async () => {
    open(<CustomersPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Profile' }));
    const dialog = within(await screen.findByRole('dialog'));
    // Again no layout in jsdom: the one class that lets a word break wherever the room ends.
    for (const text of ['an@example.com', '@an']) expect(dialog.getByText(text).closest('.\\[overflow-wrap\\:anywhere\\]')).not.toBeNull();
  });
});

describe('wide admin dialogs are not held to the default width', () => {
  it('customer order history', async () => {
    open(<CustomersPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Orders' }));
    expect(await desktopWidth()).toEqual(['sm:max-w-2xl']);
  });

  it('customer order history: the box that scrolls can be reached with the keyboard', async () => {
    open(<CustomersPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Orders' }));
    const box = await screen.findByRole('region', { name: 'Order history' });
    box.focus();
    expect(box).toHaveFocus();
    expect(within(box).getByRole('table')).toBeInTheDocument();
  });

  it('product details', async () => {
    open(<ProductsPage />);
    fireEvent.keyDown((await screen.findByRole('row', { name: /Áo thun/ })).querySelector('button')!, { key: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: 'View Details' }));
    expect(await desktopWidth()).toEqual(['sm:max-w-2xl']);
  });

  it('size and colour generator', async () => {
    open(<ProductsPage />);
    fireEvent.keyDown((await screen.findByRole('row', { name: /Áo thun/ })).querySelector('button')!, { key: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: /Create Variants/ }));
    expect(await desktopWidth()).toEqual(['sm:max-w-3xl']);
  });
});
