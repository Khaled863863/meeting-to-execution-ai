"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "./api";

export type Me = {
  user: { id: number; email: string; name: string; locale: string };
  org: { id: number; name: string; slug: string };
  role: string;
  department_id: number | null;
  employee_id: number | null;
  permissions: string[];
  orgs: { id: number; name: string; slug: string }[];
};

type SessionCtx = { me: Me | null; loading: boolean; refresh: () => Promise<void>; can: (p: string) => boolean };
const Ctx = createContext<SessionCtx | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    try {
      setMe(await api.get<Me>("/auth/me"));
    } catch {
      setMe(null);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    refresh();
  }, [refresh]);
  // UI hint only — every permission is enforced again by the backend.
  const can = useCallback((p: string) => !!me?.permissions.includes(p), [me]);
  return <Ctx.Provider value={{ me, loading, refresh, can }}>{children}</Ctx.Provider>;
}

export function useSession() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useSession outside provider");
  return c;
}
