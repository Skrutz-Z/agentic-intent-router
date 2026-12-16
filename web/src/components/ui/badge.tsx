import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold [&_svg]:size-3", {
  variants: {
    variant: {
      default: "border-transparent bg-accent text-accent-foreground",
      signal: "border-transparent bg-signal-soft text-signal",
      outline: "text-muted-foreground",
      destructive: "border-transparent bg-destructive/12 text-destructive",
      success: "border-transparent bg-success/12 text-success",
    },
  },
  defaultVariants: { variant: "default" },
});

export function Badge({ className, variant, ...props }: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
