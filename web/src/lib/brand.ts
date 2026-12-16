// The product name and copy come from the server (config.yaml `branding`, env APP_NAME).
// These defaults are used only until /api/config has loaded.
export const DEFAULT_BRAND = {
  name: "Signalbox",
  tagline: "Say it once. It routes the rest.",
  description: "A bring-your-own-key AI assistant that works out what you mean before it answers.",
};
export type Brand = typeof DEFAULT_BRAND;
