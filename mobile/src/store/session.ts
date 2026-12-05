// Oturumdaki kullanici (bellekte). Kimligin kendisi cerezde ya da API anahtarinda; acilista /auth/me ile dogrulanir.
import { create } from "zustand";

export type Role = "erp" | "operator" | "admin";
export const ROLE_RANK: Record<Role, number> = { erp: 1, operator: 2, admin: 3 };
export const hasRole = (role: string | undefined, need: Role) => (role ? (ROLE_RANK[role as Role] ?? 0) : 0) >= ROLE_RANK[need];

export type SessionUser = { user: string; role: Role };

type SessionState = {
  user: SessionUser | null;
  checked: boolean;
  signIn: (u: SessionUser) => void;
  signOut: () => void;
  setChecked: (user: SessionUser | null) => void;
};

export const useSession = create<SessionState>()((set) => ({
  user: null,
  checked: false,
  signIn: (user) => set({ user, checked: true }),
  signOut: () => set({ user: null, checked: true }),
  setChecked: (user) => set({ user, checked: true }),
}));
