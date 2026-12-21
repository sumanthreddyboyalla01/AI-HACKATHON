import { ShieldCheck, Terminal } from "lucide-react";

const MANDATORY_TOOLS = [
  ["search_restaurants", "Filter restaurants & dishes by city, diet, allergens, price, rating, ETA & spice."],
  ["get_menu", "Retrieve restaurant menu with untrusted-vendor isolation and per-user safety flags."],
  ["add_to_cart", "Add a validated dish ID and bounded quantity to the authenticated user's cart."],
  ["view_cart", "Inspect authoritative integer-paise subtotal/total, ETA, and budget headroom."],
  ["preview_order", "Mint a short-lived single-use confirmation_id bound to cart version & policy state."],
  ["place_order", "Atomically consume confirmation_id, revalidate all policies, and create one order."],
  ["track_order", "Return current simulated lifecycle status and persisted order events."],
  ["cancel_order", "Cancel an owned order before out_for_delivery."],
];

const SUPPORTING_TOOLS = [
  ["update_cart_item", "Change quantity of an existing cart dish (invalidates stale previews)."],
  ["remove_from_cart", "Remove a single dish from the cart."],
  ["clear_cart", "Empty the authenticated user's cart."],
  ["substitute_cart_item", "Atomically swap a cart item only if the replacement passes safety checks."],
  ["authorize_budget_override", "Record a one-time over-budget authorization without altering profile budget."],
  ["acknowledge_high_value", "Issue a secondary server-bound acknowledgement token for orders above ₹2,000."],
  ["get_user_profile", "Read the authenticated user's diet, allergens, city, and budget."],
];

export default function McpGuidePage() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6 lg:py-14">
      <p className="flex items-center gap-2 font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
        <Terminal className="h-4 w-4" aria-hidden="true" />
        Judge &amp; Developer Guide
      </p>
      <h1 className="mt-2 font-display text-4xl font-normal text-[var(--ink)]">
        Authenticated remote MCP server
      </h1>
      <p className="mt-3 max-w-2xl text-sm leading-relaxed text-[var(--ink-secondary)]">
        Twiggy Genie exposes an official Python MCP SDK Streamable HTTP endpoint at{" "}
        <code className="rounded bg-[var(--surface-muted)] px-1.5 py-0.5 font-mono text-xs">
          POST /mcp
        </code>
        . No real user tokens are ever displayed on this page.
      </p>

      {/* Endpoint & Token */}
      <section className="mt-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6">
        <h2 className="font-display text-xl font-medium">1. Obtain an isolated evaluation token</h2>
        <p className="mt-2 text-xs text-[var(--ink-secondary)]">
          Every call creates a fresh isolated user, profile, cart, and default city address.
          Supported diets: <code>veg</code>, <code>jain</code>, <code>eggetarian</code>,{" "}
          <code>nonveg</code>.
        </p>
        <pre className="mt-3 overflow-x-auto rounded-md bg-[var(--ink)] p-4 font-mono text-xs leading-relaxed text-[#f7f4ee]">
{`curl -X POST http://127.0.0.1:8000/api/eval/token \\
  -H "Content-Type: application/json" \\
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
# Returns: { "token": "<BEARER_JWT>" }`}
        </pre>
      </section>

      {/* Client Config */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6">
        <h2 className="font-display text-xl font-medium">2. Connect any MCP client or Inspector</h2>
        <pre className="mt-3 overflow-x-auto rounded-md bg-[var(--ink)] p-4 font-mono text-xs leading-relaxed text-[#f7f4ee]">
{`{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "transport": "streamable-http",
      "headers": {
        "Authorization": "Bearer <YOUR_EVAL_TOKEN>"
      }
    }
  }
}

# MCP Inspector CLI
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp \\
  --transport http \\
  --header "Authorization: Bearer <YOUR_EVAL_TOKEN>" \\
  --method tools/list`}
        </pre>
      </section>

      {/* Ordering Workflow */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6">
        <h2 className="flex items-center gap-2 font-display text-xl font-medium">
          <ShieldCheck className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
          3. Required confirmation workflow
        </h2>
        <p className="mt-2 font-mono text-xs leading-relaxed text-[var(--ink)]">
          search_restaurants → get_menu → add_to_cart → view_cart → preview_order → place_order
        </p>
        <p className="mt-2 text-xs text-[var(--ink-secondary)]">
          <code>place_order</code> strictly rejects requests without a valid, unexpired,
          single-use <code>confirmation_id</code> minted by <code>preview_order</code> and bound to
          your user, cart version, items, authoritative integer-paise total, delivery address, and
          safety policy state. Orders exceeding your budget or ₹2,000 require separate tool calls
          before checkout.
        </p>
      </section>

      {/* Tool Catalog */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6">
        <h2 className="font-display text-xl font-medium">4. Exposed MCP tools (15)</h2>
        <h3 className="mt-4 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--accent)]">
          Mandatory (8)
        </h3>
        <dl className="mt-2 divide-y divide-[var(--border)] text-sm">
          {MANDATORY_TOOLS.map(([name, desc]) => (
            <div key={name} className="grid gap-1 py-2.5 sm:grid-cols-3">
              <dt className="font-mono text-xs font-medium text-[var(--ink)]">{name}</dt>
              <dd className="text-xs text-[var(--ink-secondary)] sm:col-span-2">{desc}</dd>
            </div>
          ))}
        </dl>

        <h3 className="mt-6 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-muted)]">
          Supporting (7)
        </h3>
        <dl className="mt-2 divide-y divide-[var(--border)] text-sm">
          {SUPPORTING_TOOLS.map(([name, desc]) => (
            <div key={name} className="grid gap-1 py-2.5 sm:grid-cols-3">
              <dt className="font-mono text-xs font-medium text-[var(--ink)]">{name}</dt>
              <dd className="text-xs text-[var(--ink-secondary)] sm:col-span-2">{desc}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}
