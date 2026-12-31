/* Test image double avoids the Next.js image optimizer in jsdom. */
/* eslint-disable @next/next/no-img-element */
import { act,cleanup,fireEvent,render,screen,waitFor } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { beforeEach,expect,it,vi } from 'vitest';
import { webcrypto } from 'node:crypto';
import CheckoutPage from '../app/store/checkout/page';
import { CartProvider } from '../app/store/context/CartContext';
import { clearAccessToken,setAccessToken } from '../lib/session';
const {post,get,push} = vi.hoisted(()=>({post:vi.fn(),get:vi.fn(),push:vi.fn()}));
vi.mock('@/lib/api',()=>({apiPost:post,apiGet:get}));
vi.mock('next/navigation',()=>({useRouter:()=>({push,replace:push})}));
vi.mock('../app/store/components/Header',()=>({Header:()=>null}));
vi.mock('../app/store/components/Footer',()=>({Footer:()=>null}));
vi.mock('next/image',()=>({default:({src,alt}:{src:string;alt:string})=><img src={src} alt={alt}/>}));
const order = { id: 11, user_id: 1, product_id: 1, product_name: 'Test product', unit_price: 25, quantity: 1, total: 25, total_amount: 25, currency: 'USD', status: 'confirmed', payment_method: 'cod', payment_status: 'pending', customer_name: 'Customer', customer_phone: '0987654321', shipping_address: '123 Test Street', notes: null, expires_at: null, paid_at: null, created_at: null };
beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto);
  post.mockReset();
  push.mockReset();
  get.mockImplementation((url: string) => {
    if (url === '/users/me') {
      return Promise.resolve({ id: 1, username: 'customer', email: 'customer@example.com', first_name: 'Customer', last_name: null, role: 'customer', created_at: null, updated_at: null });
    }
    if (typeof url === 'string' && url.startsWith('/products/variants/lookup')) {
      return Promise.resolve([{
        id: 101,
        product_id: 1,
        product_name: 'Test product',
        product_slug: 'test-product',
        currency: 'USD',
        sku: 'TEST-1',
        size: 'ONE_SIZE',
        color_name: 'Default',
        price: 25,
        stock_quantity: 10,
        reserved_quantity: 0,
        sold_quantity: 0,
        available_stock: 10,
        is_active: true,
        image_url: null,
      }]);
    }
    return Promise.resolve(null);
  });
  localStorage.clear();
  clearAccessToken();
  setAccessToken('test');
  localStorage.setItem('truelook_cart_v2', JSON.stringify([{ productId: 1, variantId: 101, quantity: 1 }]));
});
async function checkoutForm() {
  const { container } = render(<SWRConfig value={{provider:() => new Map()}}><CartProvider><CheckoutPage /></CartProvider></SWRConfig>);
  await waitFor(() => expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Customer'));
  fireEvent.change(screen.getByPlaceholderText('+84 987 654 321'), { target: { value: '0987654321' } });
  fireEvent.change(screen.getByPlaceholderText('123 Commerce St, District 1, Ho Chi Minh City'), { target: { value: '123 Test Street' } });
  return container.querySelector('form')!;
}
it('submits once when two submit events occur before the response', async () => {
  let resolve!: (value: unknown) => void;
  post.mockReturnValue(new Promise(r => { resolve = r; }));
  const form = await checkoutForm();
  fireEvent.submit(form);
  fireEvent.submit(form);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].payment_method).toBe('cod');
  expect(post.mock.calls[0][1].items).toEqual([{variant_id:101, quantity:1, expected_unit_price:25, expected_currency:'USD'}]);
  await act(async () => resolve({ message: 'ok', orders: [order, { ...order, id: 12 }], total_amount: 50, payment_method: 'cod', vietqr: null }));
  await waitFor(() => expect(push).toHaveBeenCalledWith('/store/orders/success?order_ids=11,12'));
  expect(JSON.parse(localStorage.getItem('truelook_cart_v2')!)).toEqual([]);
});
it('cannot submit while prices are loading, including a direct form submit', async () => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation((url: string) => url.includes('/lookup') ? new Promise(() => {}) : normal(url));
  const form = await checkoutForm();
  expect(screen.getByRole('button', {name: /Place Order/})).toBeDisabled();
  expect(screen.queryByText(/Place Order.*0\s*₫/)).toBeNull();
  fireEvent.submit(form);
  expect(post).not.toHaveBeenCalled();
});

