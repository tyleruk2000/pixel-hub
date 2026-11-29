import { createContext, useContext } from "react";
import type { Api } from "../api/endpoints";

export interface ApiContextValue {
  readonly api: Api;
  /** Forget the session locally and show the login screen. */
  readonly signedOut: () => void;
}

export const ApiContext = createContext<ApiContextValue | null>(null);

export function useApi(): ApiContextValue {
  const value = useContext(ApiContext);
  if (!value) throw new Error("useApi outside ApiContext");
  return value;
}
