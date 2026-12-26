import { useCallback, useEffect, useState } from "react";
import { api, SIGNED_OUT } from "./api";
import { useChat } from "./useChat";
import { useLive } from "./useLive";
import { go, usePath } from "./router";
import { Header } from "./parts/Header";
import { ConnectPage } from "./pages/ConnectPage";
import { ConsentPage } from "./pages/ConsentPage";
import { GroupPage } from "./pages/GroupPage";
import { JoinGroupPage } from "./pages/JoinGroupPage";
import { OrderPage } from "./pages/OrderPage";
import { PastOrdersPage } from "./pages/PastOrdersPage";
import { ProfilePage } from "./pages/ProfilePage";
import { RulesPage } from "./pages/RulesPage";
import { Welcome } from "./pages/Welcome";
import type { Profile } from "./types";

const TITLES: Record<string, string> = {
  "/group": "Order with friends",
  "/orders": "Past orders",
  "/assistants": "Use in Claude",
  "/rules": "House rules",
  "/profile": "Your profile",
  "/connect": "Connect an assistant",
};

export function App() {
  const path = usePath();
  // undefined while we check, null when nobody is signed in
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined);

  useEffect(() => {
    api<Profile | null>("/api/session").then(setProfile, () => setProfile(null));
    const leave = () => setProfile(null);
    window.addEventListener(SIGNED_OUT, leave);
    return () => window.removeEventListener(SIGNED_OUT, leave);
  }, []);
  useEffect(() => {
    const title = path.startsWith("/g/") ? "Join the order" : TITLES[path];
    document.title = title ? `${title}, Twiggy Genie` : "Twiggy Genie";
  }, [path]);

  if (path.startsWith("/g/")) return <JoinGroupPage code={path.slice(3)} />;
  if (profile === undefined)
    return (
      <main className="loading" aria-busy="true">
        <p className="wordmark dark">Twiggy Genie</p>
      </main>
    );
  if (profile === null) return <Welcome onSignedIn={setProfile} />;
  if (path === "/connect" && location.search.includes("request=")) return <ConsentPage profile={profile} />;
  return <SignedIn key={profile.name + profile.kind} profile={profile} setProfile={setProfile} path={path} />;
}

function SignedIn({ profile, setProfile, path }: { profile: Profile; setProfile: (p: Profile | null) => void; path: string }) {
  const live = useLive();
  const chat = useChat(live.orders);

  const signOut = useCallback(async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    go("/");
    setProfile(null);
  }, [setProfile]);

  const ask = useCallback(
    (text: string) => {
      go("/");
      void chat.send(text);
    },
    [chat],
  );

  const pages: Record<string, React.ReactNode> = {
    "/": <OrderPage profile={profile} chat={chat} live={live} />,
    "/group": <GroupPage profile={profile} live={live} onReview={() => ask("Order it")} />,
    "/orders": <PastOrdersPage live={live} onAgain={ask} />,
    "/assistants": <ConnectPage />,
    "/rules": <RulesPage />,
    "/profile": <ProfilePage profile={profile} onSaved={setProfile} />,
  };

  return (
    <>
      <Header profile={profile} path={path} onSignOut={signOut} />
      {pages[path] ?? pages["/"]}
    </>
  );
}
