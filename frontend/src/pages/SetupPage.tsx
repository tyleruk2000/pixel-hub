import { useEffect, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import type { GeneralSettings } from "../api/types";
import { GeneralForm } from "../components/GeneralForm";
import { Button, Field, Notice, TextInput } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { AuthLayout } from "./AuthLayout";

const MIN_PASSWORD = 8;

function Steps({ step }: { readonly step: 1 | 2 }) {
  return (
    <ol className="mb-5 grid grid-cols-2 gap-px bg-hairline font-mono text-[10.5px] uppercase tracking-[0.14em]">
      {["Claim device", "Place & time"].map((label, i) => (
        <li key={label} aria-current={step === i + 1 ? "step" : undefined} className={`bg-panel-900 px-3 py-2 ${step === i + 1 ? "text-amber" : step > i + 1 ? "text-green" : "text-ink-faint"}`}>
          {i + 1} · {label}
        </li>
      ))}
    </ol>
  );
}

/** First run: prove presence with the code on the display, choose a password, set place and time. */
export function SetupPage({ onDone, onAuthenticated }: { readonly onDone: () => void; readonly onAuthenticated: () => void }) {
  const [step, setStep] = useState<1 | 2>(1);
  useEffect(() => {
    document.title = "Set up · PixelHub";
  }, []);
  return (
    <AuthLayout kicker="First-run setup" title={step === 1 ? "Claim this PixelHub" : "Where is this display?"}>
      <Steps step={step} />
      {step === 1 ? (
        <ClaimStep
          onClaimed={() => {
            onAuthenticated();
            setStep(2);
          }}
        />
      ) : (
        <PlaceStep onDone={onDone} />
      )}
    </AuthLayout>
  );
}

function ClaimStep({ onClaimed }: { readonly onClaimed: () => void }) {
  const { api } = useApi();
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!code.trim()) local.code = "Enter the code shown on the display.";
    if (password.length < MIN_PASSWORD) local.password = `At least ${MIN_PASSWORD} characters.`;
    else if (password !== confirm) local.confirm = "The passwords do not match.";
    setErrors(local);
    setFailure(null);
    if (Object.keys(local).length) return;
    setBusy(true);
    api.setup(code, password).then(onClaimed, (e: unknown) => {
      setBusy(false);
      if (!(e instanceof ApiError)) return;
      if (e.status === 401) setErrors({ code: "That code is not correct. Check the display." });
      else if (e.status === 409) setFailure("Setup has already been completed. Reload to log in.");
      else {
        setErrors({ ...e.fieldErrors });
        setFailure(e.message);
      }
    });
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4">
      <p className="text-sm leading-relaxed text-ink-dim">
        The LED display (and the server log) shows a one-time <span className="text-amber">setup code</span>. Enter it
        to prove you are next to the device, then choose the admin password.
      </p>
      <Field label="Setup code" htmlFor="code" error={errors.code} hint="Letters and digits; dashes and case do not matter.">
        <TextInput
          id="code"
          autoFocus
          autoComplete="one-time-code"
          autoCapitalize="characters"
          spellCheck={false}
          placeholder="XXXX-XXXX"
          value={code}
          invalid={Boolean(errors.code)}
          aria-describedby={errors.code ? "code-error" : "code-hint"}
          onChange={(e) => {
            setCode(e.target.value);
          }}
          className="h-12 w-full rounded-xs border border-hairline bg-panel-950 px-3 font-mono text-lg tracking-[0.3em] text-amber uppercase placeholder:text-ink-faint focus:border-amber-dim focus:outline-none"
        />
      </Field>
      <Field label="New admin password" htmlFor="new-password" error={errors.password} hint={`At least ${MIN_PASSWORD} characters.`}>
        <TextInput
          id="new-password"
          type="password"
          autoComplete="new-password"
          value={password}
          invalid={Boolean(errors.password)}
          onChange={(e) => {
            setPassword(e.target.value);
          }}
        />
      </Field>
      <Field label="Repeat password" htmlFor="confirm-password" error={errors.confirm}>
        <TextInput
          id="confirm-password"
          type="password"
          autoComplete="new-password"
          value={confirm}
          invalid={Boolean(errors.confirm)}
          onChange={(e) => {
            setConfirm(e.target.value);
          }}
        />
      </Field>
      {failure && <Notice tone="error">{failure}</Notice>}
      <Button type="submit" variant="primary" busy={busy} className="w-full">
        Claim and continue
      </Button>
    </form>
  );
}

function PlaceStep({ onDone }: { readonly onDone: () => void }) {
  const { api } = useApi();
  const { resource } = useResource<GeneralSettings>(() => api.general(), "general");
  if (resource.status === "loading") return <p className="text-sm text-ink-faint">Loading…</p>;
  if (!resource.data) return <Notice tone="error">{resource.error.message}</Notice>;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm leading-relaxed text-ink-dim">
        Apps use these for local time, weather and sky data. You can change them later in Settings.
      </p>
      <GeneralForm
        initial={resource.data}
        onSaved={onDone}
        submitLabel="Finish"
        secondary={
          <Button variant="ghost" onClick={onDone}>
            Skip for now
          </Button>
        }
      />
    </div>
  );
}
