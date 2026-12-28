import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise, scoreTone } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, Modal, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));
const STATUSES = ["open", "assigned", "in_progress", "mitigated", "closed", "accepted"];

export default function Risks() {
  const { id } = useParams();
  const { canWrite, isAdmin } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [summary, setSummary] = useState<Row | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState<{ row: Row; status: string; assignee: string; note: string } | null>(null);
  const [level, setLevel] = useState("");

  const load = async () => {
    setError(null);
    try {
      const [list, sum] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/risks`, { query: { limit: 100, level: level || undefined } }),
        api<Row>(`/projects/${id}/risk-summary`),
      ]);
      setRows(list.items);
      setSummary(sum);
    } catch (cause) { setError(errorMessage(cause)); }
  };

  useEffect(() => { void load(); }, [id, level]);

  const assess = async () => {
    setBusy(true);
    try {
      const result = await api<Row>(`/projects/${id}/risk-assessment`, { method: "POST", body: {} });
      toast.push("success", `Assessment complete: ${text(result.created)} new, ${text(result.refreshed)} refreshed, ${text(result.unchanged)} unchanged.`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const save = async () => {
    if (!edit) return;
    setBusy(true);
    try {
      await api<Row>(`/risks/${edit.row.id}`, {
        method: "PUT",
        body: {
          status: edit.status,
          assigned_to: edit.assignee ? Number(edit.assignee) : null,
          remarks: edit.note || null,
        },
      });
      toast.push("success", "Risk updated.");
      setEdit(null);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader
        title="Risks"
        subtitle="Every risk is derived from a named source: a failed check, missing evidence, or a serious drift. Score = probability x impact."
        actions={canWrite ? <button type="button" className="btn-primary" onClick={() => void assess()} disabled={busy}>{busy ? "Assessing..." : "Run assessment"}</button> : undefined}
      />
      <ProjectNav />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Total" value={text(summary?.total ?? 0)} />
        <Stat label="Open" value={text(summary?.open_count ?? 0)} />
        <Stat label="Open critical" value={text(summary?.open_critical ?? 0)} tone={(Number(summary?.open_critical ?? 0) > 0) ? "text-rose-600" : ""} />
        <Stat label="Highest open score" value={text(summary?.highest_open_score ?? "-")} tone={scoreTone(Number(summary?.highest_open_score ?? 0))} />
      </div>

      <div className="mb-3">
        <select className="input sm:max-w-[12rem]" aria-label="Filter by risk level" value={level} onChange={(event) => setLevel(event.target.value)}>
          <option value="">All levels</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
      </div>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      <Card>
        {rows === null ? <SkeletonRows rows={5} /> : rows.length === 0 ? (
          <EmptyState title="No risks recorded" description="Run an assessment after executing verifications or drift detection. A pending check is not a finding, so it produces no risk." />
        ) : (
          <Table headers={["Risk", "Category", "P", "I", "Score", "Level", "Status", "Detected", ""]}>
            {rows.map((row) => (
              <tr key={String(row.id)} className="hover:bg-slate-50">
                <td className="td">
                  <p className="font-medium text-ink">{text(row.risk_name)}</p>
                  <p className="text-xs text-slate-500">{text(row.source_type)}: {text(row.source_id)}</p>
                </td>
                <td className="td">{humanise(text(row.risk_category))}</td>
                <td className="td">{text(row.probability)}</td>
                <td className="td">{text(row.impact)}</td>
                <td className={`td font-semibold ${scoreTone(Number(row.risk_score ?? 0))}`}>{text(row.risk_score)}</td>
                <td className="td"><Badge value={String(row.risk_level ?? "")} /></td>
                <td className="td"><Badge value={String(row.status ?? "")} /></td>
                <td className="td whitespace-nowrap">{formatDateTime(String(row.detected_at ?? ""))}</td>
                <td className="td">
                  {canWrite ? (
                    <button type="button" className="btn-ghost" onClick={() => setEdit({ row, status: String(row.status ?? "open"), assignee: row.assigned_to ? String(row.assigned_to) : "", note: "" })}>Update</button>
                  ) : null}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Modal
        open={edit !== null}
        title="Update risk"
        onClose={() => setEdit(null)}
        footer={<><button type="button" className="btn-ghost" onClick={() => setEdit(null)}>Cancel</button><button type="button" className="btn-primary" onClick={() => void save()} disabled={busy}>{busy ? "Saving..." : "Save"}</button></>}
      >
        {edit ? (
          <div className="space-y-3">
            <p className="text-sm text-slate-600">{text(edit.row.risk_name)}</p>
            <div>
              <label className="label" htmlFor="rstatus">Status</label>
              <select id="rstatus" className="input" value={edit.status} onChange={(event) => setEdit({ ...edit, status: event.target.value })}>
                {STATUSES.map((item) => <option key={item} value={item}>{humanise(item)}</option>)}
              </select>
              {["accepted", "closed"].includes(edit.status) && !isAdmin ? (
                <p className="mt-1 text-xs text-rose-600">Accepting or closing a risk requires the admin role.</p>
              ) : null}
            </div>
            <div>
              <label className="label" htmlFor="assignee">Assign to user id</label>
              <input id="assignee" className="input" inputMode="numeric" value={edit.assignee} onChange={(event) => setEdit({ ...edit, assignee: event.target.value })} placeholder="e.g. 2" />
            </div>
            <div>
              <label className="label" htmlFor="rnote">Note</label>
              <textarea id="rnote" className="input min-h-[80px]" value={edit.note} onChange={(event) => setEdit({ ...edit, note: event.target.value })} />
            </div>
          </div>
        ) : null}
      </Modal>
    </>
  );
}
