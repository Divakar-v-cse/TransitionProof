import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, Field, Modal, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));

export default function Verifications() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [rules, setRules] = useState<Row[]>([]);
  const [summary, setSummary] = useState<Row | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ruleKey, setRuleKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<Row[] | null>(null);

  const load = async () => {
    setError(null);
    try {
      const [list, sum] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/verifications`, { query: { limit: 100 } }),
        api<Row>(`/projects/${id}/verification-summary`),
      ]);
      setRows(list.items);
      setSummary(sum);
    } catch (cause) { setError(errorMessage(cause)); }
  };

  useEffect(() => {
    void load();
    api<unknown>("/verification-rules")
      .then((data) => {
        const obj = (data ?? {}) as Record<string, unknown>;
        setRules(Array.isArray(data) ? (data as Row[]) : Array.isArray(obj.rules) ? (obj.rules as Row[]) : []);
      })
      .catch(() => setRules([]));
  }, [id]);

  const create = async () => {
    if (!ruleKey) return;
    setBusy(true);
    try {
      await api<Row>(`/projects/${id}/verifications`, { method: "POST", body: { rule_key: ruleKey } });
      toast.push("success", "Check registered. Execute it to get a verdict.");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const execute = async (row: Row) => {
    setBusy(true);
    try {
      const result = await api<Row>(`/verifications/${row.id}/execute`, { method: "POST" });
      toast.push(String(result.status) === "passed" ? "success" : "info", `Verdict: ${humanise(String(result.status))}`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const showHistory = async (row: Row) => {
    try {
      const data = await api<unknown>(`/verifications/${row.id}/history`);
      const obj = (data ?? {}) as Record<string, unknown>;
      setHistory(Array.isArray(data) ? (data as Row[]) : Array.isArray(obj.items) ? (obj.items as Row[]) : []);
    } catch (cause) { toast.push("error", errorMessage(cause)); }
  };

  const byStatus = (summary?.by_status ?? {}) as Record<string, number>;

  return (
    <>
      <PageHeader title="Verification" subtitle="A check passes only when the evidence contains the value the rule requires. A file existing is not proof." />
      <ProjectNav />

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Stat label="Checks" value={text(summary?.total ?? 0)} />
        <Stat label="Passed" value={text(byStatus.passed ?? 0)} tone="text-emerald-600" />
        <Stat label="Failed" value={text(byStatus.failed ?? 0)} tone={(byStatus.failed ?? 0) > 0 ? "text-rose-600" : ""} />
        <Stat label="Blocked" value={text(byStatus.blocked ?? 0)} />
        <Stat label="Pass rate" value={summary?.pass_rate_pct === null || summary?.pass_rate_pct === undefined ? "-" : `${summary.pass_rate_pct}%`} />
      </div>

      {canWrite ? (
        <Card className="mb-4 p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1">
              <Field label="Rule" hint={rules.length === 0 ? "The rule catalogue could not be loaded." : "Rules are fixed in code; this list is served by the API."}>
                <select className="input" value={ruleKey} onChange={(event) => setRuleKey(event.target.value)}>
                  <option value="">Select a rule...</option>
                  {rules.map((rule) => (
                    <option key={String(rule.key)} value={String(rule.key)}>{String(rule.key)} - {String(rule.title ?? "")}</option>
                  ))}
                </select>
              </Field>
            </div>
            <button type="button" className="btn-primary" onClick={() => void create()} disabled={busy || !ruleKey}>Register check</button>
          </div>
        </Card>
      ) : null}

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      <Card>
        {rows === null ? <SkeletonRows rows={5} /> : rows.length === 0 ? (
          <EmptyState title="No checks registered" description="Register a rule, then execute it against the evidence you uploaded." />
        ) : (
          <Table headers={["Rule", "Type", "Severity", "Status", "Expected", "Observed", "Evidence", "Executed", ""]}>
            {rows.map((row) => (
              <tr key={String(row.id)} className="hover:bg-slate-50">
                <td className="td">
                  <p className="font-medium text-ink">{text(row.verification_name)}</p>
                  <p className="font-mono text-xs text-slate-500">{text(row.rule_key)}</p>
                </td>
                <td className="td">{humanise(text(row.verification_type))}</td>
                <td className="td"><Badge value={String(row.severity ?? "")} /></td>
                <td className="td"><Badge value={String(row.status ?? "")} /></td>
                <td className="td max-w-[180px] truncate font-mono text-xs" title={text(row.expected_result)}>{text(row.expected_result)}</td>
                <td className="td max-w-[220px]">
                  <p className="truncate font-mono text-xs" title={text(row.actual_result)}>{text(row.actual_result)}</p>
                  {row.explanation ? <p className="text-xs text-slate-500">{text(row.explanation)}</p> : null}
                </td>
                <td className="td">{text(row.last_evidence_id)}</td>
                <td className="td whitespace-nowrap">{formatDateTime(String(row.verification_date ?? ""))}</td>
                <td className="td">
                  <div className="flex gap-1">
                    {canWrite ? <button type="button" className="btn-ghost" onClick={() => void execute(row)} disabled={busy}>Execute</button> : null}
                    <button type="button" className="btn-ghost" onClick={() => void showHistory(row)}>History</button>
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Modal open={history !== null} title="Verification history" onClose={() => setHistory(null)}>
        {history && history.length === 0 ? <p className="text-sm text-slate-500">No events recorded yet.</p> : null}
        <ol className="space-y-3">
          {(history ?? []).map((event) => (
            <li key={String(event.id)} className="border-l-2 border-slate-200 pl-3 text-sm">
              <p className="font-medium text-ink">{humanise(text(event.from_status))} to {humanise(text(event.to_status))}</p>
              <p className="text-xs text-slate-500">{formatDateTime(String(event.created_at ?? ""))} - {text(event.reason)}</p>
              {event.note ? <p className="mt-1 text-xs text-slate-600">{text(event.note)}</p> : null}
            </li>
          ))}
        </ol>
      </Modal>
    </>
  );
}
