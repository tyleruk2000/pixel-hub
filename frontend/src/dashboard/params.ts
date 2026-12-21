import type { Theme } from "./model";
import { THEMES } from "./themes";

export interface DisplayParams {
  readonly id: string;
  readonly token: string | null;
  readonly kiosk: boolean;
  readonly page: number;
  readonly theme: Theme | null;
}

export function displayParams(id: string | undefined, search: string): DisplayParams {
  const query = new URLSearchParams(search);
  const theme = query.get("theme");
  return {
    id: id ?? "default",
    token: query.get("token"),
    kiosk: query.get("kiosk") === "1",
    page: Math.max(0, Number(query.get("page") ?? "1") - 1) || 0,
    theme: THEMES.some((t) => t.id === theme) ? (theme as Theme) : null,
  };
}
