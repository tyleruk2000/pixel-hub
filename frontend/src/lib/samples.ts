export const sampleProfiles = [
  ["lcd-800x480", "LCD · 800 × 480"],
  ["led-128x64", "LED · 128 × 64"],
  ["led-64x32", "LED · 64 × 32"],
  ["eink-792x272", "E-paper · 792 × 272"],
  ["amoled-240x536", "Portrait · 240 × 536"],
] as const;

export function sampleProfile(search: string, fallback = "lcd-800x480") {
  const id = new URLSearchParams(search).get("profile");
  return sampleProfiles.find(([value]) => value === id)?.[0] ?? fallback;
}
