import { fireEvent,render,screen,waitFor } from "@testing-library/react";
import { describe,expect,it,vi } from "vitest";

import { VariantMatrixGenerator } from "@/components/admin/variant-matrix-generator";
import { VariantStockDialog } from "@/components/admin/variant-stock-dialog";
import type { ProductVariant } from "@/lib/types";

describe("VariantMatrixGenerator", () => {
  it("renders clothing size presets without shoe sizes", () => {
    const handleGenerate = vi.fn();
    render(<VariantMatrixGenerator onGenerate={handleGenerate} />);

    expect(screen.getByText("Create Variants in Bulk (Variant Matrix)")).toBeInTheDocument();
    expect(screen.getByText("Apparel (XS - XXL)")).toBeInTheDocument();
    expect(screen.queryByText("Footwear (36 - 45)")).not.toBeInTheDocument();
    expect(screen.getByText("Freesize (ONE_SIZE)")).toBeInTheDocument();
  });

  it("selects apparel preset and generates combinations", () => {
    const handleGenerate = vi.fn();
    render(<VariantMatrixGenerator onGenerate={handleGenerate} />);

    // Click Apparel preset button
    const apparelBtn = screen.getByRole("button", { name: /Apparel \(XS - XXL\)/i });
    fireEvent.click(apparelBtn);

    // Verify sizes are selected
    expect(screen.getByText("S")).toBeInTheDocument();
    expect(screen.getByText("M")).toBeInTheDocument();
    expect(screen.getByText("L")).toBeInTheDocument();

    // Add a color
    const colorNameInput = screen.getByPlaceholderText(/Custom color name/i);
    fireEvent.change(colorNameInput, { target: { value: "Đen" } });
    const addColorBtn = screen.getByRole("button", { name: /Add Color/i });
    fireEvent.click(addColorBtn);

    // Click Generate button
    const generateBtn = screen.getByRole("button", { name: /Generate Variant Matrix/i });
    fireEvent.click(generateBtn);

    expect(handleGenerate).toHaveBeenCalledTimes(1);
    const payload = handleGenerate.mock.calls[0][0];
    expect(payload.sizes).toContain("M");
    expect(payload.colors.some((c: any) => c.name === "Đen")).toBe(true);
    // The API expands a full matrix itself, so no explicit rows (capped at 200) are sent.
    expect(payload.variants).toEqual([]);
  });

  it("sends explicit rows when no colour is chosen", () => {
    const handleGenerate = vi.fn();
    render(<VariantMatrixGenerator onGenerate={handleGenerate} />);
    fireEvent.click(screen.getByRole("button", { name: /Apparel \(XS - XXL\)/i }));
    fireEvent.click(screen.getByRole("button", { name: /Generate Variant Matrix/i }));
    const payload = handleGenerate.mock.calls[0][0];
    expect(payload.colors).toEqual([]);
    // The API rejects partial size/color matrices, even alongside explicit rows.
    expect(payload.sizes).toEqual([]);
    expect(payload.variants.map((row: { size: string }) => row.size)).toEqual(["XS", "S", "M", "L", "XL", "XXL"]);
    // The name the API itself gives a variant without a colour.
    expect(new Set(payload.variants.map((row: { color_name: string }) => row.color_name))).toEqual(new Set(["Default"]));
  });
});

describe("VariantStockDialog", () => {
  const mockVariant: ProductVariant = {
    id: 101,
    product_id: 1,
    sku: "TL-AO-DEN-M",
    size: "M",
    color_name: "Đen",
    color_hex: "#000000",
    price: 250000,
    stock_quantity: 10,
    reserved_quantity: 2,
    sold_quantity: 1,
    available_stock: 7,
    is_active: true,
  };

  function openDialog(onSubmit: () => void | Promise<void> = vi.fn()) {
    render(<VariantStockDialog variant={mockVariant} isOpen onClose={vi.fn()} onSubmit={onSubmit} />);
  }
  const confirm = () => fireEvent.click(screen.getByRole("button", { name: /Confirm Adjustment/i }));
  const type = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

  it("shows the variant and records a delivery as units added", async () => {
    const onSubmit = vi.fn();
    openDialog(onSubmit);
    expect(screen.getByText(/TL-AO-DEN-M/)).toBeInTheDocument();
    expect(screen.getByText("10 in total, with 2 reserved and 1 already sold.")).toBeInTheDocument();

    type(/Units to add or remove/i, "10");
    expect(screen.getByText("Available to sell afterwards: 17")).toBeInTheDocument();
    confirm();
    expect(onSubmit).not.toHaveBeenCalled(); // no reason yet

    type(/Adjustment reason/i, "Nhập thêm hàng từ kho tổng");
    confirm();
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ delta: 10, reason: "Nhập thêm hàng từ kho tổng" }));
  });

  it("records a shelf count as a count, so sold units are not subtracted again", async () => {
    const onSubmit = vi.fn();
    openDialog(onSubmit);
    fireEvent.click(screen.getByRole("radio", { name: /Shelf count/i }));
    expect(screen.getByText(/including units set aside for orders that have not been shipped/i)).toBeInTheDocument();

    type(/Units counted/i, "6");
    type(/Adjustment reason/i, "Kiểm kho");
    confirm();
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ counted_quantity: 6, reason: "Kiểm kho" }));
  });

  it("refuses to remove units that are reserved or sold", () => {
    const onSubmit = vi.fn();
    openDialog(onSubmit);
    type(/Units to add or remove/i, "-8");
    type(/Adjustment reason/i, "Hàng hỏng");
    confirm();
    expect(screen.getByRole("alert")).toHaveTextContent("You can remove at most 7 units");
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it.each(["0", "1.5"])("refuses %s as a change", (value) => {
    const onSubmit = vi.fn();
    openDialog(onSubmit);
    type(/Units to add or remove/i, value);
    type(/Adjustment reason/i, "Nhập hàng");
    fireEvent.submit(screen.getByLabelText(/Adjustment reason/i).closest("form")!);
    expect(screen.getByRole("alert")).toHaveTextContent("whole number other than 0");
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("records a delivery once when the button is clicked twice", async () => {
    let finish = () => {};
    const onSubmit = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
    openDialog(onSubmit);
    type(/Units to add or remove/i, "10");
    type(/Adjustment reason/i, "Nhập hàng");
    confirm();
    fireEvent.submit(screen.getByLabelText(/Adjustment reason/i).closest("form")!);
    expect(onSubmit).toHaveBeenCalledTimes(1);

    finish();
    await waitFor(() => expect(screen.getByRole("button", { name: /Confirm Adjustment/i })).toBeEnabled());
  });
});
