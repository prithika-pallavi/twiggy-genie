import { useEffect, useState } from "react";
import { api, DIET_WORDS } from "../api";
import type { Profile } from "../types";

/** Shown when Claude, ChatGPT or another assistant asks to order on this person's behalf. */
export function ConsentPage({ profile }: { profile: Profile }) {
  const id = new URLSearchParams(location.search).get("request") ?? "";
  const [client, setClient] = useState<{ client_name: string; redirect_uri: string } | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    api<{ client_name: string; redirect_uri: string }>(`/api/connect/${id}`).then(setClient, (e: Error) => setProblem(e.message));
  }, [id]);

  const answer = async (allow: boolean) => {
    try {
      const { redirect_to } = await api<{ redirect_to: string }>(`/api/connect/${id}`, { body: { allow } });
      location.href = redirect_to;
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  return (
    <main className="page">
      <p className="wordmark dark">Twiggy Genie</p>
      {problem && <p className="problem">{problem}</p>}
      {client && !problem && (
        <>
          <h1>Let {client.client_name} order for you?</h1>
          <p className="lead">
            It will act as {profile.name || "you"}, {DIET_WORDS[profile.diet].toLowerCase()}, in {profile.city}. After you answer, you go back to {new URL(client.redirect_uri).host || client.redirect_uri}.
          </p>
          <ul className="plain">
            <li>It can search, fill your cart, place orders you confirm, and track or cancel them.</li>
            <li>It cannot change your address, diet or allergies.</li>
            <li>You can disconnect it at any time under Use in Claude.</li>
          </ul>
          <div className="chips">
            <button className="button" onClick={() => answer(true)}>
              Allow
            </button>
            <button className="chip" onClick={() => answer(false)}>
              Don't allow
            </button>
          </div>
        </>
      )}
    </main>
  );
}
