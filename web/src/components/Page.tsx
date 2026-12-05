import type * as React from "react";
import { cn } from "@/lib/utils";

export function PageHead({ className, ...props }: React.ComponentProps<"div">) {
  return <div className={cn("flex flex-wrap items-center gap-3 [&_h1]:text-xl", className)} {...props} />;
}

export const Grow = () => <span className="flex-1" />;

export function Kpi({ icon, value, label, alert }: { icon?: React.ReactNode; value: React.ReactNode; label: string;
  alert?: boolean }) {
  return (
    <div className="flex items-center gap-3 rounded-md border bg-card px-3.5 py-3">
      {icon && (
        <div className={cn("grid size-[42px] place-items-center rounded-[10px] bg-surface-2", alert ? "text-err" : "text-primary")}>
          {icon}
        </div>
      )}
      <div>
        <b className={cn("num block text-[1.7rem] leading-[1.1]", alert && "text-err")}>{value}</b>
        <span className="text-[0.82rem] text-muted-foreground">{label}</span>
      </div>
    </div>
  );
}

export function KpiRow({ className, ...props }: React.ComponentProps<"section">) {
  return <section className={cn("grid grid-cols-4 gap-3 max-lg:grid-cols-2", className)} {...props} />;
}

export function Split({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div className={cn("grid items-start gap-4 grid-cols-[minmax(0,1fr)_380px] max-xl:grid-cols-[minmax(0,1fr)_330px] max-lg:grid-cols-1",
                       className)} {...props} />
  );
}

export function Kv({ className, ...props }: React.ComponentProps<"dl">) {
  return (
    <dl className={cn("m-0 grid grid-cols-[140px_1fr] gap-x-3 gap-y-1.5 text-[0.9rem] max-sm:grid-cols-[110px_1fr] " +
                      "[&_dt]:text-faint [&_dd]:m-0 [&_dd]:[overflow-wrap:anywhere]", className)} {...props} />
  );
}
