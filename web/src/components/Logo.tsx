import { useEffect, useState } from "react";
import type { Brand } from "@/lib/brand";
import { cn } from "@/lib/utils";

function useIsDark() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    const mo = new MutationObserver(() => setDark(document.documentElement.classList.contains("dark")));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => mo.disconnect();
  }, []);
  return dark;
}

/** True when the header must sit on a navy strip: an official logo exists, but no light-background version. */
export function useNeedsNavyStrip(brand: Brand) {
  const dark = useIsDark();
  return !dark && !!brand.logo?.dark && !brand.logo?.light;
}

/**
 * The official Momentuum blue logo, used exactly as supplied in design/brand/ (never redrawn or recoloured).
 * Until a logo file is supplied, a plain text wordmark is shown as a placeholder: no invented mark.
 */
export function Logo({ brand, className, showProduct = true, onNavy = false }: { brand: Brand; className?: string; showProduct?: boolean; onNavy?: boolean }) {
  const dark = useIsDark();
  const src = dark || onNavy ? brand.logo?.dark : (brand.logo?.light ?? null);
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-3", className)}>
      {src ? (
        <img src={src} alt={brand.logo_alt} className="mb-logo h-[60px] w-auto max-w-[188px] shrink-0 md:h-[72px]" />
      ) : (
        <span className="shrink-0 text-[1.35rem] font-semibold leading-none tracking-tight md:text-[1.5rem]" aria-label={brand.logo_alt}>
          {brand.name}
        </span>
      )}
      {showProduct && (
        <span className="hidden min-w-0 items-center gap-3 sm:inline-flex">
          <span aria-hidden className="h-6 w-px bg-current opacity-30" />
          <span className="truncate text-sm font-semibold opacity-90 md:text-base">{brand.product}</span>
        </span>
      )}
    </span>
  );
}

/** Small square for the assistant avatar: the official icon if supplied, otherwise a navy tile with the accent rule. */
export function BrandTile({ brand, className }: { brand: Brand; className?: string }) {
  if (brand.logo?.icon) return <img src={brand.logo.icon} alt="" className={cn("size-7 shrink-0 rounded-md", className)} />;
  return (
    <span aria-hidden className={cn("flex size-7 shrink-0 items-end rounded-lg bg-mb-navy p-1.5 ring-1 ring-white/15", className)}>
      <span className="mb-rule w-full" />
    </span>
  );
}