it('only removes purchased quantities when another tab updates the bag during checkout', async () => {
  let finish!: (result: unknown) => void;
  post.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  const form = await checkoutForm();
  fireEvent.submit(form);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  const newLine = {variantId: 102, productId: 2, quantity: 3};
  const key = 'truelook_cart_v2';
  const newValue = JSON.stringify([{variantId: 101, productId: 1, quantity: 2}, newLine]);
  localStorage.setItem(key, newValue);
  act(() => { window.dispatchEvent(new StorageEvent('storage', {key, newValue, storageArea:localStorage})); });
  await act(async () => finish({orders:[order],payment_method:'cod'}));
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual([{variantId: 101, productId: 1, quantity: 1}, newLine]);
  expect(push).toHaveBeenCalledWith('/store/orders/success?order_ids=11');
});

it('does not resubmit a bag that has already been checked out in another tab', async () => {
  await checkoutForm();
  const key = 'truelook_cart_v2';
  localStorage.setItem(key, '[]');
  act(() => { window.dispatchEvent(new StorageEvent('storage', {key, newValue:'[]', storageArea:localStorage})); });
  expect(screen.queryByRole('button', {name:/Place Order/})).toBeNull();
  expect(screen.getByText('Your bag is empty.')).toBeVisible();
});

it('keeps shipping details on lookup failure and enables checkout after a retry', async () => {
  const normal = get.getMockImplementation()!;
  let failed = false;
  get.mockImplementation((url: string) => {
    if (!failed && url.includes('/lookup')) {
      failed = true;
      return Promise.reject(new Error('offline'));
    }
    return normal(url);
  });
  const form = await checkoutForm();
  fireEvent.submit(form);
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole('button', {name: /retry/i}));
  expect(await screen.findByRole('button', {name: /Place Order.*\$25\.00/})).toBeEnabled();
  expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Customer');
  expect(screen.getByRole('radio', {name: /VietQR/})).toBeDisabled();
});

it.each([
  ['missing', []],
  ['unavailable', [{id:101, product_id:1, price:25, currency:'VND', available_stock:0, is_active:true}]],
  ['inactive', [{id:101, product_id:1, price:25, currency:'VND', available_stock:2, is_active:false}]],
  ['wrong product', [{id:101, product_id:3, price:25, currency:'VND', available_stock:2, is_active:true}]],
] as const)('blocks a %s variant after restoring the cart', async (_, variants) => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation((url: string) => url.includes('/lookup') ? Promise.resolve(variants) : normal(url));
  const form = await checkoutForm();
  expect(screen.getByRole('button', {name: /Place Order/})).toBeDisabled();
  fireEvent.submit(form);
  expect(post).not.toHaveBeenCalled();
  expect(JSON.parse(localStorage.getItem('truelook_cart_v2')!)).toHaveLength(1);
});

