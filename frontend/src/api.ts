import type { Card, Stats, Step } from "./types";

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

/** One function for every JSON call. Errors arrive as a sentence that can be shown to the user. */
export async function api<T>(path: string, options: { method?: string; body?: unknown; headers?: Record<string, string> } = {}): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(path, {
      method: options.method ?? (options.body === undefined ? "GET" : "POST"),
      headers: { ...(options.body === undefined ? {} : { "Content-Type": "application/json" }), ...options.headers },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError("OFFLINE", "Can't reach Twiggy. Check your connection and try again.", 0);
  }
  const data = await reply.json().catch(() => null);
  if (!reply.ok) throw failure(reply.status, data);
  return data as T;
}

/** Turns a refusal into an error with a sentence for the user. If the session is over, the app goes back to the door. */
function failure(status: number, data: { error?: { code: string; message: string } } | null): ApiError {
  if (data?.error?.code === "NOT_SIGNED_IN") window.dispatchEvent(new Event(SIGNED_OUT));
  return new ApiError(data?.error?.code ?? "ERROR", data?.error?.message ?? "Something went wrong. Try again.", status);
}

export const SIGNED_OUT = "twiggy:signed-out";

export interface ChatHandlers {
  onStart: (chatId: string) => void;
  onStep: (step: Step) => void;
  onText: (delta: string) => void;
  onCard: (card: Card) => void;
  onChips: (chips: string[]) => void;
  onDone: (stats: Stats) => void;
}

/** Sends a message to Genie and reads the stream of events as they arrive. */
export async function sendToGenie(message: string, chatId: string | null, on: ChatHandlers): Promise<void> {
  const reply = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, chat_id: chatId }),
  }).catch(() => null);
  if (!reply) throw new ApiError("OFFLINE", "Can't reach Twiggy. Check your connection and try again.", 0);
  if (!reply.ok || !reply.body) {
    throw failure(reply.status, await reply.json().catch(() => null));
  }

  const lost = new ApiError("OFFLINE", "The connection broke before I finished. Look at your bill, then ask me again.", 0);
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  let finished = false;
  for (;;) {
    const { done, value } = await reader.read().catch(() => {
      throw lost;
    });
    if (done && !finished) throw lost;
    if (done) return;
    waiting += value;
    const events = waiting.split("\n\n");
    waiting = events.pop() ?? "";
    for (const event of events) {
      const name = event.match(/^event: (.*)$/m)?.[1];
      const data = JSON.parse(event.match(/^data: (.*)$/m)?.[1] ?? "{}");
      if (name === "start") on.onStart(data.chat_id);
      else if (name === "tool") on.onStep(data);
      else if (name === "text") on.onText(data.delta);
      else if (name === "card") on.onCard(data.card);
      else if (name === "chips") on.onChips(data.chips);
      else if (name === "done") {
        finished = true;
        on.onDone(data.stats);
      }
      else if (name === "error") throw new ApiError("GENIE", data.message, 500);
    }
  }
}

export const rupees = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;

export const STATUS_WORDS: Record<string, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Cooking",
  OUT_FOR_DELIVERY: "On the way",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

export const DIET_WORDS: Record<string, string> = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Eats everything",
};

export const allergenWord = (a: string) => ({ tree_nut: "Tree nuts", peanut: "Peanuts" })[a] ?? a.charAt(0).toUpperCase() + a.slice(1).replace("_", " ");
