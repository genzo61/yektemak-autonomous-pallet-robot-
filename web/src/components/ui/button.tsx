import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type * as React from "react";
import { cn } from "@/lib/utils";

export const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-sm border font-semibold transition-colors " +
    "disabled:cursor-not-allowed disabled:opacity-45 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "border-border-strong bg-surface-2 text-foreground hover:enabled:bg-surface-3",
        primary: "border-primary bg-primary text-primary-foreground hover:enabled:brightness-110",
        destructive: "border-destructive bg-destructive text-white hover:enabled:brightness-110",
        warn: "border-warn bg-warn text-[#1b1300] hover:enabled:brightness-110",
        ghost: "border-transparent bg-transparent hover:enabled:bg-surface-2",
        light: "border-white bg-white text-[#8a1014]",
      },
      size: {
        default: "min-h-touch px-4",
        sm: "min-h-[34px] px-2.5 text-[0.86rem]",
        icon: "size-touch p-0",
        map: "size-10 p-0 bg-surface",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export type ButtonProps = React.ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean };

export function Button({ className, variant, size, asChild = false, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  return <Comp data-slot="button" className={cn(buttonVariants({ variant, size, className }))} {...props} />;
}
