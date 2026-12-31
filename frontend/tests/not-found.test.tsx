import { render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import NotFound, { metadata } from '../app/not-found';

vi.mock('@/hooks/use-session', () => ({ useSession: () => ({ user: null, logout: vi.fn() }) }));

it('names the problem and keeps the shop header and a way back', () => {
  render(<NotFound />);
  const main = within(screen.getByRole('main'));
  expect(main.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible();
  expect(main.getByRole('link', { name: 'Back to store' })).toHaveAttribute('href', '/store');
  expect(within(screen.getByRole('banner')).getByRole('link', { name: 'TrueLook home' })).toHaveAttribute('href', '/store');
  expect(metadata.title).toBe('Page not found');
});
