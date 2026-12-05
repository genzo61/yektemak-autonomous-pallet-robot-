import type * as React from "react";
import { cn } from "@/lib/utils";

/** Bitisik secim dugmeleri (segmented control); secili olan aria-pressed. */
export function Segmented({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      className={cn("inline-flex self-start overflow-hidden rounded-sm border border-border-strong", className)}
      {...props}
    />
  );
}

export function SegmentedItem({ className, ...props }: React.ComponentProps<"button">) {
  return (
    <button
      type="button"
      className={cn(
        "inline-flex min-h-9 items-center gap-1 bg-surface-2 px-3 text-muted-foreground " +
          "aria-pressed:bg-primary aria-pressed:text-white",
        className,
      )}
      {...props}
    />
  );
}

/** Filtre cipi (coklu secim). */
export function Chip({ className, ...props }: React.ComponentProps<"button">) {
  return (
    <button
      type="button"
      className={cn(
        "inline-flex min-h-[34px] items-center gap-1.5 rounded-full border border-border-strong bg-surface-2 px-3 " +
          "text-[0.85rem] text-muted-foreground aria-pressed:border-primary aria-pressed:text-foreground " +
          "aria-pressed:bg-[color-mix(in_srgb,var(--accent)_25%,var(--surface-2))]",
        className,
      )}
      {...props}
    />
  );
}
