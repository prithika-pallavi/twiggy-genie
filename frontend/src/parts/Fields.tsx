import { useEffect, useState } from "react";
import { api, allergenWord, DIET_WORDS } from "../api";

export interface Needs {
  diet: string;
  allergens: string[];
}

export function DietField({ value, onChange }: { value: string; onChange: (diet: string) => void }) {
  return (
    <fieldset className="choice">
      <legend>What do you eat?</legend>
      {Object.entries(DIET_WORDS).map(([diet, words]) => (
        <label key={diet}>
          <input type="radio" name="diet" checked={value === diet} onChange={() => onChange(diet)} />
          <span>{words}</span>
        </label>
      ))}
    </fieldset>
  );
}

const COMMON = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish", "fish"];

export function AllergyField({ value, onChange }: { value: string[]; onChange: (allergens: string[]) => void }) {
  const all = [...COMMON, ...value.filter((a) => !COMMON.includes(a))];
  return (
    <fieldset className="choice">
      <legend>Anything you're allergic to?</legend>
      {all.map((a) => (
        <label key={a}>
          <input type="checkbox" checked={value.includes(a)} onChange={(e) => onChange(e.target.checked ? [...value, a] : value.filter((x) => x !== a))} />
          <span>{allergenWord(a)}</span>
        </label>
      ))}
    </fieldset>
  );
}

export function PlaceField({ city, address, onChange }: { city: string; address: string; onChange: (city: string, address: string) => void }) {
  const [cities, setCities] = useState<Record<string, string[]>>({});
  useEffect(() => {
    api<{ cities: Record<string, string[]> }>("/api/options").then((o) => setCities(o.cities), () => undefined);
  }, []);
  const areas = cities[city] ?? [];
  return (
    <div className="pair">
      <label className="field">
        <span>City</span>
        <select value={city} onChange={(e) => onChange(e.target.value, cities[e.target.value]?.[0] ?? "City centre")}>
          {Object.keys(cities).length ? Object.keys(cities).map((c) => <option key={c}>{c}</option>) : <option>{city}</option>}
        </select>
      </label>
      <label className="field">
        <span>Address</span>
        <input value={address} maxLength={200} list="areas" onChange={(e) => onChange(city, e.target.value)} placeholder="Flat, street, area" required />
        <datalist id="areas">
          {areas.map((a) => (
            <option key={a} value={a} />
          ))}
        </datalist>
      </label>
    </div>
  );
}
