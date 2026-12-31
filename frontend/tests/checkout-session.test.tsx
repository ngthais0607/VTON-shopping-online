/* eslint-disable @next/next/no-img-element */
import { act,fireEvent,render,screen,waitFor } from '@testing-library/react';
import { SWRConfig } from 'swr';
import { afterEach,beforeEach,expect,it,vi } from 'vitest';
import CheckoutPage from '../app/store/checkout/page';
import { clearAccessToken,setAccessToken } from '../lib/session';
const { get, post, push, clearCart, leave } = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), push: vi.fn(), clearCart: vi.fn(), leave: vi.fn(),
}));
vi.mock('@/lib/api', () => ({apiGet:get, apiPost:post, logoutSession:vi.fn()}));
vi.mock('next/navigation', () => ({useRouter:() => ({push})}));
vi.mock('../app/store/components/Header', () => ({Header:() => null}));
vi.mock('../app/store/components/Footer', () => ({Footer:() => null}));
vi.mock('../app/store/context/CartContext', () => ({useCart:() => ({cartItems:[{productId:1,variantId:1,quantity:1,product:{name:'Shirt',price:100,currency:'VND',images:[]}}],totalAmount:100,clearCart,isLoaded:true})}));
vi.mock('next/image', () => ({default:({src,alt}:{src:string;alt:string}) => <img src={src} alt={alt}/> }));

beforeEach(() => {
  vi.stubGlobal('location', {assign:leave});
  localStorage.clear();
  act(() => clearAccessToken());
  get.mockReset();
  post.mockReset();
  push.mockReset();
  clearCart.mockReset();
  get.mockResolvedValue({id:1,username:'buyer',email:'buyer@example.com',first_name:'Session Buyer',last_name:null,role:'customer',created_at:null,updated_at:null});
});
afterEach(() => { act(() => clearAccessToken()); });
function checkout() {
  return render(<SWRConfig value={{provider:() => new Map(),dedupingInterval:0}}><CheckoutPage/></SWRConfig>);
}

it('prefills the name from an in-memory authenticated session', async () => {
  act(() => setAccessToken('in-memory-token'));
  checkout();
  await waitFor(() => expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Session Buyer'));
  expect(get).toHaveBeenCalledWith('/users/me');
});

it('fills in the whole name, not only its first word', async () => {
  get.mockResolvedValue({id:1,username:'anh',email:'anh@example.com',first_name:'Lê',last_name:'Hoàng Anh',role:'customer',created_at:null,updated_at:null});
  act(() => setAccessToken('in-memory-token'));
  checkout();
  await waitFor(() => expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Lê Hoàng Anh'));
});

it('falls back to the username when the account has no name', async () => {
  get.mockResolvedValue({id:1,username:'anh',email:'anh@example.com',first_name:null,last_name:null,role:'customer',created_at:null,updated_at:null});
  act(() => setAccessToken('in-memory-token'));
  checkout();
  await waitFor(() => expect(screen.getByPlaceholderText('John Doe')).toHaveValue('anh'));
});

it('does not request the user when no session exists', async () => {
  checkout();
  await act(async () => {});
  expect(screen.getByPlaceholderText('John Doe')).toHaveValue('');
  expect(get).not.toHaveBeenCalledWith('/users/me');
  expect(screen.getByRole('button', {name:/Place Order/})).toBeDisabled();
  expect(screen.getByRole('link', {name:/sign in/i})).toHaveAttribute('href', '/login?next=/store/checkout');
});

it('clears delivery details when the buyer signs out in another tab', async () => {
  act(() => setAccessToken('in-memory-token'));
  checkout();
  await waitFor(() => expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Session Buyer'));
  fireEvent.change(screen.getByLabelText('Phone number'), {target:{value:'0987654321'}});
  act(() => clearAccessToken());
  expect(screen.getByLabelText('Phone number')).toHaveValue('');
  expect(screen.getByPlaceholderText('John Doe')).toHaveValue('');
});

it('ignores an earlier buyer’s pending order response after an account switch', async () => {
  let resolveOrder!: (value: unknown) => void;
  post.mockReturnValueOnce(new Promise(resolve => { resolveOrder = resolve; }));
  act(() => setAccessToken('buyer-one'));
  checkout();
  await screen.findByDisplayValue('Session Buyer');
  fireEvent.change(screen.getByLabelText('Phone number'), {target:{value:'0987654321'}});
  fireEvent.change(screen.getByLabelText('Delivery address'), {target:{value:'123 Test Street'}});
  fireEvent.click(screen.getByRole('button', {name:/Place Order/}));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

  get.mockResolvedValue({id:2,first_name:'Second Buyer'});
  act(() => setAccessToken('buyer-two'));
  await screen.findByDisplayValue('Second Buyer');
  await act(async () => resolveOrder({
    payment_method: 'stripe', orders: [{id:11, public_code:'BUYER-ONE'}], checkout_url: 'https://checkout.stripe.com/buyer-one',
  }));
  expect(push).not.toHaveBeenCalled();
  expect(leave).not.toHaveBeenCalled();
  expect(clearCart).not.toHaveBeenCalled();
});

it('reacts to login after checkout has mounted', async () => {
  checkout();
  act(() => { setAccessToken('new-session-token'); });
  await waitFor(() => expect(screen.getByPlaceholderText('John Doe')).toHaveValue('Session Buyer'));
});
