import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));

export default function Remediation() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [risks, setRisks] = useState<Row[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ risk_id: "", action: "", responsible_role: "", verification_requirement: "" });

  const load = async () => {
    setError(null);
    try {
      const [plans, open] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/remediation-plans`, { query: { limit: 100 } }),
        api<Page<Row>>(`/projects/${id}/risks`, { query: { limit: 100 } }),
      ]);
      setRows(plans.items);
      setRisks(open.items.filter((row) => !["closed", "accepted", "mitigated"].includes(String(row.status))));
    } catch (cause) { setError(errorMessage(cause)); }
  };

  useEffect(() => { void load(); }, [id]);

  const submit = async () => {
    setBusy(true);
    try {
      await api<Row>(`/risks/${form.risk_id}/remediation`, {
        method: "POST",
        body: {
          action: form.action,
          responsible_role: form.responsible_role,
          verification_requirement: form.verification_requirement,
        },
      });
      toast.push("success", "Remediation task recorded.");
      setForm({ risk_id: "", action: "", responsible_role: "", verification_requirement: "" });
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Remediation" subtitle="Recommendations only. TransitionProof never changes infrastructure." />
      <ProjectNav />

      {canWrite && risks.length > 0 ? (
        <Card className="mb-4 p-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="risk">Risk</label>
              <select id="risk" className="input" value={form.risk_id} onChange={(event) => setForm({ ...form, risk_id: event.target.value })}>
                <option value="">Select a risk...</option>
                {risks.map((risk) => <option key={String(risk.id)} value={String(risk.id)}>{String(risk.risk_name)} (P{String(risk.priority ?? "?")})</option>)}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="role">Responsible role</label>
              <input id="role" className="input" value={form.responsible_role} onChange={(event) => setForm({ ...form, responsible_role: event.target.value })} placeholder="Platform engineer" />
            </div>
            <div className="sm:col-span-2">
              <label className="label" htmlFor="action">Recommended action</label>
              <input id="action" className="input" value={form.action} onChange={(event) => setForm({ ...form, action: event.target.value })} />
            </div>
            <div className="sm:col-span-2">
              <label className="label" htmlFor="verify">How the fix is verified</label>
              <input id="verify" className="input" value={form.verification_requirement} onChange={(event) => setForm({ ...form, verification_requirement: event.target.value })} placeholder="Re-run security.tls_enabled and reach PASSED" />
            </div>
          </div>
          <button type="button" className="btn-primary mt-3" onClick={() => void submit()} disabled={busy || !form.risk_id || !form.action.trim() || !form.responsible_role.trim() || !form.verification_requirement.trim()}>
            {busy ? "Saving..." : "Add task"}
          </button>
        </Card>
      ) : null}

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      <Card>
        {rows === null ? <SkeletonRows rows={4} /> : rows.length === 0 ? (
          <EmptyState title="No remediation tasks" description="Run a risk assessment first; each plan records action, owner role and the check that proves the fix." />
        ) : (
          <Table headers={["Risk", "Priority", "Action", "Owner role", "Verified by", "Status", "Created"]}>
            {rows.map((row) => (
              <tr key={String(row.id)} className="hover:bg-slate-50">
                <td className="td font-medium text-ink">{text(row.risk_name)}</td>
                <td className="td">P{text(row.priority)}</td>
                <td className="td max-w-[260px]">{text(row.action)}</td>
                <td className="td">{text(row.responsible_role)}</td>
                <td className="td max-w-[260px] text-xs text-slate-500">{text(row.verification_requirement)}</td>
                <td className="td"><Badge value={String(row.status ?? "open")} /></td>
                <td className="td whitespace-nowrap">{formatDateTime(String(row.created_at ?? ""))}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <p className="mt-3 text-xs text-slate-500">Statuses follow the risk they belong to: {["open", "assigned", "in_progress", "mitigated", "closed", "accepted"].map(humanise).join(", ")}.</p>
    </>
  );
}
