import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { generateMetadata } from '../app/store/collection/page';
import Storefront from '../app/store/components/Storefront';
import { metadata as storeMetadata } from '../app/store/layout';
import { describeListing } from '../lib/catalog-presentation';

const state = vi.hoisted(() => ({ query: '' }));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(state.query), useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock('@/hooks/use-session', () => ({ useSession: () => ({ user: null, logout: vi.fn() }) }));
vi.mock('@/hooks/use-products', () => ({ useProducts: () => ({ products: [], total: 0, isLoading: false }) }));
vi.mock('@/hooks/use-categories', () => ({ useCategoryOptions: () => ({ categories: [{ id: 3, name: 'Áo thun' }] }) }));
vi.mock('swr', () => ({ default: () => ({ data: undefined }) }));
vi.mock('../app/store/context/CartContext', () => ({ useCart: () => ({ totalCount: 0, setIsCartOpen: vi.fn() }) }));
vi.stubGlobal('IntersectionObserver', class { observe() {} unobserve() {} disconnect() {} });

describe('the title a route starts with', () => {
  const root = join(process.cwd(), 'app/store');
  const routes = (function walk(folder: string): string[] {
    return readdirSync(folder, { withFileTypes: true }).flatMap(entry =>
      entry.isDirectory() ? walk(join(folder, entry.name)) : entry.name === 'page.tsx' ? [folder] : []);
  })(root);
  const ownTitle = (folder: string) => ['page.tsx', 'layout.tsx']
    .map(file => join(folder, file)).filter(file => existsSync(file))
    .map(file => readFileSync(file, 'utf8').match(/metadata[^\n]*=\s*\{\s*title:\s*"([^"]+)"/)?.[1])
    .find(Boolean);

  it('is different for every shop page', () => {
    const titles = routes.filter(folder => folder !== root).map(folder => [relative(root, folder).replaceAll('\\', '/'), ownTitle(folder)] as const);
    // The listing is named after its address, see below. Only the browser knows the product, so its page names the tab itself.
    expect(titles.filter(([, title]) => !title).map(([route]) => route)).toEqual(['collection', 'products/[slug]']);
    const known = titles.flatMap(([, title]) => title ?? []);
    expect(known.length).toBeGreaterThan(10);
    expect(new Set(known).size).toBe(known.length);
    expect(known.filter(title => !title.endsWith(' | TrueLook'))).toEqual([]);
  });

  it('names the shop once on the home page', () => {
    expect(storeMetadata.title).toEqual({ absolute: 'TrueLook | Premium E-Commerce' });
  });
});

describe('the name of a listing', () => {
  it.each([
    ['', undefined, 'Collection', undefined],
    ['sort=price_asc', undefined, 'Collection', undefined],
    ['sort=latest', undefined, 'New In', 'New In'],
    ['gender=female', undefined, 'Women', 'Women'],
    ['gender=male&size=M', undefined, 'Men', 'Men'],
    ['on_sale=true', undefined, 'Sale', 'Sale'],
    ['on_sale=false', undefined, 'Collection', undefined],
    ['gender=robot', undefined, 'Collection', undefined],
    ['category_id=3', 'Áo thun', 'T-shirts', undefined],
    ['gender=female&category_id=3&on_sale=true', 'Áo thun', 'Women · T-shirts · Sale', 'Women'],
    ['search=linen&sort=latest', undefined, 'Results for “linen”', undefined],
    ['search=linen&gender=male', undefined, 'Results for “linen”', 'Men'],
  ])('"%s" with category %s is %s', (query, category, name, menu) => {
    expect(describeListing(new URLSearchParams(query), category)).toEqual({ name, menu });
  });
});

describe('the title the server gives a listing', () => {
  it.each([
    [{}, 'Collection | TrueLook'],
    [{ gender: 'female', size: 'M' }, 'Women | TrueLook'],
    [{ gender: ['female', 'male'] }, 'Women | TrueLook'],
    [{ search: 'áo polo' }, 'Results for “áo polo” | TrueLook'],
  ])('for %o', async (query, title) => {
    expect(await generateMetadata({ searchParams: Promise.resolve(query) })).toEqual({ title });
  });
});

describe('an open listing', () => {
  beforeEach(() => { document.title = 'Collection | TrueLook'; });
  afterEach(() => { state.query = ''; });
  const show = (query: string) => { state.query = query; return <Storefront listing />; };
  const marked = () => within(screen.getByRole('navigation', { name: 'Main navigation' })).getAllByRole('link')
    .filter(link => link.getAttribute('aria-current') === 'page').map(link => link.textContent);

  it('says what it shows in the heading, the tab and the menu', () => {
    const page = render(show('gender=female'));
    expect(screen.getByRole('heading', { level: 1, name: 'Women' })).toBeVisible();
    expect(document.title).toBe('Women | TrueLook');
    expect(marked()).toEqual(['Women']);

    page.rerender(show('category_id=3'));
    expect(screen.getByRole('heading', { level: 1, name: 'T-shirts' })).toBeVisible();
    expect(document.title).toBe('T-shirts | TrueLook');
    expect(marked()).toEqual([]);
  });

  it('keeps its name when the router writes the title of the route again', () => {
    const page = render(show('gender=female'));
    document.title = 'Collection | TrueLook';
    page.rerender(show('gender=female&size=M'));
    expect(document.title).toBe('Women | TrueLook');
  });

  describe('when the title of the route arrives after the page', () => {
    const titles = () => [...document.head.querySelectorAll('title')].map(title => title.textContent);
    // Next takes its old <title> out with the old page and puts the new one in front, a moment after the new page.
    const removeRouteTitle = () => document.head.querySelector('title')!.remove();
    const writeRouteTitle = (text: string) => {
      const title = document.createElement('title');
      title.textContent = text;
      document.head.prepend(title);
    };

    it('still names the tab, and only once', async () => {
      removeRouteTitle();
      render(show('category_id=3'));
      expect(titles()).toEqual([]);
      writeRouteTitle('Collection | TrueLook');
      await waitFor(() => expect(titles()).toEqual(['T-shirts | TrueLook']));
    });

    it('gives that title back when the shopper leaves', async () => {
      const page = render(show('category_id=3'));
      removeRouteTitle();
      writeRouteTitle('Women | TrueLook');
      await waitFor(() => expect(titles()).toEqual(['T-shirts | TrueLook']));
      page.unmount();
      expect(titles()).toEqual(['Women | TrueLook']);
    });

    it('does not argue for ever with an extension that edits titles too', async () => {
      const extension = new MutationObserver(() => { if (document.title && !document.title.startsWith('(1) ')) document.title = `(1) ${document.title}`; });
      extension.observe(document.head, { childList: true, characterData: true, subtree: true });
      try {
        render(show('category_id=3'));
        await waitFor(() => expect(titles()).toEqual(['(1) T-shirts | TrueLook']));
      } finally {
        extension.disconnect();
      }
    });
  });

  it('gives the title back when the shopper leaves, unless the next page has set its own', () => {
    const first = render(show('gender=female'));
    expect(document.title).toBe('Women | TrueLook');
    first.unmount();
    expect(document.title).toBe('Collection | TrueLook');

    const second = render(show('gender=female'));
    document.title = 'Our story | TrueLook';
    second.unmount();
    expect(document.title).toBe('Our story | TrueLook');
  });

  it('leaves the home page alone', () => {
    document.title = 'TrueLook | Premium E-Commerce';
    state.query = 'gender=female';
    render(<Storefront />);
    expect(document.title).toBe('TrueLook | Premium E-Commerce');
    expect(marked()).toEqual([]);
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });
});
