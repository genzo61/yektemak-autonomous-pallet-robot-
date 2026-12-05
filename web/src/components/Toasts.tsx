import { createContext, type ReactNode, useCallback, useContext, useState } from "react";
import { cn } from "@/lib/utils";
import Icon from "./Icon";

type Kind = "ok" | "err";
type Push = (text: string, kind?: Kind) => void;
const ToastContext = createContext<Push>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: string; text: string; kind: Kind }[]>([]);
  const push = useCallback<Push>((text, kind = "ok") => {
    const id = Math.random().toString(36).slice(2);
    setItems((x) => [...x, { id, text, kind }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), kind === "err" ? 7000 : 3500);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex max-w-[420px] flex-col gap-2" role="status" aria-live="polite">
        {items.map((i) => (
          <div key={i.id} className={cn("flex items-start gap-2.5 rounded-sm border border-border-strong border-l-[5px] " +
            "bg-card px-3.5 py-3 shadow-xl", i.kind === "err" ? "border-l-err" : "border-l-ok")}>
            <Icon name={i.kind === "err" ? "err" : "check"} />
            <span>{i.text}</span>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
