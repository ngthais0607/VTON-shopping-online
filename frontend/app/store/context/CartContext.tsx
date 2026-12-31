"use client";

import React, { createContext, useContext, useState, useEffect, useMemo, useRef } from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { swrFetcher } from "@/lib/swr-config";
import type { Product, CartItemV2, VariantLookupItem } from "@/lib/types";
import { getAvailableStock } from "@/lib/inventory";
import { resetCheckout } from "@/lib/checkout-attempt";

export interface CartItem {
  variantId: number;
  productId: number;
  quantity: number;
  variant?: VariantLookupItem;
  product: Product;
}

const MAX_LINES = 50;
const MAX_ORDER_AMOUNT = 9_999_999_999.99;
export const MAX_CART_QUANTITY = 99;

type CartIssue = { message: string; action: "wait" | "retry" | "edit" };

function getCartIssue(items: CartItem[], total: number, busy: boolean, failed: boolean): CartIssue | null {
  if (!items.length) return null;
  if (items.length > MAX_LINES) {
    return { message: "Check out up to 50 different items at a time.", action: "edit" };
  }
  if (busy) return { message: "Checking prices and availability…", action: "wait" };
  if (failed) return { message: "Unable to check prices and availability.", action: "retry" };
  const currencies = new Set<string>();
  for (const { product, productId, variant, quantity } of items) {
    if (!variant || variant.product_id !== productId || !variant.is_active) {
      return { message: `${product.name} is unavailable. Remove it from your bag.`, action: "edit" };
    }
    if (!Number.isFinite(variant.price) || variant.price < 0 || !variant.currency ||
        !Number.isInteger(variant.available_stock)) {
      return { message: "Unable to verify the price or stock of an item.", action: "retry" };
    }
    const limit = Math.min(MAX_CART_QUANTITY, variant.available_stock);
    if (quantity > limit) {
      return {
        message: limit > 0 ? `Reduce ${product.name} to ${limit} or fewer in your bag.` : `${product.name} is out of stock. Remove it from your bag.`,
        action: "edit",
      };
    }
    currencies.add(variant.currency);
  }
  if (currencies.size > 1) return { message: "Check out items in one currency at a time.", action: "edit" };
  if (total > MAX_ORDER_AMOUNT) return { message: "Order total exceeds the supported amount. Reduce quantities or split your order.", action: "edit" };
  return null;
}

interface CartContextType {
  isLoaded: boolean;
  cartIssue: CartIssue | null;
  refreshCart: () => Promise<unknown>;
  cartItems: CartItem[];
  addToCart: (
    productOrItem: Product | CartItemV2 | any,
    quantity?: number,
    variantId?: number,
    options?: { openBag?: boolean }
  ) => void;
  removeFromCart: (variantId: number) => void;
  updateQuantity: (variantId: number, quantity: number) => void;
  clearCart: (purchased?: readonly CartItemV2[]) => void;
  totalAmount: number;
  totalCount: number;
  isCartOpen: boolean;
  setIsCartOpen: (open: boolean) => void;
}

const CartContext = createContext<CartContextType | undefined>(undefined);

export const CART_STORAGE_KEY_V2 = "truelook_cart_v2";

function restoreCartV2(value: unknown): CartItemV2[] {
  if (!Array.isArray(value)) return [];
  const items: CartItemV2[] = [];
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const vId = (item as any).variantId;
    const pId = (item as any).productId;
    const qty = (item as any).quantity;

    if (
      Number.isInteger(vId) &&
      vId > 0 &&
      Number.isInteger(pId) &&
      pId > 0 &&
      Number.isInteger(qty) &&
      qty > 0
    ) {
      const existing = items.find((i) => i.variantId === vId);
      if (existing) {
        existing.quantity += qty;
      } else {
        items.push({ variantId: vId, productId: pId, quantity: qty });
      }
    }
  }
  return items;
}

function cachedStock(product: Product | undefined, variantId: number) {
  const snapshot = product?.variants?.length
    ? product.variants.find(item => item.id === variantId)
    : product;
  if (snapshot?.is_active === false) return 0;
  return snapshot && (snapshot.available_stock != null || snapshot.stock_quantity != null)
    ? getAvailableStock(snapshot)
    : MAX_CART_QUANTITY;
}

