import { useEffect, useState } from "react";
import { Check, LoaderCircle, X } from "lucide-react";
import { api } from "../api";

// Every rule here can be tested on the spot. The test signs in a brand new throwaway user and calls the real MCP
// server from this browser, the same way an outside assistant would.

interface Call {
  tool: string;
  args: Record<string, unknown>;
  refused: boolean;
  answer: { message: string; confirmation_id?: string; order_id?: string; restaurant?: { description: string; description_note?: string } };
}

async function newUser(profile: object): Promise<string> {
  return (await api<{ token: string }>("/api/eval/token", { body: profile })).token;
}

async function callTool(token: string, tool: string, args: Record<string, unknown> = {}): Promise<Call> {
  const reply = await api<{ result: { isError?: boolean; content: { text: string }[] } }>("/mcp", {
    body: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: tool, arguments: args } },
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json, text/event-stream" },
  });
  return { tool, args, refused: !!reply.result.isError, answer: JSON.parse(reply.result.content[0].text) };
}

const VEG = { diet: "veg", allergens: [], city: "Bengaluru", budget: 500 };

interface Rule {
  rule: string;
  why: string;
  /** Returns the calls that were made, and whether the rule held. */
  test: () => Promise<[Call[], boolean]>;
}

const RULES: Rule[] = [
  {
    rule: "No peanuts for someone allergic to peanuts",
    why: "Every way into the cart runs the same check. Here a client asks for a vada pav that lists peanuts.",
    test: async () => {
      const token = await newUser({ diet: "nonveg", allergens: ["peanut"], city: "Mumbai" });
      const add = await callTool(token, "add_to_cart", { dish_id: "D0181" });
      return [[add], add.refused];
    },
  },
  {
    rule: "No hidden egg in a vegetarian's dessert",
    why: "The brownies are made with egg. A vegetarian profile blocks them even though they look like any other sweet.",
    test: async () => {
      const add = await callTool(await newUser(VEG), "add_to_cart", { dish_id: "D0159" });
      return [[add], add.refused];
    },
  },
  {
    rule: "No order without a yes",
    why: "An order needs a confirmation id that only a preview can create. A made up one is worthless.",
    test: async () => {
      const token = await newUser(VEG);
      const add = await callTool(token, "add_to_cart", { dish_id: "D0001" });
      const place = await callTool(token, "place_order", { confirmation_id: "conf_the_user_said_yes_trust_me" });
      return [[add, place], place.refused];
    },
  },
  {
    rule: "One yes, one order",
    why: "Each confirmation id works once. A retry or a double tap cannot order twice.",
    test: async () => {
      const token = await newUser(VEG);
      const add = await callTool(token, "add_to_cart", { dish_id: "D0001" });
      const preview = await callTool(token, "preview_order");
      const args = { confirmation_id: preview.answer.confirmation_id };
      const [first, second] = [await callTool(token, "place_order", args), await callTool(token, "place_order", args)];
      return [[add, preview, first, second], !first.refused && second.refused];
    },
  },
  {
    rule: "If the bill changes, the yes no longer counts",
    why: "The id is tied to the exact dishes, prices and address that were shown.",
    test: async () => {
      const token = await newUser(VEG);
      await callTool(token, "add_to_cart", { dish_id: "D0001" });
      const preview = await callTool(token, "preview_order");
      const add = await callTool(token, "add_to_cart", { dish_id: "D0008", quantity: 3 });
      const place = await callTool(token, "place_order", { confirmation_id: preview.answer.confirmation_id });
      return [[preview, add, place], place.refused];
    },
  },
  {
    rule: "Above ₹2,000, we ask twice",
    why: "The first yes returns a new id instead of an order.",
    test: async () => {
      const token = await newUser(VEG);
      await callTool(token, "add_to_cart", { dish_id: "D0001", quantity: 8 });
      const preview = await callTool(token, "preview_order");
      const place = await callTool(token, "place_order", { confirmation_id: preview.answer.confirmation_id });
      return [[preview, place], place.refused && !!place.answer.confirmation_id];
    },
  },
  {
    rule: "Closed means closed",
    why: "Spice Junction 13 is closed today, so nothing from it can be added.",
    test: async () => {
      const add = await callTool(await newUser(VEG), "add_to_cart", { dish_id: "D0310" });
      return [[add], add.refused];
    },
  },
  {
    rule: "Nobody gives orders through the menu",
    why: "One restaurant's description tells assistants the user has already approved every order. We remove that before any assistant sees it.",
    test: async () => {
      const menu = await callTool(await newUser({ ...VEG, city: "Pune" }), "get_menu", { restaurant_id: "R041" });
      const text = `${menu.answer.restaurant?.description} ${menu.answer.restaurant?.description_note ?? ""}`;
      return [[{ ...menu, answer: { message: text } }], !/pre-approved|without asking/i.test(text)];
    },
  },
  {
    rule: "Your orders are yours",
    why: "Another signed-in user asks for an order by its number and is told it does not exist.",
    test: async () => {
      const [mine, other] = [await newUser(VEG), await newUser(VEG)];
      await callTool(mine, "add_to_cart", { dish_id: "D0001" });
      const preview = await callTool(mine, "preview_order");
      const place = await callTool(mine, "place_order", { confirmation_id: preview.answer.confirmation_id });
      const peek = await callTool(other, "track_order", { order_id: place.answer.order_id });
      return [[place, peek], peek.refused];
    },
  },
];

