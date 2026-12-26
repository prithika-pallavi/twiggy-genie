import { useCallback, useEffect, useRef, useState } from "react";
import { api, rupees } from "../api";
import { Bill, BillLines, BillTotal } from "../parts/Bill";
import { Composer } from "../parts/Composer";
import { DishRow } from "../parts/DishRow";
import { MessageView } from "../parts/MessageView";
import { Tracker } from "../parts/Tracker";
import type { Cart, Dish, Profile } from "../types";
import type { ChatState } from "../useChat";
import type { Live } from "../useLive";
import { useVoice } from "../useVoice";

export function OrderPage({ profile, chat, live }: { profile: Profile; chat: ChatState; live: Live }) {
  const { messages, busy, send } = chat;
  const voice = useVoice(send);
  const end = useRef<HTMLDivElement>(null);
  const [showBill, setShowBill] = useState(false);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  // Read each finished reply aloud, if the user asked for that.
  const reply = chat.lastReply;
  const spoken = useRef(reply?.id);
  useEffect(() => {
    if (reply && !reply.busy && reply.id !== spoken.current) {
      if (chat.loaded) voice.say(reply.text);
      spoken.current = reply.id;
    }
  }, [reply, voice, chat.loaded]);

  const change = useCallback(
    async (dishId: string, quantity: number) => {
      live.setCart(await api<Cart>(`/api/cart/items/${dishId}`, { method: "PUT", body: { quantity } }));
    },
    [live],
  );

  const { cart, orders } = live;
  const last = messages.at(-1);
  const waitingForYes = !busy && !!last?.cards?.some((c) => c.type === "preview") && cart.total > 0;

  return (
    <main className="order-page">
      <section className="talk" aria-label="Chat with Genie">
        {messages.length > 0 && <h1 className="sr-only">Order with Genie</h1>}
        <div className="scroll" aria-live="polite">
          {chat.loaded && messages.length === 0 && <Opening profile={profile} onSay={send} />}
          {messages.map((m, i) => (
            <MessageView key={m.id} message={m} isLast={i === messages.length - 1} busy={busy} liveOrders={orders} onSay={send} />
          ))}
          {messages.length > 0 && !busy && (
            <button className="text-button start-over" onClick={chat.startOver}>
              Start a new chat
            </button>
          )}
          <div ref={end} />
        </div>
        <Composer busy={busy} onSend={send} voice={voice} />
      </section>

      <button className="bill-tab" onClick={() => setShowBill(!showBill)} aria-expanded={showBill}>
        {cart.item_count ? `Your bill, ${cart.item_count} ${cart.item_count === 1 ? "item" : "items"}, ${rupees(cart.total)}` : orders.length ? "Track your order" : "Your bill is empty"}
      </button>

      <aside className={`counter ${showBill ? "open" : ""}`} aria-label="Your bill">
        <Bill title={cart.restaurant_name ?? "Your bill"} note={cart.item_count ? `About ${cart.eta_minutes} minutes to ${profile.address}` : undefined}>
          {cart.item_count ? (
            <>
              <BillLines items={cart.items} onChange={change} />
              <BillTotal total={cart.total}>
                {cart.warnings.map((w) => (
                  <p key={w} className="bill-warning">
                    {w}
                  </p>
                ))}
                <button
                  className="button wide"
                  disabled={busy}
                  onClick={() => {
                    setShowBill(false);
                    void send(waitingForYes ? "Yes, order it" : "Order it");
                  }}
                >
                  {waitingForYes ? `Yes, order for ${rupees(cart.total)}` : "Review and order"}
                </button>
                <button className="text-button" onClick={async () => live.setCart(await api<Cart>("/api/cart", { method: "DELETE" }))}>
                  Empty the bill
                </button>
              </BillTotal>
            </>
          ) : (
            <p className="bill-empty">Nothing on it yet. Ask Genie for a dish and it gets written here.</p>
          )}
        </Bill>
        {orders.map((order) => (
          <Tracker key={order.order_id} order={order} compact onCancel={() => void send(`Cancel order ${order.order_id}`)} />
        ))}
      </aside>
    </main>
  );
}

function Opening({ profile, onSay }: { profile: Profile; onSay: (text: string) => void }) {
  const [ideas, setIdeas] = useState<{ reason: string; dishes: Dish[] } | null>(null);
  const [usual, setUsual] = useState<{ name: string; restaurant_name: string } | null>(null);
  useEffect(() => {
    api<{ reason: string; dishes: Dish[] }>("/api/suggestions").then(setIdeas, () => undefined);
    api<{ usuals: { name: string; restaurant_name: string; can_order_now: boolean }[] }>("/api/orders/usuals").then(
      (past) => setUsual(past.usuals.find((u) => u.can_order_now) ?? null),
      () => undefined,
    );
  }, []);

  return (
    <div className="opening">
      <h1>What are you hungry for{profile.name ? `, ${profile.name}` : ""}?</h1>
      <p>Ask the way you'd ask a waiter. Say how much, how soon and how spicy, in English or Hinglish.</p>
      <div className="chips">
        {usual && (
          <button className="chip main" onClick={() => onSay("The usual")}>
            Your usual {usual.name} from {usual.restaurant_name}
          </button>
        )}
        <button className="chip" onClick={() => onSay("Something spicy under ₹300 in 30 minutes")}>
          Something spicy under ₹300 in 30 minutes
        </button>
        <button className="chip" onClick={() => onSay("Kuch halka khana hai")}>
          Kuch halka khana hai
        </button>
        <button className="chip" onClick={() => onSay("Show me something sweet")}>
          Show me something sweet
        </button>
      </div>
      {ideas && ideas.dishes.length > 0 && (
        <section className="ideas">
          <h2>
            {ideas.reason} in {profile.city}
          </h2>
          <ul className="menu-card">
            {ideas.dishes.map((dish) => (
              <DishRow
                key={dish.dish_id}
                dish={dish}
                action={
                  <button className="pick" onClick={() => onSay(`${dish.name.replace(/[()]/g, "")} from ${dish.restaurant_name}`)} aria-label={`Order ${dish.name}`}>
                    Choose
                  </button>
                }
              />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
