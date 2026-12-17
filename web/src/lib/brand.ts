// Brand and product names come from the server (config.yaml `branding`, env APP_NAME / PRODUCT_NAME).
// These defaults are used only until /api/config has loaded.
export const DEFAULT_BRAND = {
  name: "Momentuum blue",
  product: "Intent Router",
  title: "Momentuum blue · Intent Router",
  tagline: "Say it once. It routes the rest.",
  description: "A bring-your-own-key AI assistant that works out what you mean before it answers.",
  logo_alt: "Momentuum blue, a Coforge Company",
  footer: "© 2026 Momentuum blue - A Coforge Company. Internal demo.",
  logo: { dark: null, light: null, icon: null } as { dark: string | null; light: string | null; icon: string | null },
};
export type Brand = typeof DEFAULT_BRAND;
