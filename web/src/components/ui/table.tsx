import type * as React from "react";
import { cn } from "@/lib/utils";

export function Table({ className, ...props }: React.ComponentProps<"table">) {
  return (
    <div className="overflow-auto">
      <table className={cn("w-full border-collapse text-[0.9rem]", className)} {...props} />
    </div>
  );
}

export function Th({ className, ...props }: React.ComponentProps<"th">) {
  return (
    <th
      className={cn(
        "sticky top-0 whitespace-nowrap border-b bg-card px-3 py-2.5 text-left font-semibold text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

export function Td({ className, ...props }: React.ComponentProps<"td">) {
  return <td className={cn("border-b px-3 py-2.5 align-middle", className)} {...props} />;
}

export function Sub({ className, ...props }: React.ComponentProps<"span">) {
  return <span className={cn("block text-[0.8rem] text-faint", className)} {...props} />;
}
