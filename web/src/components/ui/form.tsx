import type * as React from "react";
import { cn } from "@/lib/utils";

const control =
  "min-h-touch rounded-sm border border-border-strong bg-surface-2 px-3 text-[0.95rem] text-foreground " +
  "disabled:opacity-50";

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input data-slot="input" className={cn(control, className)} {...props} />;
}

export function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return <textarea data-slot="textarea" className={cn(control, "min-h-20 resize-y py-2.5", className)} {...props} />;
}

export function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return <select data-slot="select" className={cn(control, className)} {...props} />;
}

/** Etiket + kontrol (etiket kontrolu sarar: getByLabelText ve hata mesaji ayni label icinde). */
export function Field({ className, ...props }: React.ComponentProps<"label">) {
  return <label className={cn("flex flex-col gap-1.5 text-[0.86rem] text-muted-foreground", className)} {...props} />;
}

export function FieldGroup({ className, ...props }: React.ComponentProps<"div">) {
  return <div className={cn("flex flex-col gap-1.5 text-[0.86rem] text-muted-foreground", className)} {...props} />;
}

export function FieldError({ className, ...props }: React.ComponentProps<"span">) {
  return <span role="alert" className={cn("text-[0.82rem] text-err", className)} {...props} />;
}

export function Checkbox({ className, ...props }: Omit<React.ComponentProps<"input">, "type">) {
  return <input type="checkbox" className={cn("size-[22px] accent-primary", className)} {...props} />;
}
