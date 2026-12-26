import { useEffect, useState } from "react";
import { api } from "./api";
import type { Cart, Order } from "./types";

export interface Live {
  cart: Cart;
  setCart: (cart: Cart) => void;
  orders: Order[];
}

export const EMPTY_CART: Cart = { items: [], item_count: 0, total: 0, warnings: [] };

/** Listens to the server. The cart and order status arrive by themselves, whoever changed them. */
export function useLive(): Live {
  const [cart, setCart] = useState<Cart>(EMPTY_CART);
  const [orders, setOrders] = useState<Order[]>([]);

  useEffect(() => {
    let source: EventSource;
    let retry = 0;
    const open = () => {
      source = new EventSource("/api/orders/live");
      source.addEventListener("cart", (e) => setCart(JSON.parse((e as MessageEvent).data)));
      source.addEventListener("orders", (e) => setOrders(JSON.parse((e as MessageEvent).data)));
      source.onerror = () => {
        // A short break heals by itself. If the server refused, the browser gives up, so ask why and try again later.
        if (source.readyState !== EventSource.CLOSED) return;
        api("/api/me").catch(() => undefined);
        retry = window.setTimeout(open, 5000);
      };
    };
    open();
    return () => {
      clearTimeout(retry);
      source.close();
    };
  }, []);

  return { cart, setCart, orders };
}
