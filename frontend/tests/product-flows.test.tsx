/* Test image double avoids the Next.js image optimizer in jsdom. */
/* eslint-disable @next/next/no-img-element */
import { act,fireEvent,render,screen,waitFor } from '@testing-library/react';
import { beforeEach,expect,it,vi } from 'vitest';
import ProductsPage from '../app/products/page';
import { ImageUploader } from '../components/image-uploader';
const {get,upload,post,patch,remove,productState,categoryState} = vi.hoisted(()=>({get:vi.fn(),upload:vi.fn(),post:vi.fn(),patch:vi.fn(),remove:vi.fn(),productState:{error:null as Error|null,products:[] as any[],total:0},categoryState:{error:null as Error|null}}));
vi.mock('@/lib/api',()=>({apiGet:get,apiUpload:upload,apiPost:post,apiPatch:patch,apiPut:patch,apiDelete:remove}));
vi.mock('@/components/ui/dropdown-menu',()=>({DropdownMenu:({children}:any)=><div>{children}</div>,DropdownMenuTrigger:({children}:any)=><>{children}</>,DropdownMenuContent:({children}:any)=><div>{children}</div>,DropdownMenuItem:({children,onClick}:any)=><button onClick={onClick}>{children}</button>}));
vi.mock('@/hooks/use-products',()=>({useProducts:()=>({isLoading:false,mutate:async()=>{},...productState})}));
vi.mock('@/hooks/use-categories',()=>({useCategoryOptions:()=>({categories:[],mutate:async()=>{},...categoryState})}));
vi.mock('@/components/header',()=>({Header:()=>null}));
vi.mock('next/image',()=>({default:({src,alt}:{src:string;alt:string})=><img src={src} alt={alt}/>}));
beforeEach(()=>{productState.error=null;productState.products=[];productState.total=0;categoryState.error=null;remove.mockReset();get.mockReset();get.mockResolvedValue([]);upload.mockReset();post.mockReset();patch.mockReset();URL.createObjectURL=vi.fn(()=> 'blob:preview');URL.revokeObjectURL=vi.fn();});
const existingProduct={id:7,name:'Existing',price:10,currency:'USD',stock_quantity:10,reserved_quantity:0,sold_quantity:0,is_active:true,category:null,images:[],created_at:null,updated_at:null};
it('reports a delete failure on the product page',async()=>{
  productState.products=[existingProduct];productState.total=1;remove.mockRejectedValue(new Error('Delete unavailable'));
  render(<ProductsPage/>);
  fireEvent.click(screen.getByRole('button',{name:'Delete'}));
  fireEvent.click(screen.getAllByRole('button',{name:'Delete'}).at(-1)!);
  expect(await screen.findByText('Delete unavailable')).toBeInTheDocument();
});
it('returns an empty final page to page one even when the total reaches zero',async()=>{
  productState.products=[existingProduct];productState.total=21;
  const {rerender}=render(<ProductsPage/>);
  await act(async()=>{await new Promise(resolve=>setTimeout(resolve,350));});
  fireEvent.click(screen.getByRole('button',{name:'Next'}));
  expect(screen.getByRole('button',{name:'Previous'})).not.toBeDisabled();
  productState.products=[];productState.total=0;rerender(<ProductsPage/>);
  await waitFor(()=>expect(screen.getByRole('button',{name:'Previous'})).toBeDisabled());
});
it('shows catalog and category failures without an empty success state',()=>{
  productState.error=new Error('Catalog unavailable');categoryState.error=new Error('Categories unavailable');
  render(<ProductsPage/>);
  expect(screen.getByText('Catalog unavailable')).toBeInTheDocument();
  expect(screen.getByText('Categories unavailable')).toBeInTheDocument();
  expect(screen.queryByText('No products found')).not.toBeInTheDocument();
});
it('clears the pending file when its preview is removed',async()=>{
  const selected=vi.fn();
  const {container}=render(<ImageUploader onUploadSuccess={()=>{}} onFileSelected={selected}/>);
  fireEvent.change(container.querySelector('input[type=file]')!,{target:{files:[new File(['a'],'a.png',{type:'image/png'})]}});
  await waitFor(()=>expect(screen.getByAltText('Product Preview')).toBeInTheDocument());
  const removePreview = screen.getByRole('button', { name: 'Remove selected image' });
  await waitFor(() => expect(removePreview).toBeEnabled());
  fireEvent.click(removePreview);
  expect(selected).toHaveBeenLastCalledWith(null);
});
it('clears the pending file after a persisted replacement succeeds',async()=>{
  const selected=vi.fn();upload.mockResolvedValue({id:'b',url:'https://images.example.test/b.png'});
  const {container}=render(<ImageUploader productId={7} onUploadSuccess={()=>{}} onFileSelected={selected}/>);
  fireEvent.change(container.querySelector('input[type=file]')!,{target:{files:[new File(['b'],'b.png',{type:'image/png'})]}});
  await waitFor(()=>expect(selected).toHaveBeenLastCalledWith(null));
});
it('retains the replacement file for retry if its immediate upload fails',async()=>{
  const selected=vi.fn();const failure=new Error('Replacement unavailable');upload.mockRejectedValue(failure);
  const consoleError=vi.spyOn(console,'error').mockImplementation(()=>{});
  try {
  const file=new File(['b'],'b.png',{type:'image/png'});
  const {container}=render(<ImageUploader productId={7} onUploadSuccess={()=>{}} onFileSelected={selected}/>);
  fireEvent.change(container.querySelector('input[type=file]')!,{target:{files:[file]}});
  await screen.findByText('Replacement unavailable');
  expect(selected).toHaveBeenLastCalledWith(file);
  expect(consoleError).toHaveBeenCalledExactlyOnceWith('Upload failed',failure);
  } finally { consoleError.mockRestore(); }
});
it('displays the persisted image returned by the server', async()=>{
  upload.mockResolvedValue({id:'image-1',url:'https://images.example.test/p.png'});
  const saved=vi.fn();
  const {container}=render(<ImageUploader productId={7} onUploadSuccess={saved}/>);
  fireEvent.change(container.querySelector('input[type=file]')!,{target:{files:[new File(['png'],'p.png',{type:'image/png'})]}});
  await waitFor(()=>expect(screen.getByAltText('Product Preview')).toHaveAttribute('src','https://images.example.test/p.png'));
  expect(saved).toHaveBeenCalledWith('https://images.example.test/p.png');
  expect(upload.mock.calls[0][1].get('is_primary')).toBe('true');
});

