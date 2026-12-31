import { act,render,screen } from '@testing-library/react';
import { afterEach,expect,it,vi } from 'vitest';
import OrderSuccessPage from '../app/store/orders/success/page';
const {search,get} = vi.hoisted(()=>({search:new URLSearchParams('order_ids=11,12'),get:vi.fn()}));
vi.mock('@/lib/api',()=>({apiGet:get}));
vi.mock('next/navigation',()=>({useSearchParams:()=>search}));
vi.mock('../app/store/components/Header',()=>({Header:()=>null}));
vi.mock('../app/store/components/Footer',()=>({Footer:()=>null}));
get.mockResolvedValue({total_amount:30,currency:'USD'});
afterEach(()=>{vi.useRealTimers();get.mockReset().mockResolvedValue({total_amount:30,currency:'USD'});});
it('links every returned order without claiming confirmed payment',async()=>{
  render(<OrderSuccessPage/>);
  await screen.findByText('60.00 USD');
  expect(screen.getByRole('link',{name:'#11'})).toHaveAttribute('href','/store/orders/11');
  expect(screen.getByRole('link',{name:'#12'})).toHaveAttribute('href','/store/orders/12');
  expect(screen.queryByText('Confirmed',{exact:true})).not.toBeInTheDocument();
});
it('shows the committed aggregate instead of stale cart prices',async()=>{
  render(<OrderSuccessPage/>);
  expect(await screen.findByText('60.00 USD')).toBeInTheDocument();
});

const unpaid = {id:21,public_code:'TLCODE21',total_amount:470000,currency:'VND',status:'pending',payment_method:'vietqr',
  payment_status:'pending',expires_at:'2026-12-23T07:35:00Z',paid_at:null};
// SWR keeps answers between tests, so every test opens an order of its own.
async function openOrder(id:number,order:object) {
  vi.useFakeTimers();
  vi.setSystemTime('2026-12-23T07:05:00Z');
  search.set('order_ids',String(id));
  get.mockResolvedValue({...unpaid,...order,id});
  await act(async()=>{render(<OrderSuccessPage/>);});
}

it('says when an unpaid VietQR order is due and links back to its code',async()=>{
  await openOrder(21,{});
  expect(screen.getByText(/waiting for your transfer/i)).toBeInTheDocument();
  expect(screen.getByText('23/12/2026 14:35')).toBeInTheDocument();
  expect(screen.getByRole('timer')).toHaveTextContent('30 min 0 s left');
  expect(screen.getByRole('link',{name:/open transfer details/i})).toHaveAttribute('href','/store/orders/TLCODE21');
});

it('turns into a payment confirmation by itself once the money is in',async()=>{
  await openOrder(22,{});
  expect(screen.queryByText('Payment successful')).toBeNull();
  get.mockResolvedValue({...unpaid,id:22,status:'paid',payment_status:'paid',paid_at:'2026-12-23T07:05:20Z'});
  await act(async()=>{await vi.advanceTimersByTimeAsync(6000);});
  expect(screen.getByText('Payment successful')).toBeInTheDocument();
  expect(screen.getByText('23/12/2026 14:05')).toBeInTheDocument();
  expect(screen.queryByText(/waiting for your transfer/i)).toBeNull();
  expect(screen.queryByText(/does not confirm payment/i)).toBeNull();
});

it('warns against transferring once the deadline has passed',async()=>{
  await openOrder(23,{expires_at:'2026-12-23T07:05:03Z'});
  expect(screen.getByRole('timer')).toBeInTheDocument();
  await act(async()=>{await vi.advanceTimersByTimeAsync(3000);});
  expect(screen.getByText(/do not transfer/i)).toBeInTheDocument();
  expect(screen.queryByRole('timer')).toBeNull();
});

it('asks for no transfer on a COD order',async()=>{
  await openOrder(24,{status:'confirmed',payment_method:'cod',expires_at:null});
  expect(screen.getByText(/does not confirm payment/i)).toBeInTheDocument();
  expect(screen.queryByText(/transfer/i)).toBeNull();
});
