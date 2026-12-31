import { fireEvent, render, screen, within } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CustomersPage from '../app/customers/page';
import { AdminProductList } from '../components/admin/product-list';
import { VariantMatrixGenerator } from '../components/admin/variant-matrix-generator';
import { TryOnModal } from '../components/store/try-on-modal';
import type { Product } from '../lib/types';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@/lib/api', () => ({ apiGet: get, apiPost: vi.fn(), apiDelete: vi.fn(), ApiError: class extends Error {} }));
vi.mock('@/components/header', () => ({ Header: () => null }));
vi.mock('@/hooks/use-session', () => ({ useSession: () => ({ user: { id: 7, username: 'an', role: 'customer' }, isLoading: false, error: null }) }));

const product = (id: number, name: string) => ({
  id, name, slug: `sp-${id}`, price: 100000, currency: 'VND', is_active: true, stock_quantity: 5, reserved_quantity: 0,
  sold_quantity: 0, description: '', images: [], category: null, created_at: null, updated_at: null, variants: [],
}) as unknown as Product;
const noop = () => {};

describe.each(['table', 'grid'] as const)('the %s of products', viewMode => {
  it('says which product a menu is for and what the number box changes', () => {
    render(<AdminProductList loading={false} viewMode={viewMode} products={[product(1, 'Áo thun'), product(2, 'Quần jean')]} totalProducts={2} currentPage={1} pageSize={10}
      onPageChange={noop} onPageSizeChange={noop} onView={noop} onEdit={noop} onAddVariants={noop} onDelete={noop} />);
    expect(screen.getByRole('button', { name: 'Actions for Áo thun' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Actions for Quần jean' })).toBeVisible();
    expect(screen.getByRole('combobox', { name: 'Products per page' })).toBeVisible();
  });
});

describe('the size and colour generator', () => {
  it('names every control and says which colours are chosen', () => {
    render(<VariantMatrixGenerator onGenerate={noop} />);
    fireEvent.click(screen.getByRole('button', { name: /Freesize/ }));
    const white = screen.getByRole('button', { name: 'White' });
    expect(white).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(white);
    expect(white).toHaveAttribute('aria-pressed', 'true');

    for (const button of screen.getAllByRole('button')) expect(button).toHaveAccessibleName();
    expect(screen.getByRole('spinbutton', { name: 'Default stock per variant' })).toHaveValue(10);
    expect(screen.getByRole('spinbutton', { name: /^Default price/ })).toBeVisible();

    fireEvent.change(screen.getByRole('textbox', { name: 'Another size' }), { target: { value: '3XL' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add size' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove size ONE_SIZE' }));
    expect(screen.queryByText('ONE_SIZE')).not.toBeInTheDocument();
    expect(screen.getByText('3XL')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Remove color White' }));
    expect(white).toHaveAttribute('aria-pressed', 'false');
  });
});

describe('the customer windows', () => {
  const named = { id: 7, username: 'an', email: 'an@example.com', first_name: 'An', last_name: 'Lê', role: 'customer', created_at: null, updated_at: null };
  const nameless = { ...named, id: 8, username: 'khach8', email: 'khach8@example.com', first_name: null, last_name: null };

  beforeEach(() => {
    get.mockReset();
    get.mockImplementation(async (url: string) => (url.startsWith('/users') ? { items: [named, nameless], total: 2, limit: 20, offset: 0 } : { items: [], total: 0, limit: 20, offset: 0 }));
  });
  function row(email: string) {
    render(<SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}><CustomersPage /></SWRConfig>);
    return screen.findByRole('row', { name: new RegExp(email) });
  }

  it.each([['an@example.com', 'An Lê'], ['khach8@example.com', 'khach8']])('the profile of %s is titled %s', async (email, title) => {
    fireEvent.click(within(await row(email)).getByRole('button', { name: 'Profile' }));
    expect(await screen.findByRole('dialog', { name: title })).toBeVisible();
  });

  it('names a customer without a first or last name by the username', async () => {
    const customer = within(await row('khach8@example.com'));
    expect(customer.getByText('khach8')).toBeVisible();
    fireEvent.click(customer.getByRole('button', { name: 'Orders' }));
    expect(await screen.findByRole('dialog', { name: /Customer Orders History/ })).toHaveAccessibleDescription('List of all orders placed by khach8');
  });
});

// The file input itself is not visible: its label has to show where the keyboard is.
it('outlines the photo box of the try-on window when a keyboard reaches it', async () => {
  get.mockResolvedValue({ items: [], total: 0, remaining: 3, limit: 5 });
  render(<SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}><TryOnModal isOpen onClose={noop} productId={1} productName="Áo thun" /></SWRConfig>);
  const label = (await screen.findByText(/Choose your photo/)).closest('label')!;
  expect(label).toContainElement(document.querySelector('input[type="file"]'));
  expect(label).toHaveClass('has-[:focus-visible]:outline-2', 'has-[:focus-visible]:outline-ring');
});