it('rejects files above the backend 5MB limit before upload', async () => {
  const { container } = render(<ImageUploader productId={7} onUploadSuccess={() => {}} />);
  const file = new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'large.png', { type: 'image/png' });
  fireEvent.change(container.querySelector('input[type=file]')!, { target: { files: [file] } });
  expect(await screen.findByText(/must not exceed 5MB/)).toBeInTheDocument();
  expect(upload).not.toHaveBeenCalled();
});
it('retries an image failure without creating the product twice', async()=>{
  post.mockResolvedValue({id:7,name:'New product',price:10,currency:'USD',stock_quantity:0,reserved_quantity:0,sold_quantity:0,is_active:true,category:null,description:null,images:[],created_at:null,updated_at:null});
  patch.mockResolvedValue({id:7});
  upload.mockRejectedValueOnce(new Error('Storage offline')).mockResolvedValueOnce({id:'image-1',url:'https://images.example.test/p.png'});
  render(<ProductsPage/>);
  fireEvent.click(screen.getByRole('button',{name:'Create Product'}));
  fireEvent.change(screen.getByPlaceholderText('Enter product name'),{target:{value:'New product'}});
  fireEvent.change(screen.getByPlaceholderText('0.00'),{target:{value:'10'}});
  fireEvent.change(document.querySelector('input[type=file]')!,{target:{files:[new File(['png'],'p.png',{type:'image/png'})]}});
  await screen.findByAltText('Staged image 1');
  fireEvent.click(screen.getAllByRole('button',{name:'Create Product'}).at(-1)!);
  await waitFor(()=>expect(screen.getByRole('alert')).toHaveTextContent('Storage offline'));
  fireEvent.click(screen.getByRole('button',{name:'Update Product'}));
  await waitFor(()=>expect(upload).toHaveBeenCalledTimes(2));
  expect(post).toHaveBeenCalledTimes(1);
  expect(upload.mock.calls[1][0]).toBe('/products/7/upload-image');
});
it('keeps the garment for retry without re-uploading the cover, and sends the try-on switch', async()=>{
  post.mockResolvedValue({id:7,name:'New product',price:10,currency:'USD',stock_quantity:0,reserved_quantity:0,sold_quantity:0,is_active:true,category:null,description:null,images:[],created_at:null,updated_at:null});
  patch.mockResolvedValue({id:7});
  upload.mockResolvedValueOnce({id:'cover',url:'https://images.example.test/c.png'}).mockRejectedValueOnce(new Error('Storage offline')).mockResolvedValueOnce({id:'g',url:'https://images.example.test/g.png'});
  render(<ProductsPage/>);
  fireEvent.click(screen.getByRole('button',{name:'Create Product'}));
  fireEvent.change(screen.getByPlaceholderText('Enter product name'),{target:{value:'New product'}});
  fireEvent.change(screen.getByPlaceholderText('0.00'),{target:{value:'10'}});
  fireEvent.click(screen.getByLabelText('Offer virtual try-on'));
  const inputs=document.querySelectorAll('input[type=file]');
  fireEvent.change(inputs[0],{target:{files:[new File(['png'],'c.png',{type:'image/png'})]}});
  fireEvent.change(inputs[1],{target:{files:[new File(['png'],'g.png',{type:'image/png'})]}});
  expect(await screen.findByText('Selected: g.png')).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('button',{name:'Create Product'}).at(-1)!);
  await waitFor(()=>expect(screen.getByRole('alert')).toHaveTextContent('Storage offline'));
  expect(post.mock.calls[0][1]).toMatchObject({vton_enabled:false});
  fireEvent.click(screen.getByRole('button',{name:'Update Product'}));
  await waitFor(()=>expect(upload).toHaveBeenCalledTimes(3));
  expect(upload.mock.calls.map(call=>call[0])).toEqual(['/products/7/upload-image','/products/7/images','/products/7/images']);
  expect(patch.mock.calls[0][1]).toMatchObject({vton_enabled:false});
});
it('retains a file input after preview and releases local previews', async()=>{
  const {container,unmount}=render(<ImageUploader onUploadSuccess={()=>{}}/>);
  fireEvent.change(container.querySelector('input[type=file]')!,{target:{files:[new File(['png'],'p.png',{type:'image/png'})]}});
  await waitFor(()=>expect(screen.getByAltText('Product Preview')).toBeInTheDocument());
  expect(container.querySelector('input[type=file]')).not.toBeNull();
  unmount();
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:preview');
});
it('displays warning badge when product has no active variants', async () => {
  productState.products = [{ ...existingProduct, variants: [] }];
  productState.total = 1;
  render(<ProductsPage />);
  expect(screen.getByText('Hidden from the store until variants are added')).toBeInTheDocument();
});
it('shows activation guidance when creating a product without active variants', async () => {
  render(<ProductsPage />);
  fireEvent.click(screen.getByRole('button', { name: 'Create Product' }));
  expect(screen.getByText('Add variants, then activate')).toBeInTheDocument();
});

