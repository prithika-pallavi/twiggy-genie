import { useCallback, useEffect, useRef, useState } from "react";
import { api, sendToGenie } from "./api";
import type { Message, Order, Status } from "./types";

export interface ChatState {
  messages: Message[];
  busy: boolean;
  loaded: boolean;
  send: (text: string) => Promise<void>;
  startOver: () => void;
  lastReply: Message | undefined;
}

const NEWS: Partial<Record<Status, (o: Order) => string>> = {
  ACCEPTED: (o) => `${o.restaurant_name} accepted your order.`,
  PREPARING: (o) => `${o.restaurant_name} is cooking your food.`,
  OUT_FOR_DELIVERY: (o) => `Your food from ${o.restaurant_name} is on its way.`,
  DELIVERED: (o) => `Your food from ${o.restaurant_name} has arrived. Enjoy.`,
};

export function useChat(orders: Order[]): ChatState {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const chatId = useRef<string | null>(null);

  // Bring back the last conversation after a page reload.
  useEffect(() => {
    api<{ chat_id: string | null; messages: Message[] }>("/api/chat/latest")
      .then((latest) => {
        chatId.current = latest.chat_id;
        setMessages((now) => (now.length ? now : latest.messages));
      })
      .catch(() => undefined)
      .finally(() => setLoaded(true));
  }, []);

  // Post order news into the chat the moment the server sends it.
  const known = useRef<Record<string, Status>>({});
  useEffect(() => {
    for (const order of orders) {
      const before = known.current[order.order_id];
      known.current[order.order_id] = order.status;
      const news = NEWS[order.status];
      if (before && before !== order.status && news) {
        const id = `${order.order_id}-${order.status}`;
        setMessages((now) => (now.some((m) => m.id === id) ? now : [...now, { id, role: "update", text: news(order) }]));
      }
    }
  }, [orders]);

  const send = useCallback(
    async (text: string) => {
      const said = text.trim();
      if (!said || busy) return;
      const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      setBusy(true);
      setMessages((now) => [
        ...now,
        { id: `${id}-user`, role: "user", text: said },
        { id, role: "genie", text: "", cards: [], chips: [], trace: [], busy: true },
      ]);
      const change = (edit: (m: Message) => Message) => setMessages((now) => now.map((m) => (m.id === id ? edit(m) : m)));
      try {
        await sendToGenie(said.slice(0, 500), chatId.current, {
          onStart: (chat) => (chatId.current = chat),
          onStep: (step) => change((m) => ({ ...m, trace: [...(m.trace ?? []).filter((s) => s.id !== step.id), step] })),
          onText: (delta) => change((m) => ({ ...m, text: m.text + delta })),
          onCard: (card) => change((m) => ({ ...m, cards: [...(m.cards ?? []), card] })),
          onChips: (chips) => change((m) => ({ ...m, chips })),
          onDone: (stats) => change((m) => ({ ...m, stats })),
        });
      } catch (error) {
        change((m) => ({ ...m, text: (error as Error).message, chips: [said] }));
      } finally {
        change((m) => ({ ...m, busy: false }));
        setBusy(false);
      }
    },
    [busy],
  );

  const startOver = useCallback(() => {
    chatId.current = null;
    setMessages([]);
  }, []);

  return { messages, busy, loaded, send, startOver, lastReply: messages.findLast((m) => m.role === "genie") };
}
