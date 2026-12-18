import { createContext, useContext } from "react";
import type { DisplayTarget } from "../api/types";
import type { BrowserScreen } from "../dashboard/model";
import type { ResourceHandle } from "./useResource";

export type Screen = DisplayTarget | BrowserScreen;

export interface Screens {
  readonly selected: Screen | undefined;
  readonly id: string;
  readonly targets: ResourceHandle<DisplayTarget[]>;
  readonly browsers: ResourceHandle<BrowserScreen[]>;
  readonly choose: (id: string) => void;
  readonly updated: (target: DisplayTarget) => void;
}

export const ScreensContext = createContext<Screens | null>(null);

export function useScreens(): Screens {
  const screens = useContext(ScreensContext);
  if (!screens) throw new Error("Missing screen context");
  return screens;
}
