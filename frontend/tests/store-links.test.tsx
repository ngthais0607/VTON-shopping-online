import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { Footer } from '../app/store/components/Footer';
import { Header } from '../app/store/components/Header';
import { HeroSection } from '../app/store/components/HeroSection';
import { BrandValues, CategoryStories, EditorialStory } from '../app/store/components/LuxurySections';

vi.mock('@/hooks/use-session', () => ({ useSession: () => ({ user: null, logout: vi.fn() }) }));
vi.mock('../app/store/context/CartContext', () => ({ useCart: () => ({ totalCount: 0, setIsCartOpen: vi.fn() }) }));

function storeLinks() {
  render(<><Header /><HeroSection /><CategoryStories /><EditorialStory /><BrandValues /><Footer /></>);
  return screen.getAllByRole('link')
    .map(link => ({ name: link.textContent, url: new URL(link.getAttribute('href')!, 'https://shop.test') }))
    .filter(({ url }) => url.pathname.startsWith('/store'));
}

it('has no link to a page that does not exist', () => {
  const broken = storeLinks().filter(({ url }) => !existsSync(join(process.cwd(), 'app', url.pathname, 'page.tsx')));
  expect(broken.map(({ name }) => name)).toEqual([]);
});

// A word search finds nothing once no product name contains the word. Gender, sale and newest always follow the catalogue.
it('opens listings by a filter of the catalogue, never by a word search', () => {
  const listings = storeLinks().filter(({ url }) => url.pathname === '/store/collection');
  expect(listings.length).toBeGreaterThan(5);
  expect(listings.filter(({ url }) => url.searchParams.has('search')).map(({ name }) => name)).toEqual([]);
});
