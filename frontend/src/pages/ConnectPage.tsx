import { useCallback, useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { api } from "../api";

interface Token {
  id: string;
  label: string;
  created_at: string;
}

const URL_HERE = `${location.origin}/mcp`;
const ON_THIS_COMPUTER = ["localhost", "127.0.0.1"].includes(location.hostname);

const GUIDES: { name: string; steps: string; code?: (token: string) => string }[] = [
  {
    name: "Claude",
    steps:
      "In Claude, open Plugins in the sidebar, choose Add, then Add custom connector, and paste this address. Claude sends you back here to sign in, so no token is needed." +
      (ON_THIS_COMPUTER ? " Claude has to reach the address over the internet, so this works on the deployed site and not on localhost." : ""),
    code: () => URL_HERE,
  },
  {
    name: "Claude Code",
    steps: "Run this in a terminal.",
    code: (token) => `claude mcp add --transport http twiggy ${URL_HERE} --header "Authorization: Bearer ${token}"`,
  },
  {
    name: "Cursor",
    steps: "Put this in the file .cursor/mcp.json in your project.",
    code: (token) => JSON.stringify({ mcpServers: { twiggy: { url: URL_HERE, headers: { Authorization: `Bearer ${token}` } } } }, null, 2),
  },
  {
    name: "MCP Inspector",
    steps: "Run this, choose Streamable HTTP, paste the address, and add your token under Authentication.",
    code: () => "npx @modelcontextprotocol/inspector",
  },
];

export function ConnectPage() {
  const [tokens, setTokens] = useState<Token[]>([]);
  const [fresh, setFresh] = useState("");
  const [guide, setGuide] = useState(0);
  const load = useCallback(() => api<Token[]>("/api/tokens").then(setTokens, () => undefined), []);
  useEffect(() => void load(), [load]);

  const { steps, code } = GUIDES[guide];
  return (
    <main className="page">
      <h1>Order from your own assistant</h1>
      <p className="lead">
        Claude, ChatGPT, Cursor and any other assistant that speaks MCP can use Twiggy. The same house rules apply, and whatever they add shows up on your bill here at once.
      </p>

      <h2>Your address</h2>
      <CopyBox text={URL_HERE} />

      <h2>Your token</h2>
      {fresh ? (
        <>
          <p>Copy it now. For your safety it is shown only once.</p>
          <CopyBox text={fresh} />
        </>
      ) : (
        <button
          className="button"
          onClick={async () => {
            setFresh((await api<{ token: string }>("/api/tokens", { body: { label: "My assistant" } })).token);
            void load();
          }}
        >
          Create a token
        </button>
      )}

      <h2>How to connect</h2>
      <div className="tabs" role="tablist">
        {GUIDES.map((g, i) => (
          <button key={g.name} role="tab" aria-selected={i === guide} onClick={() => setGuide(i)}>
            {g.name}
          </button>
        ))}
      </div>
      <p>{steps}</p>
      {code && <CopyBox text={code(fresh || "YOUR_TOKEN")} />}

      {tokens.length > 0 && (
        <>
          <h2>Connected</h2>
          <ul className="ruled">
            {tokens.map((t) => (
              <li key={t.id}>
                <span>
                  {t.label}, since {new Date(t.created_at).toLocaleDateString("en-IN", { dateStyle: "medium" })}
                </span>
                <button
                  className="text-button"
                  onClick={async () => {
                    await api(`/api/tokens/${t.id}`, { method: "DELETE" });
                    void load();
                  }}
                >
                  Disconnect
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}

export function CopyBox({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="copy-box">
      <pre>{text}</pre>
      <button
        onClick={async () => {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1600);
        }}
      >
        {done ? <Check size={16} /> : <Copy size={16} />}
        {done ? "Copied" : "Copy"}
      </button>
    </div>
  );
}