it('reloads a changed price without automatically repeating the order', async () => {
  const normal = get.getMockImplementation()!;
  let amount = 25;
  get.mockImplementation(async (url: string) => {
    const result = await normal(url);
    if (url.includes('/lookup')) result[0].price = amount;
    return result;
  });
  const form = await checkoutForm();
  amount = 30;
  post.mockRejectedValueOnce(Object.assign(new Error('Price changed'), {code:'cart_price_changed'}));
  fireEvent.submit(form);
  expect(await screen.findByRole('button', {name: /Place Order.*\$30\.00/})).toBeEnabled();
  expect(post).toHaveBeenCalledTimes(1);
  expect(JSON.parse(localStorage.getItem('truelook_cart_v2')!)).toHaveLength(1);
});
it('reuses the checkout key on offline and 5xx retries and changes it for edited delivery details', async () => {
  const form = await checkoutForm();
  post.mockRejectedValueOnce(new Error('Offline'))
    .mockRejectedValueOnce(Object.assign(new Error('Try again'), {status: 503}))
    .mockResolvedValueOnce({orders: [order],payment_method:'cod'});
  fireEvent.submit(form);
  await screen.findByText('Offline');
  const key = post.mock.calls[0][2]['Idempotency-Key'];
  expect(key).toMatch(/^[a-f0-9-]{32,64}$/i);
  expect(JSON.stringify(localStorage)).not.toMatch(/123 Test Street|0987654321|Customer/);
  fireEvent.submit(form);
  await screen.findByText('Try again');
  expect(post.mock.calls[1][2]['Idempotency-Key']).toBe(key);
  fireEvent.change(screen.getByLabelText('Delivery address'), {target:{value:'456 Test Street'}});
  fireEvent.submit(form);
  await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[2][2]['Idempotency-Key']).not.toBe(key);
});

it('requires an explicit retry after a key conflict and rotates that key', async () => {
  post.mockRejectedValueOnce(Object.assign(new Error('Different order'), {status:409, code:'idempotency_key_conflict'}))
    .mockResolvedValueOnce({orders:[order],payment_method:'cod'});
  const form = await checkoutForm();
  fireEvent.submit(form);
  await screen.findByText('Different order');
  const key = post.mock.calls[0][2]['Idempotency-Key'];
  expect(post).toHaveBeenCalledTimes(1);
  fireEvent.submit(form);
  await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[1][2]['Idempotency-Key']).not.toBe(key);
});

it('reuses the same key after remounting but issues a new one for a new purchase', async () => {
  post.mockRejectedValueOnce(new Error('Offline'))
    .mockResolvedValue({orders:[order],payment_method:'cod'});
  fireEvent.submit(await checkoutForm());
  await screen.findByText('Offline');
  const key = post.mock.calls[0][2]['Idempotency-Key'];
  cleanup();
  fireEvent.submit(await checkoutForm());
  await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[1][2]['Idempotency-Key']).toBe(key);
  cleanup();
  localStorage.setItem('truelook_cart_v2', JSON.stringify([{ productId: 1, variantId: 101, quantity: 1 }]));
  fireEvent.submit(await checkoutForm());
  await waitFor(() => expect(push).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[2][2]['Idempotency-Key']).not.toBe(key);
});

it.each(['paid', 'expired', 'cancelled', 'pending'])('does not issue another QR for a replayed %s order without a valid transfer', async status => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation(async (url: string) => {
    const result = await normal(url);
    if (url.includes('/lookup')) result[0].currency = 'VND';
    return result;
  });
  const form = await checkoutForm();
  const expires_at = status === 'pending' ? new Date(Date.now() - 1000).toISOString() : null;
  post.mockResolvedValueOnce({orders:[{...order,status,public_code:'TL1',expires_at}],payment_method:'vietqr',
    vietqr: status === 'pending' ? null : {qr_url:'/qr-code',account_no:'test',account_name:'Test',memo:'TL1',amount:25}});
  fireEvent.click(screen.getByRole('radio',{name:/VietQR/}));
  fireEvent.submit(form);
  await waitFor(() => expect(push).toHaveBeenCalled());
  expect(screen.queryByAltText('VietQR Payment Code')).toBeNull();
  if (status !== 'paid') expect(push).toHaveBeenCalledWith('/store/orders/TL1');
});

it('keeps the cart and entered fields after checkout failure', async () => {
  post.mockRejectedValue(new Error('Insufficient stock'));
  const form = await checkoutForm();
  fireEvent.submit(form);
  await waitFor(() => expect(screen.getByText('Insufficient stock')).toBeInTheDocument());
  expect(JSON.parse(localStorage.getItem('truelook_cart_v2')!)).toHaveLength(1);
  expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Customer');
});

