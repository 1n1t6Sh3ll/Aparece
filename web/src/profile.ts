import { api, ApiError } from "./lib";
import { productPrefix } from "./prefill";
import type { Audit } from "./types";

/** Merchant profile (TEAM-45). Everything here is merchant-stated; Aparece verifies none of it. */
export interface Company {
  name: string; website: string; sells: string; brand: string; markets: string[]; languages: string[];
  price_positioning: "" | "budget" | "mid" | "premium" | "luxury"; audience: string; claims: string[];
  competitors: string[]; platform: "" | "shopify" | "woocommerce" | "magento" | "bigcommerce" | "custom" | "other";
}
export interface Person { name: string; role: string; about: string }
export interface ProductIn { url?: string; title?: string; text?: string; price?: string; currency?: string; language?: string }
export interface Decision { status: "accepted" | "dismissed"; original: string; suggested: string; decided_at: string }
export interface Product extends ProductIn {
  id: number; source: "url" | "manual"; merchant_stated: boolean; audit: Audit | null; audited_at: string | null;
  record?: Record<string, unknown> | null; suggestions?: Record<string, Decision>;
}
export interface Profile {
  person: Person; company: Omit<Company, "claims"> & { claims: { text: string; source: string; verified: boolean }[] };
  language: "en" | "es"; shared: boolean; share_token: string | null; products: Product[];
}
export interface Shared { company: { name: string; website: string }; language: string; products: Product[] }

/** Access keys are kept by the server in an HttpOnly, SameSite=Strict cookie: page scripts (and so any injected
 * script) cannot read them. The page only ever sees company names. Several companies can be saved; the first is active. */
export type SessionInfo = { accounts: { name: string }[]; active: number | null };
export const session = {
  get: () => api<SessionInfo>("/v1/session"),
  signIn: (token: string) => api<SessionInfo>("/v1/session", { method: "POST", body: JSON.stringify({ token }) }),
  switchTo: (index: number) => api<SessionInfo>("/v1/session/switch", { method: "POST", body: JSON.stringify({ index }) }),
  signOut: () => api<SessionInfo>("/v1/session", { method: "DELETE" }),
};

/** One-time move of keys that older versions kept in localStorage into the cookie, then erase them from storage.
 * Kept in storage if the server could not be reached, so a network error never loses a key. */
export async function migrateStoredKeys() {
  let keys: string[];
  try {
    const active = localStorage.getItem("pl.profileToken");
    const saved = (JSON.parse(localStorage.getItem("pl.accounts") || "[]") as { token?: string }[]).map((a) => a.token || "");
    keys = [...saved.filter((t) => t && t !== active), ...(active ? [active] : [])];  // signed in last = active
  } catch { return; }
  let offline = false;
  for (const t of keys) await session.signIn(t).catch((e) => { if (e instanceof ApiError && e.status === 0) offline = true; });
  if (!offline) try { localStorage.removeItem("pl.profileToken"); localStorage.removeItem("pl.accounts"); } catch { /* */ }
}

/** Profile API call: the session cookie authenticates it (same origin). */
export function papi<R>(path: string, init?: RequestInit): Promise<R> {
  return api<R>(path, init);
}

export const emptyCompany = (): Company => ({ name: "", website: "", sells: "", brand: "", markets: [], languages: [], price_positioning: "",
  audience: "", claims: [], competitors: [], platform: "" });

export function productName(p: Product) {
  return p.audit?.product.title || p.title || p.url || `#${p.id}`;
}

/** Market (ISO country code) -> currency. Euro-area countries (2026) use EUR; unknown markets fall back to USD. */
const EURO = "AT BE BG CY DE EE ES FI FR GR HR IE IT LT LU LV MT NL PT SI SK EU";
const CURRENCY: Record<string, string> = {
  ...Object.fromEntries(EURO.split(" ").map((c) => [c, "EUR"])),
  US: "USD", GB: "GBP", UK: "GBP", MX: "MXN", CA: "CAD", AU: "AUD", CH: "CHF", JP: "JPY", IN: "INR", BR: "BRL", AR: "ARS",
  CO: "COP", CL: "CLP", PE: "PEN", SE: "SEK", NO: "NOK", DK: "DKK", PL: "PLN", CZ: "CZK", HU: "HUF", RO: "RON",
};
export const CURRENCIES = [...new Set(Object.values(CURRENCY))];

/** Audit defaults from the company profile: product-link prefix (store origin), draft language and currency. */
export function auditDefaults(c: Pick<Company, "website" | "languages" | "markets">, fallbackLang: string) {
  const l = (c.languages[0] || "").toLowerCase().slice(0, 2);
  const currency = CURRENCY[(c.markets[0] || "").trim().toUpperCase()] || "USD";
  return { currency, language: l === "en" || l === "es" ? l : fallbackLang, prefix: productPrefix(c.website) };
}