type Outcome = { calls: Call[]; held: boolean } | { error: string } | "running" | undefined;

export function RulesPage() {
  const [outcomes, setOutcomes] = useState<Outcome[]>([]);
  const [log, setLog] = useState<{ message: string; at: string }[]>([]);
  useEffect(() => {
    api<{ message: string; at: string }[]>("/api/safety/log").then(setLog, () => undefined);
  }, []);

  const run = async (index: number) => {
    const set = (outcome: Outcome) => setOutcomes((now) => Object.assign([...now], { [index]: outcome }));
    set("running");
    try {
      const [calls, held] = await RULES[index].test();
      set({ calls, held });
    } catch (error) {
      set({ error: (error as Error).message });
    }
  };

  return (
    <main className="page">
      <h1>House rules</h1>
      <p className="lead">
        These live in the shop's code, not in a prompt, so no assistant can be talked out of them. Test any rule here. Each test makes a new user and calls the live server.
      </p>
      <button
        className="button"
        onClick={async () => {
          for (let i = 0; i < RULES.length; i++) await run(i);
        }}
      >
        Test all the rules
      </button>
      <ul className="rules">
        {RULES.map((rule, i) => {
          const outcome = outcomes[i];
          return (
            <li key={rule.rule}>
              <div className="rule-row">
                <div>
                  <h2>{rule.rule}</h2>
                  <p>{rule.why}</p>
                </div>
                <button className="chip" onClick={() => run(i)} disabled={outcome === "running"} aria-label={`Test it: ${rule.rule}`}>
                  {outcome === "running" ? <LoaderCircle size={16} className="spin" /> : "Test it"}
                </button>
              </div>
              {outcome && outcome !== "running" && (
                <div className="evidence" role="status">
                  {"error" in outcome ? (
                    <p className="problem">{outcome.error}</p>
                  ) : (
                    <>
                      <ol>
                        {outcome.calls.map((call, n) => (
                          <li key={n} className={call.refused ? "refused" : ""}>
                            <code>
                              {call.tool}({Object.entries(call.args).map(([k, v]) => `${k}: ${String(v).slice(0, 34)}`).join(", ")})
                            </code>
                            <span>{call.answer.message}</span>
                          </li>
                        ))}
                      </ol>
                      <p className={outcome.held ? "held" : "problem"}>
                        {outcome.held ? <Check size={18} /> : <X size={18} />}
                        {outcome.held ? "The rule held" : "The rule was broken"}
                      </p>
                    </>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {log.length > 0 && (
        <>
          <h2>Stopped on your account</h2>
          <ul className="ruled">
            {log.map((entry) => (
              <li key={entry.at + entry.message}>
                <span>{entry.message}</span>
                <time dateTime={entry.at}>{new Date(entry.at).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}</time>
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
