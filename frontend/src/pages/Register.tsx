import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";

export default function Register() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const { setUser } = useAuth();
  const navigate = useNavigate();
  const [valid, setValid] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) return setValid(false);
    api.inviteValid(token).then((r) => setValid(r.valid), () => setValid(false));
  }, [token]);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const password = String(form.get("password"));
    if (password !== String(form.get("password2"))) return setError("Passwords do not match.");
    setBusy(true);
    setError(null);
    try {
      setUser(await api.register(token, String(form.get("username")), password));
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setBusy(false);
    }
  }

  if (valid === null) return <p className="muted">Checking invite…</p>;
  if (!valid)
    return (
      <main className="card">
        <h1>Invite not valid</h1>
        <p>This invite link is invalid, expired or already used. Ask for a new one.</p>
      </main>
    );

  return (
    <main className="card">
      <h1>Create your account</h1>
      <form onSubmit={onSubmit}>
        <label>
          Username
          <input name="username" autoComplete="username" required autoFocus />
        </label>
        <label>
          Password (min. 10 characters)
          <input name="password" type="password" autoComplete="new-password" minLength={10} required />
        </label>
        <label>
          Repeat password
          <input name="password2" type="password" autoComplete="new-password" minLength={10} required />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <button disabled={busy}>Register</button>
      </form>
    </main>
  );
}
