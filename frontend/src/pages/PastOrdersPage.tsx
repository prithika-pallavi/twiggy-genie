import { useEffect, useState } from "react";
import { api } from "../api";
import { Tracker } from "../parts/Tracker";
import type { Order } from "../types";
import type { Live } from "../useLive";

export function PastOrdersPage({ live, onAgain }: { live: Live; onAgain: (text: string) => void }) {
  const [orders, setOrders] = useState<Order[] | null>(null);
  // Load again whenever a live order changes status.
  const pulse = live.orders.map((o) => o.order_id + o.status).join();
  useEffect(() => {
    api<Order[]>("/api/orders").then(setOrders, () => setOrders([]));
  }, [pulse]);

  return (
    <main className="page wide">
      <h1>Past orders</h1>
      {orders?.length === 0 && <p className="lead">No orders yet. The first one you place will be pinned here.</p>}
      <div className="spike">
        {orders?.map((order) => (
          <div key={order.order_id}>
            <Tracker
              order={order}
              onCancel={async () => {
                await api(`/api/orders/${order.order_id}/cancel`, { method: "POST" }).catch(() => undefined);
                setOrders(await api<Order[]>("/api/orders"));
              }}
            />
            <p className="under-bill">
              <time dateTime={order.placed_at}>{new Date(order.placed_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</time>
              <button className="text-button" onClick={() => onAgain(`${order.items.map((i) => `${i.quantity} ${i.name.replace(/[()]/g, "")}`).join(" and ")} from ${order.restaurant_name}`)}>
                Order this again
              </button>
            </p>
          </div>
        ))}
      </div>
    </main>
  );
}
