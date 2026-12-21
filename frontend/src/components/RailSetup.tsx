import { Notice } from "./ui";

export function RailSetup({ local }: { readonly local: boolean }) {
  return (
    <Notice className={local ? "mt-4" : "mb-4"}>
      <p>Enter station codes below, for example WNT for Wandsworth Town.
        {local && " Saving changes the stations on this display only."}</p>
      <p className="mt-2">The API key and data mode are shared across all displays.
        {" "}Choose Simulated under{" "}
        <a href="/settings#data" className="text-amber hover:underline">Data sources</a> to try it without a key.
      </p>
      <p className="mt-2">For real departures,{" "}
        <a href="/settings?credential=rdm_ldb_api_key#credentials" className="text-amber hover:underline">Set up rail API key</a>,
        then choose Live for Rail Data Marketplace.
      </p>
    </Notice>
  );
}
