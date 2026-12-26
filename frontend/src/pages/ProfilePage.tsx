import { useState } from "react";
import { api } from "../api";
import { AllergyField, DietField, PlaceField } from "../parts/Fields";
import type { Profile } from "../types";

export function ProfilePage({ profile, onSaved }: { profile: Profile; onSaved: (p: Profile) => void }) {
  const [draft, setDraft] = useState(profile);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const edit = (change: Partial<Profile>) => {
    setDraft({ ...draft, ...change });
    setResult(null);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const { name, diet, allergens, city, address, budget } = draft;
      const saved = await api<Profile>("/api/me", { method: "PUT", body: { name, diet, allergens, city, address, budget: budget ?? 0 } });
      setResult({ ok: true, text: "Saved. Genie and every connected assistant use this from now on." });
      onSaved(saved);
    } catch (error) {
      setResult({ ok: false, text: (error as Error).message });
    }
  };

  return (
    <main className="page">
      <h1>Your profile</h1>
      <p className="lead">These are the rules every order is checked against. They can only be loosened here, never from a chat.</p>
      <form onSubmit={save}>
        <div className="pair">
          <label className="field">
            <span>Name</span>
            <input value={draft.name} maxLength={80} onChange={(e) => edit({ name: e.target.value })} />
          </label>
          <label className="field">
            <span>Usual budget per order, in rupees</span>
            <input type="number" min={0} max={100000} value={draft.budget ?? ""} placeholder="No limit" onChange={(e) => edit({ budget: e.target.value ? Number(e.target.value) : null })} />
          </label>
        </div>
        <PlaceField city={draft.city} address={draft.address} onChange={(city, address) => edit({ city, address })} />
        <DietField value={draft.diet} onChange={(diet) => edit({ diet })} />
        <AllergyField value={draft.allergens} onChange={(allergens) => edit({ allergens })} />
        <button className="button">Save profile</button>
        {result && (
          <p className={result.ok ? "good-news" : "problem"} role="status">
            {result.text}
          </p>
        )}
      </form>
    </main>
  );
}
