import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function Badge({ className, ...props }: ComponentProps<"span">) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border border-[var(--line)] bg-white px-2 py-0.5 text-[11px] font-medium tracking-wide text-[var(--ink-soft)]",
        className,
      )}
      {...props}
    />
  );
}
