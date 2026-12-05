import { cva, type VariantProps } from "class-variance-authority";
import type * as React from "react";
import { cn } from "@/lib/utils";

// Durum her zaman ikon + metin + renkle anlatilir (renk tek basina anlam tasimaz).
export const badgeVariants = cva(
  "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border border-current px-2.5 py-0.5 text-[0.8rem] " +
    "font-semibold leading-[1.3] [&_svg]:shrink-0",
  {
    variants: {
      tone: {
        busy: "text-st-busy",
        idle: "text-st-idle",
        charging: "text-st-charging",
        estop: "text-st-estop",
        offline: "text-st-offline",
        error: "text-err",
        reserve: "text-st-reserve",
        ok: "text-ok",
        warn: "text-warn",
        err: "text-err",
        info: "text-info",
        muted: "text-faint",
      },
    },
    defaultVariants: { tone: "muted" },
  },
);

export type BadgeTone = NonNullable<VariantProps<typeof badgeVariants>["tone"]>;

export function Badge({ className, tone, ...props }: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return <span data-slot="badge" className={cn(badgeVariants({ tone }), className)} {...props} />;
}
