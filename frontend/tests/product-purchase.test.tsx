import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ProductDetailPage from '../app/store/products/[slug]/page';
import { StoreLayoutClient } from '../app/store/store-layout-client';
import { LayoutClientWrapper } from '../components/layout-client-wrapper';

const { get, post, push } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), push: vi.fn() }));
vi.mock('next/navigation', () => ({
  usePathname: () => '/store/products/ao-thun',
  useSelectedLayoutSegment: () => null,
  useParams: () => ({ slug: 'ao-thun' }),
  useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }),
}));
vi.mock('@/lib/api', () => ({
  apiGet: get, apiPost: post, logoutSession: vi.fn(),
  silentRefresh: () => Promise.reject(new Error('signed out')), ApiError: class extends Error {},
}));

const variant = {
  id: 201, product_id: 101, sku: 'AT-M', size: 'M', color_name: 'Trắng', color_hex: '#FFFFFF', price: 350000,
  stock_quantity: 5, reserved_quantity: 0, sold_quantity: 0, available_stock: 5, is_active: true,
};
const product = {
  id: 101, name: 'Áo thun', slug: 'ao-thun', price: 350000, currency: 'VND', is_active: true, stock_quantity: 5, reserved_quantity: 0,
  sold_quantity: 0, description: '', images: [], category: null, created_at: null, updated_at: null, variants: [variant],
};

/** The product page inside the real layouts, so the bag and the notices are the ones a shopper gets. */
function open() {
  render(
    <SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}>
      <LayoutClientWrapper><StoreLayoutClient><ProductDetailPage /></StoreLayoutClient></LayoutClientWrapper>
    </SWRConfig>,
  );
  return screen.findByRole('heading', { name: 'Áo thun' });
}

beforeEach(() => {
  localStorage.clear();
  post.mockReset();
  push.mockReset();
  get.mockReset();
  get.mockImplementation(async (url: string) => {
    if (url === '/products/by-slug/ao-thun') return product;
    if (url.includes('/variants/lookup')) return [{ ...variant, product_name: product.name, product_slug: product.slug, currency: 'VND', image_url: null }];
    if (url.endsWith('/reviews')) return { items: [], total: 0, average_rating: null, total_reviews: 0, reviews: [] };
    if (url.startsWith('/vton/')) return { eligible: false };
    return { items: [], total: 0, limit: 5, offset: 0 };
  });
});

it('names the browser tab after the product', async () => {
  document.title = 'TrueLook | Premium E-Commerce'; // what the route starts with
  await open();
  expect(document.title).toBe('Áo thun | TrueLook');
});

describe('buying from the product page', () => {
  it('goes straight to checkout on "Buy now", without opening the bag', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: /buy now/i }));
    expect(push).toHaveBeenCalledWith('/store/checkout');
    await waitFor(() => expect(JSON.parse(localStorage.getItem('truelook_cart_v2')!)).toMatchObject([{ variantId: 201, quantity: 1 }]));
    expect(screen.queryByRole('dialog', { name: 'Your bag' })).not.toBeInTheDocument();
  });

  it('opens the bag on "Add to bag"', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: /add to bag/i }));
    const bag = await screen.findByRole('dialog', { name: 'Your bag' });
    expect(within(bag).getByText('Áo thun')).toBeInTheDocument();
  });
});

describe('notices', () => {
  it('tells a shopper why the review was refused', async () => {
    post.mockRejectedValue(new Error('Only verified purchasers can review this product'));
    await open();
    fireEvent.click(screen.getByRole('button', { name: /^reviews/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Submit review' }));
    expect(await screen.findByText('Only verified purchasers can review this product')).toBeInTheDocument();
  });

  it('says on the form who can post a review', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: /^reviews/i }));
    expect(screen.getByText(/only customers who have bought this product/i)).toBeInTheDocument();
  });

  it('shows a notice raised while the page is still loading', async () => {
    localStorage.setItem('fastapi_store_cart', '[]');
    await open();
    expect(await screen.findByText(/your saved cart has been refreshed/i)).toBeInTheDocument();
  });

  it('stay below the header, off the account and bag buttons', async () => {
    localStorage.setItem('fastapi_store_cart', '[]');
    await open();
    const notices = (await screen.findByText(/your saved cart has been refreshed/i)).closest<HTMLElement>('[data-sonner-toaster]')!;
    // The header is fixed: 106 px high on a wide screen, 64 px on a phone.
    expect(parseInt(notices.style.getPropertyValue('--offset-top'))).toBeGreaterThan(106);
    expect(parseInt(notices.style.getPropertyValue('--mobile-offset-top'))).toBeGreaterThan(64);
  });
});
