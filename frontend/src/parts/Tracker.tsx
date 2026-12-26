import { STATUS_WORDS } from "../api";
import type { Order } from "../types";
import { Bill, BillLines, BillTotal } from "./Bill";

const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

/** A placed order, with a line that fills up as the food gets closer. */
export function Tracker({ order, onCancel, compact }: { order: Order; onCancel?: () => void; compact?: boolean }) {
  const live = order.minutes_left !== undefined && order.status !== "CANCELLED" && order.status !== "DELIVERED";
  return (
    <Bill title={order.restaurant_name} note={`Order ${order.order_id}`} stamp={STATUS_WORDS[order.status]}>
      {order.status !== "CANCELLED" && (
        <ol className="track">
          {order.timeline.map((step) => (
            <li key={step.status} className={step.done ? "done" : ""} aria-current={step.status === order.status ? "step" : undefined}>
              <span>{STATUS_WORDS[step.status]}</span>
              {step.done && <time dateTime={step.at}>{clock(step.at)}</time>}
            </li>
          ))}
        </ol>
      )}
      {!compact && <BillLines items={order.items} />}
      <BillTotal total={order.total}>
        {live && (
          <p className="bill-note">
            About {order.minutes_left} minutes left, to {order.delivery_address}
          </p>
        )}
        {onCancel && order.can_cancel && (
          <button className="text-button" onClick={onCancel}>
            Cancel this order
          </button>
        )}
      </BillTotal>
    </Bill>
  );
}
