import { useEffect, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import { Button, Field, Notice, TextInput } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { AuthLayout } from "./AuthLayout";

export function LoginPage({ onLoggedIn }: { readonly onLoggedIn: () => void }) {
  const { api } = useApi();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Log in · PixelHub";
  }, []);

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!password) {
      setError("Enter the admin password.");
      return;
    }
    setBusy(true);
    setError(null);
    api.login(password).then(onLoggedIn, (e: unknown) => {
      setBusy(false);
      if (e instanceof ApiError) {
        setError(e.status === 401 ? "That password is not correct." : e.retryAfter ? `Too many attempts. Try again in ${Math.ceil(e.retryAfter)} s.` : e.message);
      }
    });
  };

  return (
    <AuthLayout kicker="Management" title="Log in">
      <form onSubmit={submit} noValidate className="flex flex-col gap-4">
        <Field label="Admin password" htmlFor="password" error={error ?? undefined}>
          <TextInput
            id="password"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={password}
            invalid={error !== null}
            aria-describedby={error ? "password-error" : undefined}
            onChange={(e) => {
              setPassword(e.target.value);
            }}
          />
        </Field>
        <Button type="submit" variant="primary" busy={busy} className="w-full">
          Log in
        </Button>
        <Notice>
          Forgot it? Run <code className="font-mono text-ink">pixelhub reset-password</code> on the device and restart
          PixelHub; it shows a new setup code.
        </Notice>
      </form>
    </AuthLayout>
  );
}
