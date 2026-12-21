import { useEffect } from "react";

// Multiple editors can be open together, e.g. device settings and a per-app draft.
const drafts = new Set<symbol>();

export function confirmDiscard(): boolean {
  return !drafts.size || window.confirm("Discard unsaved changes and leave this screen?");
}

export function useUnsavedChanges(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const key = Symbol();
    drafts.add(key);
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => {
      drafts.delete(key);
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty]);
}
