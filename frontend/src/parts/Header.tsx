import { useEffect, useRef } from "react";
import { Menu } from "lucide-react";
import { DIET_WORDS } from "../api";
import { go } from "../router";
import type { Profile } from "../types";

const LINKS = [
  ["/", "Order"],
  ["/group", "Order with friends"],
  ["/orders", "Past orders"],
  ["/assistants", "Use in Claude"],
  ["/rules", "House rules"],
] as const;

export function Link({ to, children, className, current }: { to: string; children: React.ReactNode; className?: string; current?: boolean }) {
  return (
    <a
      href={to}
      className={className}
      aria-current={current ? "page" : undefined}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey) return;
        e.preventDefault();
        go(to);
      }}
    >
      {children}
    </a>
  );
}

export function Header({ profile, path, onSignOut }: { profile: Profile; path: string; onSignOut: () => void }) {
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (menu.current) menu.current.open = false;
  }, [path]);

  const links = LINKS.map(([to, label]) => (
    <Link key={to} to={to} current={path === to}>
      {label}
    </Link>
  ));

  return (
    <header className="header">
      <div className="header-row">
        <Link to="/" className="wordmark">
          Twiggy Genie
        </Link>
        <nav className="nav-wide" aria-label="Main">
          {links}
        </nav>
        <Link to="/profile" className="who" current={path === "/profile"}>
          <span>{profile.name || "Your profile"}</span>
          <span className="who-diet">
            {DIET_WORDS[profile.diet]}, {profile.city}
          </span>
        </Link>
        <details className="nav-small" ref={menu}>
          <summary aria-label="Menu">
            <Menu size={26} />
          </summary>
          <nav aria-label="Main">
            {links}
            <Link to="/profile">Your profile</Link>
            <button onClick={onSignOut}>Sign out</button>
          </nav>
        </details>
        <button className="sign-out" onClick={onSignOut}>
          Sign out
        </button>
      </div>
      <div className="tiles" aria-hidden="true" />
    </header>
  );
}
