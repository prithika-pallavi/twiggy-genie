import { useCallback, useEffect, useState } from "react";
import { Minus, Plus } from "lucide-react";
import { api, rupees } from "../api";
import { DishRow } from "../parts/DishRow";
import { AllergyField, DietField } from "../parts/Fields";
import type { GroupView, Member } from "../types";
import { needs } from "./GroupPage";

// The key proves this browser belongs to this friend. Losing it only means joining again.
const remember = (code: string, key?: string) => {
  try {
    if (key) localStorage.setItem(`twiggy-group-${code}`, key);
    return localStorage.getItem(`twiggy-group-${code}`) ?? "";
  } catch {
    return key ?? "";
  }
};

export function JoinGroupPage({ code }: { code: string }) {
  const [key, setKey] = useState(() => remember(code));
  const [group, setGroup] = useState<GroupView | null>(null);
  const [problem, setProblem] = useState("");
  const [diet, setDiet] = useState("veg");
  const [allergens, setAllergens] = useState<string[]>([]);

  const load = useCallback(
    () => api<GroupView>(`/api/groups/${code}`, { headers: key ? { "X-Friend-Key": key } : {} }).then(setGroup, (e: Error) => setProblem(e.message)),
    [code, key],
  );
  useEffect(() => {
    void load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  const change = async (dishId: string, quantity: number) => {
    try {
      setGroup(await api<GroupView>(`/api/groups/${code}/items/${dishId}`, { method: "PUT", body: { quantity }, headers: { "X-Friend-Key": key } }));
      setProblem("");
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const me = group?.me;
  const mine = (dishId: string) => group?.items.find((i) => i.dish_id === dishId && i.for_name === me?.name)?.quantity ?? 0;

  return (
    <main className="page">
      <p className="wordmark dark">Twiggy Genie</p>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      {group && !me && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const name = String(new FormData(e.currentTarget).get("name"));
            try {
              const joined = await api<{ member: Member; key: string }>(`/api/groups/${code}/join`, { body: { name, diet, allergens } });
              setKey(remember(code, joined.key) || joined.key);
              setProblem("");
            } catch (error) {
              setProblem((error as Error).message);
            }
          }}
        >
          <h1>
            {group.host_name} is ordering from {group.restaurant.name}
          </h1>
          <p className="lead">Add your food to the same order. Tell us what you can't have and we'll keep it away from you.</p>
          <label className="field">
            <span>Your name</span>
            <input name="name" maxLength={40} required autoFocus />
          </label>
          <DietField value={diet} onChange={setDiet} />
          <AllergyField value={allergens} onChange={setAllergens} />
          <button className="button" disabled={!group.is_open}>
            {group.is_open ? "Join the order" : "This order is closed"}
          </button>
        </form>
      )}
      {group && me && (
        <>
          <h1>Pick your food, {me.name}</h1>
          <p className="lead">
            {group.is_open
              ? `Checked for you: ${needs(me).toLowerCase()}. ${group.host_name} places the order when everyone is done.`
              : `${group.host_name} has closed this order, so it can't be changed any more.`}
          </p>
          <ul className="menu-card">
            {group.dishes.map((dish) => (
              <DishRow
                key={dish.dish_id}
                dish={dish}
                showPlace={false}
                action={
                  dish.safe_for_user &&
                  group.is_open && (
                    <span className="stepper">
                      <button onClick={() => change(dish.dish_id, mine(dish.dish_id) - 1)} disabled={!mine(dish.dish_id)} aria-label={`One less ${dish.name}`}>
                        <Minus size={14} />
                      </button>
                      <output>{mine(dish.dish_id)}</output>
                      <button onClick={() => change(dish.dish_id, mine(dish.dish_id) + 1)} aria-label={`One more ${dish.name}`}>
                        <Plus size={14} />
                      </button>
                    </span>
                  )
                }
              />
            ))}
          </ul>
          <p className="lead">
            Your share so far: {rupees(group.items.filter((i) => i.for_name === me.name).reduce((sum, i) => sum + i.line_total, 0))}
          </p>
        </>
      )}
    </main>
  );
}
