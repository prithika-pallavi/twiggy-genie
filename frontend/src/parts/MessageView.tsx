import { rupees } from "../api";
import { go } from "../router";
import type { Card, Message, Order } from "../types";
import { Bill, BillLines, BillTotal } from "./Bill";
import { DishRow } from "./DishRow";
import { Steps } from "./Steps";
import { Tracker } from "./Tracker";

interface Props {
  message: Message;
  isLast: boolean;
  busy: boolean;
  liveOrders: Order[];
  onSay: (text: string) => void;
}

// These buttons open a page. All others are sent as a message.
const PAGES: Record<string, string> = { "Open my profile": "/profile", "Open past orders": "/orders" };

export function MessageView({ message, isLast, busy, liveOrders, onSay }: Props) {
  if (message.role === "user") return <p className="said">{message.text}</p>;
  if (message.role === "update")
    return (
      <p className="update" role="status">
        {message.text}
      </p>
    );
  const active = isLast && !busy;
  return (
    <article className="genie">
      <Steps steps={message.trace ?? []} stats={message.stats} busy={message.busy} />
      {message.text ? <p className="reply">{message.text}</p> : message.busy && !message.trace?.length && <p className="reply thinking">Reading your message</p>}
      {message.cards?.map((card, i) => <CardView key={i} card={card} active={active} liveOrders={liveOrders} onSay={onSay} />)}
      {active && !!message.chips?.length && (
        <div className="chips">
          {message.chips.map((chip, i) => (
            <button key={chip} className={i === 0 && chip.startsWith("Yes") ? "chip main" : "chip"} onClick={() => (PAGES[chip] ? go(PAGES[chip]) : onSay(chip))}>
              {chip}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}

function CardView({ card, active, liveOrders, onSay }: { card: Card; active: boolean; liveOrders: Order[]; onSay: (text: string) => void }) {
  if (card.type === "options")
    return (
      <ul className="menu-card">
        {card.dishes.map((dish, i) => (
          <DishRow
            key={dish.dish_id}
            dish={dish}
            action={
              active && (
                <button className="pick" onClick={() => onSay(`Option ${i + 1}`)} aria-label={`Choose ${dish.name} from ${dish.restaurant_name}`}>
                  Choose
                </button>
              )
            }
          />
        ))}
      </ul>
    );
  if (card.type === "order") {
    // Show the live status if this order is still moving, not the status from when the message was written.
    const live = liveOrders.find((o) => o.order_id === card.order_id);
    return <Tracker order={live ?? card} />;
  }
  return (
    <Bill title={card.restaurant_name ?? "Your order"} note={active ? "Not ordered yet" : "Preview"}>
      <BillLines items={card.items} />
      <BillTotal total={card.total}>
        <p className="bill-note">
          About {card.eta_minutes} minutes, to {card.delivery_address}
        </p>
        {card.warnings.map((warning) => (
          <p key={warning} className="bill-warning">
            {warning}
          </p>
        ))}
      </BillTotal>
      {active && <span className="sr-only">Say yes to order for {rupees(card.total)}</span>}
    </Bill>
  );
}
