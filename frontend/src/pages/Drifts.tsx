import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, ConfirmDialog, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));

export default function Drifts() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [summary, setSummary] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [action, setAction] = useState<{ row: Row; status: string } | null>(null);
  const [note, setNote] = useState("");

  const load = async () => {
    setError(null);
    try {
      const [list, sum] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/drifts`, { query: { limit: 100 } }),
        api<Record<string, unknown>>(`/projects/${id}/drift-summary`),
      ]);
      setRows(list.items);
      setSummary(sum);
    } catch (cause) { setError(errorMessage(cause)); }
  };

  useEffect(() => { void load(); }, [id]);

  const detect = async () => {
    setBusy(true);
    try {
      const result = await api<Record<string, unknown>>(`/projects/${id}/drift-detection`, { method: "POST", body: {} });
      toast.push("success", `Detection complete: ${text(result.created)} new, ${text(result.reused)} already known.`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const apply = async () => {
    if (!action) return;
    setBusy(true);
    try {
      await api<Row>(`/drifts/${action.row.id}`, {
        method: "PUT",
        body: { status: action.status, resolution_note: note || null },
      });
      toast.push("success", "Drift updated.");
      setAction(null);
      setNote("");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const severity = (summary?.by_severity ?? {}) as Record<string, number>;

  return (
    <>
      <PageHeader
        title="Configuration drift"
        subtitle="Every difference between the expected and actual documents, with the rule that decided its severity."
        actions={canWrite ? <button type="button" className="btn-primary" onClick={() => void detect()} disabled={busy}>{busy ? "Running..." : "Run detection"}</button> : undefined}
      />
      <ProjectNav />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Stat label="Open" value={text(summary?.open_count ?? 0)} />
        <Stat label="Critical" value={text(severity.critical ?? 0)} tone={(severity.critical ?? 0) > 0 ? "text-rose-600" : ""} />
        <Stat label="High" value={text(severity.high ?? 0)} />
        <Stat label="Medium" value={text(severity.medium ?? 0)} />
        <Stat label="Low" value={text(severity.low ?? 0)} />
      </div>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      <Card>
        {rows === null ? <SkeletonRows rows={5} /> : rows.length === 0 ? (
          <EmptyState title="No differences recorded" description="Run detection once both an expected and an actual snapshot exist for the same configuration name." />
        ) : (
          <Table headers={["Path", "Type", "Severity", "Expected", "Actual", "Why", "Status", "Detected", ""]}>
            {rows.map((row) => (
              <tr key={String(row.id)} className="hover:bg-slate-50">
                <td className="td font-mono text-xs">{text(row.configuration_path)}</td>
                <td className="td">{humanise(text(row.drift_type))}</td>
                <td className="td"><Badge value={String(row.severity ?? "")} /></td>
                <td className="td font-mono text-xs">{text(row.expected_value)}</td>
                <td className="td font-mono text-xs">{text(row.actual_value)}</td>
                <td className="td max-w-[220px] text-xs text-slate-500">{text(row.severity_reason)}</td>
                <td className="td"><Badge value={String(row.status ?? "")} /></td>
                <td className="td whitespace-nowrap">{formatDateTime(String(row.detected_at ?? ""))}</td>
                <td className="td">
                  {canWrite && ["new", "acknowledged", "in_progress"].includes(String(row.status)) ? (
                    <div className="flex gap-1">
                      <button type="button" className="btn-ghost" onClick={() => setAction({ row, status: "acknowledged" })}>Ack</button>
                      <button type="button" className="btn-ghost" onClick={() => setAction({ row, status: "resolved" })}>Resolve</button>
                      <button type="button" className="btn-ghost" onClick={() => setAction({ row, status: "accepted_risk" })}>Accept</button>
                    </div>
                  ) : null}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <ConfirmDialog
        open={action !== null}
        title={action ? `Mark as ${humanise(action.status)}` : "Update drift"}
        message="A note of at least 10 characters is required to resolve or accept a drift. Detection never reopens a settled record."
        confirmLabel="Save"
        busy={busy}
        onCancel={() => setAction(null)}
        onConfirm={() => void apply()}
      />
      {action && ["resolved", "accepted_risk"].includes(action.status) ? (
        <div className="mt-3">
          <Card className="p-4">
            <label className="label" htmlFor="note">Reason</label>
            <textarea id="note" className="input min-h-[80px]" value={note} onChange={(event) => setNote(event.target.value)} />
          </Card>
        </div>
      ) : null}
    </>
  );
}
