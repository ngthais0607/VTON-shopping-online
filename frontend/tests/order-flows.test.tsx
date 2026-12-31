import { render,screen } from '@testing-library/react';
import { afterEach,expect,it,vi } from 'vitest';
import OrderSuccessPage from '../app/store/orders/success/page';
const {search,get} = vi.hoisted(()=>({search:new URLSearchParams('order_ids=11,12'),get:vi.fn()}));
vi.mock('@/lib/api',()=>({apiGet:get}));
vi.mock('next/navigation',()=>({useSearchParams:()=>search}));
vi.mock('../app/store/components/Header',()=>({Header:()=>null}));
vi.mock('../app/store/components/Footer',()=>({Footer:()=>null}));
get.mockResolvedValue({total_amount:30,currency:'USD'});
afterEach(()=>{get.mockReset().mockResolvedValue({total_amount:30,currency:'USD'});});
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
it('does not call a placed order paid', async()=>{
  render(<OrderSuccessPage/>);
  expect(await screen.findByText(/does not confirm payment/i)).toBeInTheDocument();
  expect(screen.queryByText(/transfer|VietQR/i)).toBeNull();
});
