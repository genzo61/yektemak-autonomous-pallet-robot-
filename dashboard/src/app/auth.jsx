import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setUnauthorizedHandler } from "./api.js";

export const ROLE_LEVEL = { erp: 1, operator: 2, admin: 3 };
export const hasRole = (user, role) => !!user && (ROLE_LEVEL[user.role] || 0) >= ROLE_LEVEL[role];

const AuthContext = createContext(null);

export function AuthProvider({ children, initialUser }) {
  const [user, setUser] = useState(initialUser === undefined ? undefined : initialUser);   // undefined: kontrol ediliyor
  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    if (initialUser !== undefined) return;
    api.get("/auth/me").then((u) => setUser(u)).catch(() => setUser(null));
  }, [initialUser]);
  const login = useCallback(async (username, password) => {
    const u = await api.post("/auth/login", { username, password });
    setUser({ user: u.user, role: u.role, via: "session" });
  }, []);
  const logout = useCallback(async () => {
    try { await api.post("/auth/logout"); } catch (_) { /* yine de cik */ }
    setUser(null);
  }, []);
  const value = useMemo(() => ({ user, login, logout, can: (r) => hasRole(user, r) }), [user, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext) || { user: null, login: async () => {}, logout: async () => {}, can: () => false };
}

// Yetkisiz kullaniciya aksiyonu hic gosterme
export function Can({ role, children, fallback = null }) {
  return useAuth().can(role) ? children : fallback;
}
