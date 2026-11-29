import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";

export default function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ username: "", email: "", password: "", password_confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const update = (key: keyof typeof form) => (event: React.ChangeEvent<HTMLInputElement>) =>
    setForm((current) => ({ ...current, [key]: event.target.value }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (form.password !== form.password_confirm) {
      setError("The two passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await register({ ...form, username: form.username.trim(), email: form.email.trim() });
      navigate("/", { replace: true });
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-surface px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-semibold text-ink">Create your account</h1>
          <p className="mt-1 text-sm text-slate-500">New accounts are created with the viewer role until an admin promotes them.</p>
        </div>
        <form onSubmit={submit} className="card space-y-4 p-6">
          {error ? <p className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p> : null}
          <div>
            <label className="label" htmlFor="username">Username</label>
            <input id="username" className="input" required value={form.username} onChange={update("username")} />
          </div>
          <div>
            <label className="label" htmlFor="email">Email</label>
            <input id="email" className="input" type="email" required value={form.email} onChange={update("email")} />
          </div>
          <div>
            <label className="label" htmlFor="password">Password</label>
            <input id="password" className="input" type="password" required value={form.password} onChange={update("password")} />
          </div>
          <div>
            <label className="label" htmlFor="confirm">Confirm password</label>
            <input id="confirm" className="input" type="password" required value={form.password_confirm} onChange={update("password_confirm")} />
          </div>
          <button type="submit" className="btn-primary w-full" disabled={busy}>{busy ? "Creating..." : "Create account"}</button>
          <p className="text-center text-sm text-slate-500">
            Already registered? <Link className="font-medium text-brand-600 hover:underline" to="/login">Sign in</Link>
          </p>
        </form>
      </div>
    </div>
  );
}
