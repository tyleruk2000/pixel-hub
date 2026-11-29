import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";

export type Resource<T> =
  | { readonly status: "loading"; readonly data: null; readonly error: null }
  | { readonly status: "ready"; readonly data: T; readonly error: null }
  | { readonly status: "error"; readonly data: T | null; readonly error: ApiError };

export interface ResourceHandle<T> {
  readonly resource: Resource<T>;
  /** Fetch again; keeps showing the current data meanwhile. */
  readonly reload: () => void;
  /** Replace the data locally (after a write returned the new value). */
  readonly set: (data: T) => void;
}

const LOADING = { status: "loading", data: null, error: null } as const;

function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(0, error instanceof Error ? error.message : String(error));
}

/**
 * Loads `load()` on mount and whenever `key` changes, optionally polling every
 * `pollMs` while the page is visible. Results for an old key are discarded.
 */
export function useResource<T>(load: () => Promise<T>, key: string, pollMs?: number): ResourceHandle<T> {
  const [state, setState] = useState<{ key: string; resource: Resource<T> }>({ key, resource: LOADING });
  const loader = useRef(load);
  const generation = useRef(0);

  useEffect(() => {
    loader.current = load;
  });

  const fetchFor = useCallback((forKey: string) => {
    const mine = ++generation.current;
    loader.current().then(
      (data) => {
        if (mine === generation.current) setState({ key: forKey, resource: { status: "ready", data, error: null } });
      },
      (error: unknown) => {
        if (mine === generation.current)
          setState((current) => ({
            key: forKey,
            resource: { status: "error", data: current.key === forKey ? current.resource.data : null, error: asApiError(error) },
          }));
      },
    );
  }, []);

  useEffect(() => {
    fetchFor(key);
    if (!pollMs) return;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") fetchFor(key);
    }, pollMs);
    return () => {
      window.clearInterval(id);
      generation.current += 1;
    };
  }, [key, pollMs, fetchFor]);

  const reload = useCallback(() => {
    fetchFor(key);
  }, [fetchFor, key]);

  const set = useCallback(
    (data: T) => {
      generation.current += 1;
      setState({ key, resource: { status: "ready", data, error: null } });
    },
    [key],
  );

  return { resource: state.key === key ? state.resource : LOADING, reload, set };
}
