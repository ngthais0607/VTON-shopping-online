import { readdirSync, readFileSync } from 'node:fs';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CartDrawer } from '../app/store/components/CartDrawer';
import { Header } from '../app/store/components/Header';
import { CartProvider } from '../app/store/context/CartContext';
import { LayoutClientWrapper } from '../components/layout-client-wrapper';
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle } from '../components/ui/alert-dialog';
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '../components/ui/dialog';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '../components/ui/dropdown-menu';

const { session } = vi.hoisted(() => ({ session: { user: { id: 1, username: 'boss', role: 'admin' }, isLoading: false, error: null, logout: vi.fn() } }));
vi.mock('@/hooks/use-session', () => ({ useSession: () => session }));
vi.mock('next/navigation', () => ({ usePathname: () => '/orders', useSelectedLayoutSegment: () => null, useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }) }));
vi.mock('@/lib/api', () => ({ apiGet: vi.fn().mockResolvedValue([]), silentRefresh: () => Promise.resolve(), ApiError: class extends Error {} }));

/** What a keyboard does: the button has the focus before it is pressed. */
function press(element: HTMLElement) {
  element.focus();
  fireEvent.click(element);
}
const escape = () => fireEvent.keyDown(document.activeElement!, { key: 'Escape' });

function MenuPage({ children }: { children: (open: boolean, setOpen: (open: boolean) => void) => React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return <>
    <button>First on the page</button>
    <DropdownMenu>
      <DropdownMenuTrigger>Actions</DropdownMenuTrigger>
      <DropdownMenuContent><DropdownMenuItem onClick={() => setOpen(true)}>Delete</DropdownMenuItem></DropdownMenuContent>
    </DropdownMenu>
    {children(open, setOpen)}
  </>;
}
async function chooseDelete() {
  const trigger = screen.getByRole('button', { name: 'Actions' });
  trigger.focus();
  fireEvent.keyDown(trigger, { key: 'Enter' });
  press(await screen.findByRole('menuitem', { name: 'Delete' }));
  return trigger;
}

describe('closing a window', () => {
  beforeEach(() => localStorage.clear());

  it('goes back to the bag button', async () => {
    render(<CartProvider><Header /><CartDrawer /></CartProvider>);
    const bag = screen.getByRole('button', { name: /^Shopping bag/ });
    press(bag);
    expect(await screen.findByRole('dialog', { name: 'Your bag' })).toContainElement(document.activeElement as HTMLElement);
    escape();
    await waitFor(() => expect(bag).toHaveFocus());
  });

  it('goes back to the button that opened an admin dialog', async () => {
    function Page() {
      const [open, setOpen] = useState(false);
      return <><button onClick={() => setOpen(true)}>View order</button><Dialog open={open} onOpenChange={setOpen}><DialogContent><DialogTitle>Order</DialogTitle><DialogDescription>Details</DialogDescription></DialogContent></Dialog></>;
    }
    render(<Page />);
    const button = screen.getByRole('button', { name: 'View order' });
    press(button);
    await screen.findByRole('dialog', { name: 'Order' });
    escape();
    await waitFor(() => expect(button).toHaveFocus());
  });

  it('goes back to the menu button when a menu item opened the dialog', async () => {
    render(<MenuPage>{(open, setOpen) => <Dialog open={open} onOpenChange={setOpen}><DialogContent><DialogTitle>Edit</DialogTitle><DialogDescription>Details</DialogDescription></DialogContent></Dialog>}</MenuPage>);
    const trigger = await chooseDelete();
    await screen.findByRole('dialog', { name: 'Edit' });
    escape();
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('goes back to the menu button when a question is cancelled', async () => {
    render(<MenuPage>{(open, setOpen) => <AlertDialog open={open} onOpenChange={setOpen}><AlertDialogContent><AlertDialogTitle>Delete it?</AlertDialogTitle><AlertDialogDescription>Details</AlertDialogDescription><AlertDialogCancel>Keep</AlertDialogCancel></AlertDialogContent></AlertDialog>}</MenuPage>);
    const trigger = await chooseDelete();
    press(await screen.findByRole('button', { name: 'Keep' }));
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it("still goes to the dialog's own trigger when the opener has gone", async () => {
    function Page() {
      const [open, setOpen] = useState(false);
      return <><Dialog open={open} onOpenChange={setOpen}>
        <DialogTrigger>New category</DialogTrigger>
        <DialogContent><DialogTitle>Category</DialogTitle><DialogDescription>Details</DialogDescription></DialogContent>
      </Dialog>{!open && <button onClick={() => setOpen(true)}>Edit row</button>}</>;
    }
    render(<Page />);
    press(screen.getByRole('button', { name: 'Edit row' }));
    await screen.findByRole('dialog', { name: 'Category' });
    escape();
    await waitFor(() => expect(screen.getByRole('button', { name: 'New category' })).toHaveFocus());
  });
});

describe('the link past the menu', () => {
  const focusable = 'a[href], button:not([disabled]), input, select, summary, [tabindex]:not([tabindex="-1"])';
  function expectSkipLink(menu: HTMLElement) {
    const link = screen.getByRole('link', { name: 'Skip to content' });
    expect(document.querySelector(focusable)).toBe(link);
    const target = document.getElementById(link.getAttribute('href')!.slice(1))!;
    expect(target).toHaveAttribute('tabindex', '-1');
    expect(menu.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(menu).not.toContainElement(target);
  }

  it('is the first stop in the shop and lands after the header', () => {
    render(<CartProvider><Header /><main>Products</main></CartProvider>);
    expectSkipLink(screen.getByRole('banner'));
  });

  it('is the first stop in the admin pages and lands after the sidebar', async () => {
    render(<LayoutClientWrapper><main>Orders</main></LayoutClientWrapper>);
    expectSkipLink(await screen.findByRole('complementary'));
  });
});

describe('the focus ring', () => {
  const css = readFileSync('app/globals.css', 'utf8');
  const light = css.slice(css.indexOf(':root {'), css.indexOf('.dark {'));
  const colour = (name: string) => light.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, 'i'))![1];
  const luminance = (hex: string) => [1, 3, 5]
    .map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
    .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
  const contrast = (a: string, b: string) => {
    const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (high + 0.05) / (low + 0.05);
  };

  // WCAG 1.4.11 asks for 3:1 against what is next to it.
  it.each(['background', 'warm-white', 'secondary'])('stands out against %s', surface => {
    expect(contrast(colour('ring'), colour(surface))).toBeGreaterThanOrEqual(3);
    expect(contrast(colour('sidebar-ring'), colour(surface))).toBeGreaterThanOrEqual(3);
  });

  it('keeps its full colour in the shared controls and the admin theme', () => {
    const faded = readdirSync('components/ui').filter(file => /focus[a-z-]*:ring-[a-z]+\/\d+/.test(readFileSync(`components/ui/${file}`, 'utf8')));
    expect(faded).toEqual([]);
    const rule = readFileSync('app/admin-theme.css', 'utf8').match(/:focus-visible \{([^}]*)\}/)![1];
    expect(rule).toContain('var(--ring)');
  });
});
