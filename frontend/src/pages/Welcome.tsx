import { useState } from "react";
import { api } from "../api";
import { Bill, BillLines, BillTotal } from "../parts/Bill";
import { AllergyField, DietField, PlaceField } from "../parts/Fields";
import type { Profile } from "../types";

const GUESTS = [
  { who: "veg", name: "Asha", about: "Vegetarian, no peanuts, in Bengaluru" },
  { who: "nonveg", name: "Kabir", about: "Eats everything except shellfish, in Chennai" },
  { who: "jain", name: "Rhea", about: "Jain, no gluten, in Mumbai" },
];

export function Welcome({ onSignedIn }: { onSignedIn: (profile: Profile) => void }) {
  const [mode, setMode] = useState<"guest" | "signup" | "login">("guest");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  const enter = async (path: string, body: unknown) => {
    setBusy(true);
    setProblem("");
    try {
      onSignedIn(await api<Profile>(path, { body }));
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="welcome">
      <header className="welcome-wall">
        <p className="wordmark">Twiggy Genie</p>
        <div className="sample" aria-hidden="true">
          <p className="said">something spicy under ₹300 that arrives in 30 minutes, no peanuts</p>
          <Bill title="Sweet Corner 85" note="About 20 minutes" stamp="Your call">
            <BillLines items={[{ dish_id: "D2114", name: "Mysore Masala Dosa (Regular)", quantity: 1, line_total: 272 }]} />
            <BillTotal total={272}>
              <p className="bill-note">Vegetarian. No peanuts listed. Spice 4 of 5.</p>
            </BillTotal>
          </Bill>
        </div>
      </header>
      <div className="tiles" aria-hidden="true" />
      <main className="welcome-door">
        <h1>Order food by asking for it</h1>
        <p className="lead">
          Genie finds dishes that fit your diet, allergies, budget and clock, and writes up the bill. It orders only when you say yes.
        </p>
        {problem && (
          <p className="problem" role="alert">
            {problem}
          </p>
        )}
        {mode === "guest" && (
          <>
            <h2>Try it as a guest</h2>
            <ul className="guests">
              {GUESTS.map((g) => (
                <li key={g.who}>
                  <button disabled={busy} onClick={() => enter("/api/auth/demo", { who: g.who })}>
                    <strong>{g.name}</strong>
                    <span>{g.about}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="switch">
              Or <button onClick={() => setMode("signup")}>create your own account</button> or <button onClick={() => setMode("login")}>log in</button>.
            </p>
          </>
        )}
        {mode === "signup" && <SignUp busy={busy} onSubmit={(body) => enter("/api/auth/signup", body)} />}
        {mode === "login" && <LogIn busy={busy} onSubmit={(body) => enter("/api/auth/login", body)} />}
        {mode !== "guest" && (
          <p className="switch">
            {mode === "signup" ? (
              <>
                Have an account? <button onClick={() => setMode("login")}>Log in</button>.{" "}
              </>
            ) : (
              <>
                New here? <button onClick={() => setMode("signup")}>Create an account</button>.{" "}
              </>
            )}
            <button onClick={() => setMode("guest")}>Go back to guest mode</button>.
          </p>
        )}
      </main>
    </div>
  );
}

function LogIn({ busy, onSubmit }: { busy: boolean; onSubmit: (body: unknown) => void }) {
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(Object.fromEntries(new FormData(e.currentTarget)));
      }}
    >
      <h2>Log in</h2>
      <label className="field">
        <span>Email</span>
        <input name="email" type="email" autoComplete="email" required />
      </label>
      <label className="field">
        <span>Password</span>
        <input name="password" type="password" autoComplete="current-password" required />
      </label>
      <button className="button" disabled={busy}>
        Log in
      </button>
    </form>
  );
}

function SignUp({ busy, onSubmit }: { busy: boolean; onSubmit: (body: unknown) => void }) {
  const [diet, setDiet] = useState("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [place, setPlace] = useState({ city: "Bengaluru", address: "" });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const typed = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
        onSubmit({ name: typed.name, email: typed.email, password: typed.password, budget: Number(typed.budget) || null, diet, allergens, ...place });
      }}
    >
      <h2>Create your account</h2>
      <div className="pair">
        <label className="field">
          <span>Name</span>
          <input name="name" autoComplete="given-name" maxLength={80} required />
        </label>
        <label className="field">
          <span>Usual budget per order, in rupees</span>
          <input name="budget" type="number" min={50} max={100000} placeholder="500" />
        </label>
      </div>
      <div className="pair">
        <label className="field">
          <span>Email</span>
          <input name="email" type="email" autoComplete="email" required />
        </label>
        <label className="field">
          <span>Password, 8 characters or more</span>
          <input name="password" type="password" autoComplete="new-password" minLength={8} required />
        </label>
      </div>
      <PlaceField {...place} onChange={(city, address) => setPlace({ city, address })} />
      <DietField value={diet} onChange={setDiet} />
      <AllergyField value={allergens} onChange={setAllergens} />
      <button className="button" disabled={busy}>
        Create account
      </button>
    </form>
  );
}
