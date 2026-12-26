import type { ReactNode } from "react";
import { rupees } from "../api";
import type { Dish } from "../types";
import { Spice, VegMark } from "./Marks";

/** One line of a menu card. */
export function DishRow({ dish, action, showPlace = true }: { dish: Dish; action?: ReactNode; showPlace?: boolean }) {
  return (
    <li className={`dish ${dish.safe_for_user ? "" : "unsafe"}`}>
      <VegMark type={dish.veg_type} />
      <div className="dish-text">
        <span className="dish-name">{dish.name}</span>
        <span className="dish-facts">
          {showPlace && <span>{dish.restaurant_name}</span>}
          <span>{dish.eta_minutes} min</span>
          <span>Rated {dish.rating}</span>
          <Spice level={dish.spice_level} />
        </span>
        {dish.blocked_reason && <span className="dish-blocked">{dish.blocked_reason}</span>}
      </div>
      <span className="dish-price">{rupees(dish.price)}</span>
      {action}
    </li>
  );
}
