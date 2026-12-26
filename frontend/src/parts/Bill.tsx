import type { ReactNode } from "react";
import { Minus, Plus } from "lucide-react";
import { rupees } from "../api";
import type { CartLine } from "../types";

/** The carbon copy bill. The cart, the preview and placed orders all use it, so money always looks the same. */
export function Bill({ title, note, stamp, children, className = "" }: { title: string; note?: ReactNode; stamp?: string; children: ReactNode; className?: string }) {
  return (
    <div className={`bill-shadow ${className}`}>
      <div className="bill" role="group" aria-label={title}>
        <header>
          <h2>{title}</h2>
          {note && <p>{note}</p>}
        </header>
        {children}
        {stamp && <span className={`stamp ${stamp === "Cancelled" ? "void" : ""}`}>{stamp}</span>}
      </div>
    </div>
  );
}

export function BillLines({ items, onChange }: { items: Pick<CartLine, "dish_id" | "name" | "quantity" | "line_total" | "for_name">[]; onChange?: (dishId: string, quantity: number) => void }) {
  return (
    <ul className="bill-lines">
      {items.map((item) => (
        <li key={item.dish_id + (item.for_name ?? "")}>
          {onChange && !item.for_name ? (
            <span className="stepper">
              <button onClick={() => onChange(item.dish_id, item.quantity - 1)} aria-label={`One less ${item.name}`}>
                <Minus size={14} />
              </button>
              <output aria-label="Quantity">{item.quantity}</output>
              <button onClick={() => onChange(item.dish_id, item.quantity + 1)} aria-label={`One more ${item.name}`}>
                <Plus size={14} />
              </button>
            </span>
          ) : (
            <span className="bill-count">{item.quantity}</span>
          )}
          <span className="bill-name">
            {item.name}
            {item.for_name && <small>for {item.for_name}</small>}
          </span>
          <span className="bill-price">{rupees(item.line_total)}</span>
        </li>
      ))}
    </ul>
  );
}

export function BillTotal({ total, children }: { total: number; children?: ReactNode }) {
  return (
    <div className="bill-total">
      <p>
        <span>Total</span>
        <strong>{rupees(total)}</strong>
      </p>
      {children}
    </div>
  );
}
