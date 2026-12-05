import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type * as React from "react";
import { cn } from "@/lib/utils";

export const Dialog = DialogPrimitive.Root;
export const DialogClose = DialogPrimitive.Close;

function Overlay({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Overlay>) {
  return (
    <DialogPrimitive.Overlay
      className={cn("fixed inset-0 z-40 bg-black/50 data-[state=open]:animate-in data-[state=open]:fade-in-0", className)}
      {...props}
    />
  );
}

// Varsayilan odak [data-autofocus] ("Vazgec"): yanlislikla onaylamaya karsi.
const focusAutofocus = (e: Event) => {
  const el = (e.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>("[data-autofocus]");
  if (el) {
    e.preventDefault();
    el.focus();
  }
};

export function DialogContent({
  className,
  children,
  danger,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Content> & { danger?: boolean }) {
  return (
    <DialogPrimitive.Portal>
      <Overlay />
      <DialogPrimitive.Content
        aria-describedby={undefined}
        onOpenAutoFocus={focusAutofocus}
        className={cn(
          "fixed left-1/2 top-1/2 z-50 flex max-h-[calc(100%-2rem)] w-[min(520px,calc(100%-2rem))] -translate-x-1/2 " +
            "-translate-y-1/2 flex-col gap-3.5 overflow-auto rounded-[14px] border border-border-strong bg-card p-5 shadow-xl",
          danger && "border-t-[6px] border-t-err",
          className,
        )}
        {...props}
      >
        {children}
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

export function DialogTitle({ className, ...props }: React.ComponentProps<typeof DialogPrimitive.Title>) {
  return <DialogPrimitive.Title className={cn("text-base", className)} {...props} />;
}

export function DialogActions({ className, ...props }: React.ComponentProps<"div">) {
  return <div className={cn("flex flex-wrap justify-end gap-2.5", className)} {...props} />;
}

/** Sagdan acilan cekmece (shadcn Sheet). */
export function SheetContent({
  className,
  children,
  title,
  actions,
  closeLabel,
  ...props
}: React.ComponentProps<typeof DialogPrimitive.Content> & { title: string; actions?: React.ReactNode; closeLabel: string }) {
  return (
    <DialogPrimitive.Portal>
      <Overlay />
      <DialogPrimitive.Content
        aria-describedby={undefined}
        aria-label={title}
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          (e.currentTarget as HTMLElement).focus();
        }}
        tabIndex={-1}
        className={cn(
          "fixed inset-y-0 right-0 z-50 flex h-full w-[min(520px,100%)] flex-col border-l bg-card shadow-xl " +
            "data-[state=open]:animate-in data-[state=open]:slide-in-from-right",
          className,
        )}
        {...props}
      >
        <div className="flex items-center gap-2.5 border-b px-4 py-3.5">
          <DialogPrimitive.Title className="flex-1 text-base">{title}</DialogPrimitive.Title>
          {actions}
          <DialogPrimitive.Close
            className="inline-flex size-touch items-center justify-center rounded-sm hover:bg-surface-2"
            aria-label={closeLabel}
          >
            <X className="size-5" />
          </DialogPrimitive.Close>
        </div>
        <div className="flex flex-col gap-3.5 overflow-auto p-4">{children}</div>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
