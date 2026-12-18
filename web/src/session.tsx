import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError } from "./lib";
import { migrateStoredKeys, papi, session, type Product, type Profile, type SessionInfo } from "./profile";

type Session = {
  signedIn: boolean; accounts: { name: string }[]; profile: Profile | null; loading: boolean; error: string;
  reload: () => Promise<void>; signIn: (tok: string) => Promise<SessionInfo>; switchTo: (index: number) => void; signOut: () => void;
  updateProduct: (p: Product) => void;
};
const Ctx = createContext<Session>(null!);
export const useSession = () => useContext(Ctx);

/** The active company's profile, loaded once and shared by the shell and pages. */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [accounts, setAccounts] = useState<{ name: string }[]>([]);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const s = await session.get();  // also drops keys whose company was deleted
      setAccounts(s.accounts);
      setProfile(s.active === null ? null : await papi<Profile>("/v1/profile"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { setAccounts([]); setProfile(null); }
      else setError(e instanceof Error ? e.message : String(e));
    }
    setLoading(false); setReady(true);
  }, []);
  useEffect(() => { migrateStoredKeys().then(reload); }, [reload]);

  const home = () => { reload(); window.location.hash = "/"; };
  const value: Session = {
    signedIn: accounts.length > 0, accounts, profile, loading, error, reload,
    signIn: async (tok) => { const s = await session.signIn(tok); home(); return s; },  // throws ApiError 401 for an unknown key
    switchTo: (i) => { session.switchTo(i).catch(() => {}).finally(home); },
    signOut: () => { session.signOut().catch(() => {}).finally(home); },
    updateProduct: (np) => setProfile((p) => p && { ...p, products: p.products.map((q) => (q.id === np.id ? { ...q, ...np } : q)) }),
  };
  // Pages pick their first view from signedIn; wait for the one session check so the signed-out view never flashes.
  if (!ready) return null;
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
