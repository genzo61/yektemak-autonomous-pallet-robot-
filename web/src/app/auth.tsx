import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { setUnauthorizedHandler } from "@/api/fetcher";
import { getMe, getGetMeQueryKey, login as apiLogin, logout as apiLogout } from "@/api/generated/movera";

export type Role = "erp" | "operator" | "admin";
export interface User { user: string; role: Role; via?: string }

export const ROLE_LEVEL: Record<Role, number> = { erp: 1, operator: 2, admin: 3 };
export const hasRole = (user: User | null | undefined, role: Role) =>
  !!user && (ROLE_LEVEL[user.role] || 0) >= ROLE_LEVEL[role];

interface Auth {
  /** undefined: kontrol ediliyor, null: giris yok */
  user: User | null | undefined;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (role: Role) => boolean;
}

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children, initialUser }: { children: ReactNode; initialUser?: User | null }) {
  const qc = useQueryClient();
  const [override, setOverride] = useState<User | null | undefined>(initialUser);
  const me = useQuery({
    queryKey: getGetMeQueryKey(),
    queryFn: ({ signal }) => getMe({ signal }),
    enabled: initialUser === undefined && override === undefined,
    retry: false,
    staleTime: Infinity,
  });
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setOverride(null);
      qc.clear();
    });
    return () => setUnauthorizedHandler(null);
  }, [qc]);
  const user: User | null | undefined =
    override !== undefined ? override : me.isPending ? undefined : me.data ? (me.data as User) : null;
  const login = useCallback(async (username: string, password: string) => {
    const u = await apiLogin({ username, password });
    setOverride({ user: u.user, role: u.role as Role, via: "session" });
  }, []);
  const logout = useCallback(async () => {
    try {
      await apiLogout();
    } catch {
      /* yine de cik */
    }
    qc.clear();
    setOverride(null);
  }, [qc]);
  const value = useMemo<Auth>(() => ({ user, login, logout, can: (r) => hasRole(user, r) }), [user, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): Auth {
  return useContext(AuthContext) || { user: null, login: async () => {}, logout: async () => {}, can: () => false };
}

// Yetkisiz kullaniciya aksiyonu hic gosterme
export function Can({ role, children, fallback = null }: { role: Role; children: ReactNode; fallback?: ReactNode }) {
  return <>{useAuth().can(role) ? children : fallback}</>;
}
