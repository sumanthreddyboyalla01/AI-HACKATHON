"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { ApiClientError, apiFetch } from "@/lib/client-api";
import type { CartViewResponse } from "@/lib/types";
import { useAuth } from "./AuthProvider";

interface CartContextValue {
  cart: CartViewResponse | null;
  loading: boolean;
  mutating: boolean;
  error: string | null;
  refreshCart: () => Promise<void>;
  addItem: (dishId: string, quantity?: number, replaceCart?: boolean) => Promise<boolean>;
  updateQty: (dishId: string, quantity: number) => Promise<boolean>;
  removeItem: (dishId: string) => Promise<boolean>;
  clearCart: () => Promise<boolean>;
  clearError: () => void;
  applyServerCart: (next: CartViewResponse) => void;
}

const CartContext = createContext<CartContextValue | null>(null);

export function CartProvider({ children }: { children: React.ReactNode }) {
  const { profile, markSessionExpired } = useAuth();
  const [cart, setCart] = useState<CartViewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleErr = useCallback(
    (err: unknown) => {
      if (err instanceof ApiClientError && err.status === 401) {
        markSessionExpired();
      }
      setError(err instanceof Error ? err.message : "Could not update cart.");
    },
    [markSessionExpired],
  );

  const refreshCart = useCallback(async () => {
    if (!profile) {
      setCart(null);
      return;
    }
    setLoading(true);
    try {
      const data = await apiFetch<CartViewResponse>("/api/bff/cart");
      setCart(data);
    } catch (err) {
      handleErr(err);
    } finally {
      setLoading(false);
    }
  }, [profile, handleErr]);

  useEffect(() => {
    void refreshCart();
  }, [refreshCart]);

  const mutate = useCallback(
    async (fn: () => Promise<CartViewResponse>): Promise<boolean> => {
      setMutating(true);
      setError(null);
      try {
        const next = await fn();
        setCart(next);
        return true;
      } catch (err) {
        handleErr(err);
        // Always restore authoritative server state on failed mutation
        await refreshCart();
        return false;
      } finally {
        setMutating(false);
      }
    },
    [handleErr, refreshCart],
  );

  const addItem = useCallback(
    (dishId: string, quantity = 1, replaceCart = false) =>
      mutate(() =>
        apiFetch<CartViewResponse>("/api/bff/cart/items", {
          method: "POST",
          body: JSON.stringify({ dish_id: dishId, quantity, replace_cart: replaceCart }),
        }),
      ),
    [mutate],
  );

  const updateQty = useCallback(
    (dishId: string, quantity: number) =>
      mutate(() =>
        apiFetch<CartViewResponse>(`/api/bff/cart/items/${encodeURIComponent(dishId)}`, {
          method: "PATCH",
          body: JSON.stringify({ quantity }),
        }),
      ),
    [mutate],
  );

  const removeItem = useCallback(
    (dishId: string) =>
      mutate(() =>
        apiFetch<CartViewResponse>(`/api/bff/cart/items/${encodeURIComponent(dishId)}`, {
          method: "DELETE",
        }),
      ),
    [mutate],
  );

  const clearCart = useCallback(
    () => mutate(() => apiFetch<CartViewResponse>("/api/bff/cart", { method: "DELETE" })),
    [mutate],
  );

  const applyServerCart = useCallback((next: CartViewResponse) => {
    setCart(next);
  }, []);

  return (
    <CartContext.Provider
      value={{
        cart,
        loading,
        mutating,
        error,
        refreshCart,
        addItem,
        updateQty,
        removeItem,
        clearCart,
        clearError: () => setError(null),
        applyServerCart,
      }}
    >
      {children}
    </CartContext.Provider>
  );
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used inside CartProvider");
  return ctx;
}
