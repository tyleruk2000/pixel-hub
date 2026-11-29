/** Choose a tile's source: an MQTT topic, a Home Assistant entity or a custom source. */

import { useEffect, useState } from "react";
import type { CustomSource, Entity, SourceRef } from "../../api/integrations";
import { useApi } from "../../hooks/useApi";
import { errorText } from "../../lib/integrations";
import { Field, Notice, Select, TextInput } from "../ui";


const KINDS: readonly { readonly kind: SourceRef["kind"]; readonly label: string }[] = [
  { kind: "mqtt", label: "MQTT topic" },
  { kind: "homeassistant", label: "Home Assistant" },
  { kind: "custom", label: "Custom source" },
];

export function SourcePicker({
  value,
  onChange,
  sources,
  topics,
  error,
  idPrefix,
}: {
  readonly value: SourceRef;
  readonly onChange: (next: SourceRef) => void;
  readonly sources: readonly CustomSource[];
  readonly topics: readonly string[];
  readonly error: string | undefined;
  readonly idPrefix: string;
}) {
  return (
    <div className="flex flex-col gap-2">
      <div role="radiogroup" aria-label="Source type" className="grid grid-cols-3 gap-1">
        {KINDS.map(({ kind, label }) => {
          const selected = value.kind === kind;
          return (
            <button
              key={kind}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => {
                if (selected) return;
                if (kind === "mqtt") onChange({ kind, topic: "" });
                else if (kind === "homeassistant") onChange({ kind, entity_id: "" });
                else onChange({ kind, source: sources[0]?.id ?? "" });
              }}
              className={`h-9 rounded-xs border px-2 font-mono text-[10px] uppercase tracking-[0.1em] ${
                selected ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-800 text-ink-faint hover:text-ink-dim"
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>
      {value.kind === "mqtt" && (
        <Field label="Topic" htmlFor={`${idPrefix}-topic`} error={error} hint="Exact topic. The MQTT inspector in Settings lists what is being published.">
          <TextInput
            id={`${idPrefix}-topic`}
            value={value.topic}
            list={`${idPrefix}-topics`}
            placeholder="home/outdoor/temperature"
            spellCheck={false}
            autoCapitalize="off"
            invalid={Boolean(error)}
            onChange={(e) => {
              onChange({ kind: "mqtt", topic: e.target.value.trim() });
            }}
          />
          <datalist id={`${idPrefix}-topics`}>
            {topics.map((t) => (
              <option key={t} value={t} />
            ))}
          </datalist>
        </Field>
      )}
      {value.kind === "homeassistant" && (
        <EntityPicker
          idPrefix={idPrefix}
          value={value.entity_id}
          error={error}
          onChange={(entity_id) => {
            onChange({ kind: "homeassistant", entity_id });
          }}
        />
      )}
      {value.kind === "custom" &&
        (sources.length === 0 ? (
          <Notice tone="info">No custom sources yet: add one under Settings → Custom sources.</Notice>
        ) : (
          <Field label="Source" htmlFor={`${idPrefix}-custom`} error={error}>
            <Select
              id={`${idPrefix}-custom`}
              value={value.source}
              onChange={(e) => {
                onChange({ kind: "custom", source: e.target.value });
              }}
            >
              {!sources.some((s) => s.id === value.source) && <option value={value.source}>{value.source || "Choose…"}</option>}
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.kind})
                </option>
              ))}
            </Select>
          </Field>
        ))}
    </div>
  );
}

function EntityPicker({
  value,
  onChange,
  error,
  idPrefix,
}: {
  readonly value: string;
  readonly onChange: (entityId: string) => void;
  readonly error: string | undefined;
  readonly idPrefix: string;
}) {
  const { api } = useApi();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<readonly Entity[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!query.trim()) return;
    let cancelled = false;
    const id = window.setTimeout(() => {
      api.entities(query.trim()).then(
        (found) => {
          if (!cancelled) {
            setResults(found);
            setProblem(null);
          }
        },
        (e: unknown) => {
          if (!cancelled) setProblem(errorText(e));
        },
      );
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(id);
    };
  }, [api, query]);

  return (
    <div className="flex flex-col gap-2">
      <Field label="Entity" htmlFor={`${idPrefix}-entity`} error={error}>
        <TextInput
          id={`${idPrefix}-entity`}
          value={value}
          placeholder="sensor.outdoor_temperature"
          spellCheck={false}
          autoCapitalize="off"
          invalid={Boolean(error)}
          onChange={(e) => {
            onChange(e.target.value.trim());
          }}
        />
      </Field>
      <TextInput
        aria-label="Search entities"
        type="search"
        value={query}
        placeholder="Search Home Assistant: temperature, solar…"
        onChange={(e) => {
          setQuery(e.target.value);
          if (!e.target.value.trim()) setResults(null);
        }}
      />
      {problem && <Notice tone="error">{problem}</Notice>}
      {results && query.trim() && (
        <ul className="max-h-56 divide-y divide-hairline overflow-y-auto rounded-xs border border-hairline bg-panel-950">
          {results.length === 0 ? (
            <li className="px-3 py-2 text-sm text-ink-faint">No matching entities (is Home Assistant connected?).</li>
          ) : (
            results.map((entity) => (
              <li key={entity.entity_id}>
                <button
                  type="button"
                  onClick={() => {
                    onChange(entity.entity_id);
                    setQuery("");
                    setResults(null);
                  }}
                  className="flex w-full items-baseline justify-between gap-3 px-3 py-2 text-left hover:bg-panel-800"
                >
                  <span className="min-w-0">
                    <span className="block truncate text-sm text-ink">{entity.name}</span>
                    <span className="block truncate font-mono text-[11px] text-ink-faint">{entity.entity_id}</span>
                  </span>
                  <span className="shrink-0 font-mono text-xs text-amber">
                    {entity.state}
                    {entity.unit ? ` ${entity.unit}` : ""}
                  </span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