export function CartProvider({ children }: { children: React.ReactNode }) {
  const [rawItems, setRawItems] = useState<CartItemV2[]>([]);
  const syncedItems = useRef<CartItemV2[] | null>(null);
  const [productCache, setProductCache] = useState<Map<number, Product>>(new Map());
  const [isCartOpen, setIsCartOpen] = useState(false);
  const [isLoaded, setIsLoaded] = useState(false);

  // Load cart on mount: check truelook_cart_v2; clear and notify if legacy key exists
  useEffect(() => {
    try {
      if (typeof window !== "undefined" && localStorage.getItem("fastapi_store_cart")) {
        localStorage.removeItem("fastapi_store_cart");
        toast.info("Your saved cart has been refreshed for the new shopping experience.");
      }
      const savedV2 = localStorage.getItem(CART_STORAGE_KEY_V2);
      if (savedV2) {
        setRawItems(restoreCartV2(JSON.parse(savedV2)));
      }
    } catch (e) {
      console.error("Failed to load cart from localStorage", e);
    } finally {
      setIsLoaded(true);
    }

    const syncBag = (event: StorageEvent) => {
      if (event.key !== CART_STORAGE_KEY_V2 && event.key !== null) return;
      try {
        if (event.storageArea !== localStorage) return;
        // Read the current bag even if older storage events are still queued.
        const items = restoreCartV2(JSON.parse(localStorage.getItem(CART_STORAGE_KEY_V2) ?? "[]"));
        syncedItems.current = items;
        setRawItems(items);
      } catch (e) {
        console.error("Failed to sync cart from localStorage", e);
      }
    };
    window.addEventListener("storage", syncBag);
    return () => window.removeEventListener("storage", syncBag);
  }, []);

  // Save cart to localStorage on change
  useEffect(() => {
    if (isLoaded && rawItems !== syncedItems.current) {
      try {
        localStorage.setItem(CART_STORAGE_KEY_V2, JSON.stringify(rawItems));
        if (!rawItems.length) resetCheckout();
      } catch (e) {
        console.error("Failed to save cart to localStorage", e);
      }
    }
  }, [rawItems, isLoaded]);

  // SWR Live lookup for variant metadata (price, stock, sku, size, color)
  const variantIds = useMemo(
    () => rawItems.map((i) => i.variantId).filter((id) => Number.isInteger(id) && id > 0),
    [rawItems]
  );

  const lookupKey =
    variantIds.length > 0
      ? `/products/variants/lookup?ids=${variantIds.slice(0, MAX_LINES).join(",")}`
      : null;

  const { data: liveVariants, error: lookupError, isValidating, mutate: refreshCart } =
    useSWR<VariantLookupItem[]>(lookupKey, swrFetcher);

  const variantMap = useMemo(() => {
    const map = new Map<number, VariantLookupItem>();
    if (liveVariants && Array.isArray(liveVariants)) {
      for (const v of liveVariants) {
        map.set(v.id, v);
      }
    }
    return map;
  }, [liveVariants]);

  // Combine raw items with live metadata & fallback product cache
  const cartItems: CartItem[] = useMemo(() => {
    return rawItems.map((raw) => {
      const v = variantMap.get(raw.variantId);
      const cached = productCache.get(raw.productId);

      const price = v ? v.price : cached ? cached.price : 0;
      const name = v ? v.product_name : cached ? cached.name : "Product";
      const synthesizedProduct: Product = cached
        ? { ...cached, name, price, slug: v?.product_slug || cached.slug, currency: v?.currency ?? cached.currency }
        : {
            id: raw.productId,
            name,
            slug: v?.product_slug,
            price,
            currency: v?.currency ?? "VND",
            description: "",
            is_active: v ? v.is_active : true,
            stock_quantity: v?.stock_quantity ?? v?.available_stock ?? 0,
            reserved_quantity: v?.reserved_quantity ?? 0,
            sold_quantity: v?.sold_quantity ?? 0,
            created_at: null,
            updated_at: null,
            category: null,
            images: v?.image_url ? [{ id: "img-1", url: v.image_url }] : [],
            image_url: v?.image_url || undefined,
          };

      return {
        variantId: raw.variantId,
        productId: raw.productId,
        quantity: raw.quantity,
        variant: v,
        product: synthesizedProduct,
      };
    });
  }, [rawItems, variantMap, productCache]);

  const addToCart = (
    productOrItem: any,
    quantity: number = 1,
    explicitVariantId?: number,
    { openBag = true }: { openBag?: boolean } = {}
  ) => {
    if (!Number.isInteger(quantity) || quantity <= 0) return;

    let variantId = explicitVariantId;
    let productId = productOrItem?.id ?? productOrItem?.productId;

    if (typeof productOrItem === "object" && productOrItem !== null) {
      if (productOrItem.is_active === false) return; // ignore inactive

      if ("variantId" in productOrItem && productOrItem.variantId) {
        variantId = productOrItem.variantId;
        productId = productOrItem.productId;
      } else if (
        !variantId &&
        Array.isArray(productOrItem.variants) &&
        productOrItem.variants.length > 0
      ) {
        const activeVariants = productOrItem.variants.filter((v: any) => v.is_active !== false);
        if (activeVariants.length === 1) {
          variantId = activeVariants[0].id;
        } else if (activeVariants.length > 1) {
          // Multi-variant product: redirect to detail page if slug available
          if (typeof window !== "undefined" && productOrItem.slug) {
            window.location.href = `/store/products/${productOrItem.slug}`;
            return;
          }
        }
      }
    }

    if (!variantId || !productId) return;

    // Cache product object if passed
    if (productOrItem && typeof productOrItem === "object" && "name" in productOrItem) {
      setProductCache((prev) => new Map(prev).set(productId, productOrItem));
      if (
        (!productOrItem.variants || productOrItem.variants.length === 0) &&
        productOrItem.stock_quantity !== undefined &&
        getAvailableStock(productOrItem) <= 0
      ) {
        return;
      }
    }

    setRawItems((prev) => {
      const existingIndex = prev.findIndex((i) => i.variantId === variantId);
      const v = variantMap.get(variantId!);
      const cached =
        productOrItem && typeof productOrItem === "object" && "name" in productOrItem
          ? productOrItem
          : productCache.get(productId);

      let maxStock = v?.available_stock ?? cachedStock(cached, variantId!);

      if (maxStock <= 0 || v?.is_active === false) return prev;
      maxStock = Math.min(maxStock, MAX_CART_QUANTITY);
      if (existingIndex > -1) {
        const updated = [...prev];
        const newQty = Math.min(updated[existingIndex].quantity + quantity, maxStock);
        updated[existingIndex] = { ...updated[existingIndex], quantity: newQty };
        return updated;
      }

      const initialQty = Math.min(quantity, maxStock);
      return [...prev, { variantId: variantId!, productId, quantity: initialQty }];
    });

    if (openBag) setIsCartOpen(true);
  };

  const removeFromCart = (variantId: number) => {
    setRawItems((prev) => prev.filter((item) => item.variantId !== variantId));
  };

  const updateQuantity = (variantId: number, quantity: number) => {
    if (!Number.isInteger(quantity)) return;
    if (quantity <= 0) {
      removeFromCart(variantId);
      return;
    }
    setRawItems((prev) =>
      prev.map((item) => {
        if (item.variantId === variantId) {
          const v = variantMap.get(item.variantId);
          const cached = productCache.get(item.productId);
          const maxStock = v?.available_stock ?? cachedStock(cached, item.variantId);
          if (maxStock <= 0) return item;
          return { ...item, quantity: Math.min(quantity, maxStock, MAX_CART_QUANTITY) };
        }
        return item;
      })
    );
  };

  const clearCart = (purchased?: readonly CartItemV2[]) => {
    if (!purchased) {
      setRawItems([]);
      return;
    }
    // Checkout may finish after the shopper has added items in this or another tab.
    const purchasedQty = new Map(purchased.map(item => [item.variantId, item.quantity]));
    setRawItems(items => items.flatMap(item => {
      const quantity = item.quantity - (purchasedQty.get(item.variantId) ?? 0);
      return quantity > 0 ? [{ ...item, quantity }] : [];
    }));
  };

  const totalAmount = useMemo(() => {
    // API prices have two decimal places. Sum in minor units before rounding to whole dong.
    return cartItems.reduce((sum, item) => {
      const price = item.variant?.price ?? item.product?.price ?? 0;
      return sum + Math.round(price * 100) * item.quantity;
    }, 0) / 100;
  }, [cartItems]);
  const cartIssue = getCartIssue(cartItems, totalAmount, isValidating || (!liveVariants && !lookupError), !!lookupError);

  const totalCount = useMemo(() => {
    return cartItems.reduce((sum, item) => sum + item.quantity, 0);
  }, [cartItems]);

  return (
    <CartContext.Provider
      value={{
        isLoaded,
        cartIssue,
        refreshCart,
        cartItems,
        addToCart,
        removeFromCart,
        updateQuantity,
        clearCart,
        totalAmount,
        totalCount,
        isCartOpen,
        setIsCartOpen,
      }}
    >
      {children}
    </CartContext.Provider>
  );
}

export function useCart() {
  const context = useContext(CartContext);
  if (!context) {
    throw new Error("useCart must be used within a CartProvider");
  }
  return context;
}
