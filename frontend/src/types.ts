// The same shapes the backend defines in app/schemas.py.

export type VegType = "veg" | "egg" | "nonveg";
export type Status = "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";

export interface Profile {
  name: string;
  email: string | null;
  kind: "member" | "demo" | "eval";
  diet: string;
  allergens: string[];
  budget: number | null;
  city: string;
  address: string;
}

export interface Dish {
  dish_id: string;
  name: string;
  restaurant_id: string;
  restaurant_name: string;
  price: number;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  rating: number;
  eta_minutes: number;
  safe_for_user: boolean;
  blocked_reason?: string;
}

export interface Restaurant {
  restaurant_id: string;
  name: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  open_hours: string;
  eta_minutes: number;
  distance_km: number;
  description: string;
  matching_dishes: Dish[];
}

export interface CartLine {
  dish_id: string;
  name: string;
  quantity: number;
  price: number;
  line_total: number;
  veg_type: VegType;
  for_name?: string;
}

export interface Cart {
  items: CartLine[];
  item_count: number;
  total: number;
  restaurant_name?: string;
  eta_minutes?: number;
  warnings: string[];
}

export interface Preview extends Cart {
  type: "preview";
  confirmation_id: string;
  expires_at: string;
  delivery_address: string;
  needs_second_confirmation: boolean;
}

export interface Order {
  order_id: string;
  status: Status;
  items: { dish_id: string; name: string; quantity: number; line_total: number; for_name?: string }[];
  total: number;
  restaurant_name: string;
  delivery_address: string;
  placed_at: string;
  eta_minutes: number;
  minutes_left?: number;
  timeline: { status: Status; at: string; done: boolean }[];
  can_cancel: boolean;
}

export type Card = Preview | ({ type: "order" } & Order) | { type: "options"; dishes: Dish[] };

export interface Step {
  id: number;
  tool: string;
  label: string;
  arguments: Record<string, unknown>;
  status: "running" | "done" | "refused";
  summary?: string;
  ms?: number;
}

export interface Stats {
  ms: number;
  tool_calls: number;
  read_by: string;
  llm_calls: number;
  tokens: number;
  cost_usd: number;
}

export interface Message {
  id: string;
  role: "user" | "genie" | "update";
  text: string;
  cards?: Card[];
  chips?: string[];
  trace?: Step[];
  stats?: Stats;
  busy?: boolean;
}

export interface GroupView {
  code: string;
  host_name: string;
  is_open: boolean;
  restaurant: Restaurant;
  members: Member[];
  items: CartLine[];
  total: number;
  me: Member | null;
  dishes: Dish[];
}

export interface Member {
  id: string;
  name: string;
  diet: string;
  allergens: string[];
}