it('uses the same primary cover in the admin grid as the product response', () => {
  productState.products = [{ ...existingProduct, images: [{ id: 'cover', url: '/cover.png', is_primary: true }, { id: 'old', url: '/old.png', is_primary: false }] }];
  productState.total = 1;
  render(<ProductsPage />);
  fireEvent.click(screen.getByRole('button', { name: 'Grid' }));
  expect(screen.getByAltText('Existing')).toHaveAttribute('src', '/cover.png');
});

it('fetches full admin detail before editing a product from a summary row', async () => {
  productState.products = [{ ...existingProduct, slug: 'existing' }];
  productState.total = 1;
  get.mockResolvedValue({ ...existingProduct, slug: 'existing', variants: [{ id: 101, is_active: true }] });
  render(<ProductsPage />);
  fireEvent.click(screen.getByRole('button', { name: 'Edit Product' }));
  expect(await screen.findByRole('button', { name: 'Update Product' })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/products/by-slug/existing');
  expect(screen.queryByText('Add variants, then activate')).not.toBeInTheDocument();
});

it('does not claim a summary without variant details has no variants', () => {
  productState.products = [existingProduct];
  productState.total = 1;
  render(<ProductsPage />);
  expect(screen.queryByText('Hidden from the store until variants are added')).not.toBeInTheDocument();
});

it('updates the open product and the next adjustment after saving stock', async () => {
  const product = { ...existingProduct, slug: 'existing' };
  productState.products = [product];
  productState.total = 1;
  const variant = { id: 101, product_id: 7, sku: 'P-7', size: 'M', color_name: 'Black', is_active: true,
    stock_quantity: 10, available_stock: 10, reserved_quantity: 0, sold_quantity: 0 };
  const updated = { ...variant, stock_quantity: 18, available_stock: 18 };
  get.mockResolvedValueOnce({ ...product, variants: [variant] })
    .mockResolvedValue({ ...product, stock_quantity: 18, available_stock: 18, variants: [updated] });
  post.mockResolvedValue(updated);
  render(<ProductsPage />);
  fireEvent.click(screen.getByRole('button', { name: 'View Details' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Adjust Stock' }));
  fireEvent.change(screen.getByLabelText('Units to add or remove'), { target: { value: '8' } });
  fireEvent.change(screen.getByLabelText('Adjustment reason'), { target: { value: 'Delivery' } });
  fireEvent.click(screen.getByRole('button', { name: 'Confirm Adjustment' }));
  expect(await screen.findByText('Stock: 18 (Available: 18)')).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith('/variants/101/adjust-stock', { delta: 8, reason: 'Delivery' });
  fireEvent.click(screen.getByRole('button', { name: 'Adjust Stock' }));
  expect(screen.getByText('18 in total, with 0 reserved and 0 already sold.')).toBeInTheDocument();
  expect(screen.getByLabelText('Units to add or remove')).toHaveValue(null);
}, 15000);

it('shows newly generated variants without reopening product details', async () => {
  const product = { ...existingProduct, slug: 'existing' };
  productState.products = [product];
  productState.total = 1;
  const variant = { id: 101, product_id: 7, sku: 'P-7', size: 'M', color_name: 'Black', is_active: true,
    stock_quantity: 10, available_stock: 10, reserved_quantity: 0, sold_quantity: 0 };
  const variants = [variant, { ...variant, id: 102, sku: 'P-8', size: 'ONE_SIZE', color_name: 'Default' }];
  get.mockResolvedValueOnce({ ...product, variants: [variant] }).mockResolvedValue({ ...product, variants });
  post.mockResolvedValue(variants);
  render(<ProductsPage />);
  fireEvent.click(screen.getByRole('button', { name: 'View Details' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Add Variants' }));
  fireEvent.click(screen.getByRole('button', { name: /Freesize/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Generate Variant Matrix' }));
  expect(await screen.findByText('P-8')).toBeInTheDocument();
}, 15000);
it('stages several images for a new product, uploads them in order and marks only the first as cover', async()=>{
  post.mockResolvedValue({id:7,name:'New product',price:10,currency:'USD',stock_quantity:0,reserved_quantity:0,sold_quantity:0,is_active:true,category:null,description:null,images:[],created_at:null,updated_at:null});
  upload.mockResolvedValue({id:'x',url:'https://images.example.test/x.png'});
  render(<ProductsPage/>);
  fireEvent.click(screen.getByRole('button',{name:'Create Product'}));
  fireEvent.change(screen.getByPlaceholderText('Enter product name'),{target:{value:'New product'}});
  fireEvent.change(screen.getByPlaceholderText('0.00'),{target:{value:'10'}});
  fireEvent.change(document.querySelector('input[type=file]')!,{target:{files:[new File(['1'],'a.png',{type:'image/png'}),new File(['2'],'b.png',{type:'image/png'})]}});
  await screen.findByAltText('Staged image 2');
  fireEvent.click(screen.getByRole('button',{name:'Move staged image 1 later'}));
  fireEvent.click(screen.getAllByRole('button',{name:'Create Product'}).at(-1)!);
  await waitFor(()=>expect(upload).toHaveBeenCalledTimes(2));
  expect(upload.mock.calls.map(c=>(c[1] as FormData).get('is_primary'))).toEqual(['true','false']);
  expect(upload.mock.calls.map(c=>((c[1] as FormData).get('file') as File).name)).toEqual(['b.png','a.png']);
});

it('keeps edits and the save action when switching product settings tabs', async () => {
  productState.products = [existingProduct];
  productState.total = 1;
  render(<ProductsPage />);
  fireEvent.click(screen.getByRole('button', { name: 'Edit Product' }));
  const name = await screen.findByLabelText('Product Name');
  fireEvent.change(name, { target: { value: 'Updated name' } });
  const chart = screen.getByRole('tab', { name: 'Size chart' });
  fireEvent.mouseDown(chart, { button: 0, ctrlKey: false });
  expect(chart).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByRole('button', { name: 'Update Product' })).toBeEnabled();
  fireEvent.mouseDown(screen.getByRole('tab', { name: 'Details' }), { button: 0, ctrlKey: false });
  expect(screen.getByLabelText('Product Name')).toHaveValue('Updated name');
});
