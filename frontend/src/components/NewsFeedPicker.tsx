import { useId } from "react";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import type { FormValue, FormValues } from "../lib/schemaForm";
import { Button, Field, Select } from "./ui";

export function NewsFeedPicker({ values, onChange, disabled }: {
  readonly values: FormValues;
  readonly onChange: (name: string, value: FormValue) => void;
  readonly disabled: boolean;
}) {
  const id = useId();
  const { api } = useApi();
  const { resource } = useResource(async () => {
    const { sources } = await api.sources();
    return sources.sources.filter((source) => source.kind === "rss").map(({ id, name }) => ({ id, name }));
  }, "saved-news-feeds");
  const feeds = resource.data ?? [];
  const selected = !values.hacker_news && feeds.find((feed) => feed.id === values.source);
  const prompt = resource.status === "loading" ? "Loading feeds…"
    : resource.error ? "Could not load feeds"
    : !feeds.length ? "No saved feeds yet"
    : values.hacker_news ? "Hacker News is on"
    : values.source && !selected ? "Custom source ID" : "Choose a feed";

  return (
    <Field label="Saved RSS or Atom feed" htmlFor={id} hint={<>
      <a href="/settings#sources" className="text-amber hover:underline">Manage feeds</a>
      {" in Settings → Custom sources."}
      {values.hacker_news && " Choosing a feed turns off Hacker News."}
    </>}>
      <Select id={id} aria-describedby={`${id}-hint`} disabled={disabled || !feeds.length}
        value={selected ? selected.id : ""} onChange={(event) => {
          onChange("source", event.target.value);
          if (values.hacker_news) onChange("hacker_news", false);
        }}>
        <option value="" disabled>{prompt}</option>
        {feeds.map((feed) => <option key={feed.id} value={feed.id}>{feed.name} · {feed.id}</option>)}
      </Select>
      {selected && values.expression && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs text-ink-dim">Use headlines to clear your custom expression.</span>
          <Button size="sm" disabled={disabled} onClick={() => { onChange("expression", ""); }}>Use headlines</Button>
        </div>
      )}
    </Field>
  );
}
