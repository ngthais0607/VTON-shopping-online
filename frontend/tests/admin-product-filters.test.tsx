import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { expect, it, vi } from "vitest";
import ProductsPage from "../app/products/page";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api", () => ({ apiGet: get }));
vi.mock("@/components/header", () => ({ Header: () => null }));
vi.mock("@/hooks/use-categories", () => ({ useCategoryOptions: () => ({ categories: [] }) }));

it("sends the catalog API values for each admin stock and sort choice", async () => {
  get.mockResolvedValue({ items: [], total: 0, limit: 10, offset: 0 });
  // Radix scrolls the focused option into view when opening a list in a browser.
  const original = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = vi.fn();
  try {
    render(<SWRConfig value={{ provider: () => new Map() }}><ProductsPage /></SWRConfig>);
    const choose = async (label: string, option: string, param: string) => {
      fireEvent.keyDown(screen.getByRole("combobox", { name: label }), { key: "Enter" });
      fireEvent.click(await screen.findByRole("option", { name: option }));
      await waitFor(() => expect(get.mock.calls.at(-1)?.[0]).toContain(param));
    };
    await choose("Filter by stock", "In Stock", "stock_status=in_stock");
    await choose("Filter by stock", "Low Stock", "stock_status=low_stock");
    await choose("Filter by stock", "Out of Stock", "stock_status=out_of_stock");
    await choose("Sort products", "Price: Low to High", "sort=price_asc");
    await choose("Sort products", "Price: High to Low", "sort=price_desc");
    await choose("Sort products", "Stock: Low to High", "sort=stock_asc");
    await choose("Sort products", "Stock: High to Low", "sort=stock_desc");
    await choose("Sort products", "Most Sold", "sort=sold_desc");
  } finally {
    Element.prototype.scrollIntoView = original;
  }
}, 15000);
