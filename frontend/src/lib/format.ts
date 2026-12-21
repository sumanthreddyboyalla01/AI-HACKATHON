import type { DietType, OrderStatus } from "./types";

/** Format integer paise returned by the authoritative server — never compute totals client-side. */
export function formatInrFromPaise(paise: number | null | undefined): string {
  if (typeof paise !== "number" || !Number.isFinite(paise)) return "₹0";
  const inr = paise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: inr % 1 === 0 ? 0 : 2,
  }).format(inr);
}

export function formatDurationMs(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms)) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function formatDietLabel(diet: DietType): string {
  switch (diet) {
    case "veg":
      return "Vegetarian";
    case "jain":
      return "Jain";
    case "eggetarian":
      return "Eggetarian";
    case "nonveg":
      return "Non-veg";
  }
}

export function formatAllergenLabel(allergen: string): string {
  return allergen
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function formatOrderStatus(status: OrderStatus): string {
  switch (status) {
    case "placed":
      return "Placed";
    case "accepted":
      return "Accepted";
    case "preparing":
      return "Preparing";
    case "out_for_delivery":
      return "Out for delivery";
    case "delivered":
      return "Delivered";
    case "cancelled":
      return "Cancelled";
  }
}

export function humanizeToolAction(toolName: string): string {
  const map: Record<string, string> = {
    search_restaurants: "Searching eligible restaurants",
    get_menu: "Reading menu & safety flags",
    add_to_cart: "Adding an item to your cart",
    update_cart_item: "Updating cart quantity",
    remove_from_cart: "Removing an item from your cart",
    clear_cart: "Clearing your cart",
    substitute_cart_item: "Swapping dish with safety checks",
    view_cart: "Checking authoritative cart total",
    preview_order: "Generating an order preview",
    authorize_budget_override: "Recording one-time budget approval",
    acknowledge_high_value: "Recording >₹2,000 acknowledgement",
    place_order: "Placing verified order",
    track_order: "Checking order lifecycle",
    cancel_order: "Cancelling order",
    get_user_profile: "Reading dietary profile",
    assistant_output: "Checking response honesty",
  };
  return map[toolName] ?? toolName.replaceAll("_", " ");
}

export function spiceLabel(level: number): string {
  if (level <= 0) return "Unrated";
  if (level === 1) return "Mild";
  if (level === 2) return "Light";
  if (level === 3) return "Medium";
  if (level === 4) return "Spicy";
  return "Fiery";
}

/** Pick illustrative local food photography strictly labeled as illustrative. */
export function getIllustrativeImageForCuisine(cuisine: string): {
  src: string;
  alt: string;
} {
  const c = cuisine.toLowerCase();
  if (c.includes("biryani") || c.includes("mughlai") || c.includes("hyderabadi")) {
    return {
      src: "/images/dish-biryani.jpg",
      alt: "Illustrative biryani photography",
    };
  }
  if (c.includes("dessert") || c.includes("sweet") || c.includes("bakery")) {
    return {
      src: "/images/dish-dessert.jpg",
      alt: "Illustrative Indian dessert photography",
    };
  }
  return {
    src: "/images/hero-thali.jpg",
    alt: "Illustrative South Indian dosa photography",
  };
}

/**
 * Strip potential secret-like tokens before rendering any text in the UI.
 * (BFF already strips raw confirmation_id / big_order_ack_token / JWTs.)
 */
export function redactUiSecrets(text: string): string {
  return text
    .replace(/\b(?:cf|hva|bov)_[A-Za-z0-9_-]{8,}\b/g, "[redacted]")
    .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g, "[redacted]");
}

/** Safe, deterministic inline markdown-subset parser (ZERO dangerouslySetInnerHTML!). */
export interface ParsedLine {
  kind: "bullet" | "heading" | "paragraph" | "spacer";
  text: string;
}

export function splitSafeMarkdownLines(raw: string): ParsedLine[] {
  const safe = redactUiSecrets(raw);
  return safe.split(/\r?\n/).map((line) => {
    const trimmed = line.trim();
    if (!trimmed) return { kind: "spacer", text: "" };
    if (trimmed.startsWith("### ") || trimmed.startsWith("## ") || trimmed.startsWith("# ")) {
      return { kind: "heading", text: trimmed.replace(/^#{1,3}\s+/, "") };
    }
    if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      return { kind: "bullet", text: trimmed.slice(2) };
    }
    return { kind: "paragraph", text: trimmed };
  });
}