it.each([
  [0, false], [0.49, false], [0.5, true], [9_999_999_999.49, true], [9_999_999_999.5, false],
] as const)('checks VietQR rounding limits for %s VND while keeping COD available', async (price, allowed) => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation(async (url: string) => {
    const result = await normal(url);
    if (url.includes('/lookup')) Object.assign(result[0], {price, currency:'VND'});
    return result;
  });
  const form = await checkoutForm();
  const qr = screen.getByRole('radio', {name:/VietQR/});
  expect(qr).toHaveProperty('disabled', !allowed);
  expect(screen.getByRole('button', {name:/Place Order/})).toBeEnabled();
  if (price === 0) {
    post.mockResolvedValueOnce({orders:[order],payment_method:'cod'});
    fireEvent.submit(form);
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(post.mock.calls[0][1].payment_method).toBe('cod');
  }
});

it('blocks checkout when the combined total exceeds the order amount limit', async () => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation(async (url: string) => {
    const result = await normal(url);
    if (url.includes('/lookup')) Object.assign(result[0], {price:5_000_000_000, currency:'VND'});
    return result;
  });
  localStorage.setItem('truelook_cart_v2', JSON.stringify([{ productId: 1, variantId: 101, quantity: 2 }]));
  const form = await checkoutForm();
  expect(screen.getByRole('button', {name:/Place Order/})).toBeDisabled();
  fireEvent.submit(form);
  expect(post).not.toHaveBeenCalled();
});

it('does not keep showing a VietQR code beyond the payment deadline', async () => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation(async (url: string) => {
    const result = await normal(url);
    if (url.includes('/lookup')) result[0].currency = 'VND';
    return result;
  });
  const form = await checkoutForm();
  const pending = {...order, status:'pending', payment_method:'vietqr', currency:'VND',
    public_code:'TLTEST', expires_at: new Date(Date.now() - 1000).toISOString()};
  post.mockResolvedValueOnce({orders:[pending],payment_method:'vietqr',
    vietqr:{qr_url:'/qr-code',account_no:'test',account_name:'Test',memo:'TLTEST',amount:25}});
  fireEvent.click(screen.getByRole('radio',{name:/VietQR/}));
  fireEvent.submit(form);
  await waitFor(()=>expect(push).toHaveBeenCalledWith('/store/orders/TLTEST'));
  expect(screen.queryByAltText('VietQR Payment Code')).toBeNull();
});

it('shows in the payment dialog when the transfer is due, then leaves by itself once it is paid', async () => {
  const normal = get.getMockImplementation()!;
  let status = 'pending';
  get.mockImplementation(async (url: string) => {
    if (url === '/orders/11') return {...order, status};
    const result = await normal(url);
    if (url.includes('/lookup')) result[0].currency = 'VND';
    return result;
  });
  const form = await checkoutForm();
  post.mockResolvedValueOnce({orders:[{...order, status:'pending', payment_method:'vietqr', currency:'VND',
    public_code:'TLTEST', expires_at: new Date(Date.now() + 30 * 60_000).toISOString()}], payment_method:'vietqr',
    vietqr:{qr_url:'/qr-code',account_no:'test',account_name:'Test',memo:'TL11',amount:25}});
  fireEvent.click(screen.getByRole('radio',{name:/VietQR/}));
  fireEvent.submit(form);
  expect(await screen.findByRole('timer')).toHaveTextContent(/^(30 min 0|29 min \d+) s left$/);
  expect(screen.getByText(/waiting for your transfer/i)).toBeInTheDocument();
  status = 'paid';
  await waitFor(() => expect(push).toHaveBeenCalledWith('/store/orders/success?codes=TLTEST&order_ids=11'), {timeout: 5000});
});
