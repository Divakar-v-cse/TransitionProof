import { useState } from "react";
import type { FormEvent } from "react";
import { errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime } from "../lib/format";
import { Card, Field, PageHeader, useToast } from "../components/ui";

export default function Profile() {
  const { user, reload } = useAuth();
  const toast = useToast();
  const [busy, setBusy] = useState(false);

  const refresh = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      await reload();
      toast.push("success", "Profile reloaded from the server.");
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Profile" subtitle="Your account as the backend reports it. Nothing here is stored in the browser." />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <dl className="grid gap-4 sm:grid-cols-2">
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Username</dt>
              <dd className="mt-1 text-sm font-medium text-ink">{user?.username ?? "-"}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Email</dt>
              <dd className="mt-1 text-sm text-ink">{user?.email ?? "-"}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Role</dt>
              <dd className="mt-1 text-sm text-ink">{user?.role ?? "-"}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Status</dt>
              <dd className="mt-1 text-sm text-ink">{user?.is_active ? "Active" : "Disabled"}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Member since</dt>
              <dd className="mt-1 text-sm text-ink">{formatDateTime(user?.created_at)}</dd>
            </div>
          </dl>
          <form onSubmit={refresh} className="mt-6 border-t border-slate-200 pt-4">
            <button type="submit" className="btn-ghost" disabled={busy}>{busy ? "Refreshing..." : "Refresh from server"}</button>
          </form>
        </Card>
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-ink">What your role allows</h2>
          <ul className="mt-3 space-y-2 text-sm text-slate-600">
            <li><span className="font-medium text-ink">viewer</span> - read every project you can see. No writes.</li>
            <li><span className="font-medium text-ink">engineer</span> - upload evidence, execute verifications, run drift and risk assessment, record remediation progress.</li>
            <li><span className="font-medium text-ink">admin</span> - everything an engineer can do, plus manual verification overrides, accepting or closing risks, and user management.</li>
          </ul>
          <p className="mt-4 text-xs text-slate-500">
            The backend enforces these rules. Hiding a button here is convenience, not security.
          </p>
        </Card>
      </div>
      <div className="mt-4">
        <Card className="p-5">
          <Field label="Change password" hint="Not implemented yet: the backend has no password-change endpoint in this iteration.">
            <input className="input" disabled placeholder="Unavailable" />
          </Field>
        </Card>
      </div>
    </>
  );
}
