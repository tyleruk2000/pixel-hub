import type { FormValue, FormValues } from "./schemaForm";

export function choice(value: FormValue | undefined) {
  return typeof value === "string" ? value.replace(/^"|"$/g,"") : "";
}
export function artworkUrl(base:string, values:FormValues, fields:string[]) {
  const params = new URLSearchParams();
  for (const key of fields) {
    const value = choice(values[key]);
    if (value) params.set(key,value);
  }
  return base + "?" + params.toString();
}
