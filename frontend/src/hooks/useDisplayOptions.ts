import { useCallback, useEffect, useState } from "react";
import { parseOptions, serializeOptions, type DisplayOptions } from "../lib/options";

/** View options initialised from, and mirrored back into, the page URL. */
export function useDisplayOptions(): [DisplayOptions, (patch: Partial<DisplayOptions>) => void] {
  const [options, setOptions] = useState(() => parseOptions(window.location.search));

  useEffect(() => {
    const { pathname, search, hash } = window.location;
    const next = serializeOptions(search, options);
    if (next !== search) window.history.replaceState(window.history.state, "", pathname + next + hash);
  }, [options]);

  const update = useCallback((patch: Partial<DisplayOptions>) => {
    setOptions((current) => ({ ...current, ...patch }));
  }, []);

  return [options, update];
}
