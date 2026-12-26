import { useCallback, useEffect, useState } from "react";
import { allergenWord, api, DIET_WORDS } from "../api";
import { Bill, BillLines, BillTotal } from "../parts/Bill";
import type { GroupView, Member, Profile, Restaurant } from "../types";
import type { Live } from "../useLive";
import { CopyBox } from "./ConnectPage";

export const needs = (m: Pick<Member, "diet" | "allergens">) =>
  [DIET_WORDS[m.diet], ...(m.allergens.length ? [`no ${m.allergens.map((a) => allergenWord(a).toLowerCase()).join(", no ")}`] : [])].join(", ");

export function GroupPage({ profile, live, onReview }: { profile: Profile; live: Live; onReview: () => void }) {
  const [group, setGroup] = useState<GroupView | null | undefined>(undefined);
  const [url, setUrl] = useState("");
  const [places, setPlaces] = useState<Restaurant[]>([]);
  const [problem, setProblem] = useState("");

  const load = useCallback(async () => {
    const mine = await api<{ group: GroupView | null; url?: string }>("/api/groups/mine");
    setGroup(mine.group);
    setUrl(mine.group ? `${location.origin}/g/${mine.group.code}` : "");
    if (!mine.group) setPlaces((await api<{ results: Restaurant[] }>("/api/restaurants?query=lunch&sort_by=rating&limit=20")).results);
  }, []);

  // The bill changes when a friend adds something, so that is also when to look for new friends.
  useEffect(() => {
    load().catch((e: Error) => setProblem(e.message));
    const timer = setInterval(() => load().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [load, live.cart]);

  const start = async (restaurantId: string) => {
    try {
      await api("/api/groups", { body: { restaurant_id: restaurantId } });
      setProblem("");
      await load();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  if (group === undefined) return <main className="page" aria-busy="true" />;
  return (
    <main className="page">
      <h1>Order with friends</h1>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      {!group ? (
        <>
          <p className="lead">Pick a restaurant and share the link. Each friend sets their own diet and allergies, and every dish is checked for the person who will eat it.</p>
          <h2>Where from?</h2>
          <ul className="ruled">
            {places.map((r) => (
              <li key={r.restaurant_id}>
                <span>
                  <strong>{r.name}</strong>
                  <small>
                    {r.cuisine}, rated {r.rating}, about {r.eta_minutes} min to {profile.address}
                  </small>
                </span>
                <button className="chip" onClick={() => start(r.restaurant_id)}>
                  Start here
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <>
          <p className="lead">Send this link to your friends. They don't need an account.</p>
          <CopyBox text={url} />
          <p>
            <a className="text-link" href={`https://wa.me/?text=${encodeURIComponent(`Add your food to our order from ${group.restaurant.name}: ${url}`)}`} target="_blank" rel="noreferrer">
              Share on WhatsApp
            </a>
          </p>
          <h2>{group.members.length ? "Who's in" : "Nobody has joined yet"}</h2>
          <ul className="ruled">
            {group.members.map((m) => (
              <li key={m.id}>
                <span>
                  <strong>{m.name}</strong>
                  <small>{needs(m)}</small>
                </span>
              </li>
            ))}
          </ul>
          <Bill title={group.restaurant.name} note="Everyone's food, one bill" className="group-bill">
            {live.cart.item_count ? <BillLines items={live.cart.items} /> : <p className="bill-empty">Dishes appear here as your friends add them.</p>}
            <BillTotal total={live.cart.total}>
              <button
                className="button wide"
                disabled={!live.cart.item_count}
                onClick={async () => {
                  await api("/api/groups/mine/close", { method: "POST" });
                  onReview();
                }}
              >
                Close the group and review
              </button>
            </BillTotal>
          </Bill>
        </>
      )}
    </main>
  );
}
