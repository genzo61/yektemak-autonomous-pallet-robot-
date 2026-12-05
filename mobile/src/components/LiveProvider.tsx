import { createContext, useContext, type ReactNode } from "react";
import { useFleetLive, type Live } from "@/lib/live";
import { useSession } from "@/store/session";
import { useSettings } from "@/store/settings";

const LiveContext = createContext<Live>({ status: "offline", state: null, updatedAt: null });

export function LiveProvider({ children }: { children: ReactNode }) {
  const user = useSession((s) => s.user);
  const baseUrl = useSettings((s) => s.baseUrl);
  const apiKey = useSettings((s) => s.apiKey);
  const live = useFleetLive(!!user, [baseUrl, apiKey, user?.user]);
  return <LiveContext.Provider value={live}>{children}</LiveContext.Provider>;
}

export const useLive = () => useContext(LiveContext);
export { LiveContext };
