import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const TYPES = ["compute", "storage", "network", "database", "security", "iam", "application", "backup"];
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));

export default function Configurations() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ configuration_name: "", configuration_type: "compute", side: "expected", environment: "production", configuration_data: '{\n  "compute": { "instance_type": "t3.medium" }\n}' });

  const load = async () => {
    setError(null);
    try {
      const data = await api<Page<Row>>(`/projects/${id}/configurations`, { query: { limit: 50 } });
      setRows(data.items);
    } catch (cause) { setError(errorMessage(cause)); }
  };

  useEffect(() => { void load(); }, [id]);

  const submit = async () => {
    setBusy(true);
    try {
      let parsed: unknown;
      try {
        parsed = JSON.parse(form.configuration_data);
      } catch {
        throw new Error("configuration_data is not valid JSON.");
      }
      await api<Row>(`/projects/${id}/configurations`, {
        method: "POST",
        body: { ...form, configuration_data: parsed },
      });
      toast.push("success", "Snapshot stored.");
      await load();
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Configurations" subtitle="Two documents per name: what you required (expected) and what the platform reports (actual)." />
      <ProjectNav />

      {canWrite ? (
        <Card className="mb-4 p-4">
          <div className="grid gap-3 sm:grid-cols-4">
            <div><label className="label" htmlFor="cname">Name</label><input id="cname" className="input" value={form.configuration_name} onChange={(e) => setForm({ ...form, configuration_name: e.target.value })} placeholder="web-tier" /></div>
            <div><label className="label" htmlFor="ctype">Type</label><select id="ctype" className="input" value={form.configuration_type} onChange={(e) => setForm({ ...form, configuration_type: e.target.value })}>{TYPES.map((t) => <option key={t} value={t}>{humanise(t)}</option>)}</select></div>
            <div><label className="label" htmlFor="cside">Side</label><select id="cside" className="input" value={form.side} onChange={(e) => setForm({ ...form, side: e.target.value })}><option value="expected">Expected</option><option value="actual">Actual</option></select></div>
            <div><label className="label" htmlFor="cenv">Environment</label><input id="cenv" className="input" value={form.environment} onChange={(e) => setForm({ ...form, environment: e.target.value })} /></div>
          </div>
          <div className="mt-3">
            <label className="label" htmlFor="cdata">Document (JSON)</label>
            <textarea id="cdata" className="input min-h-[140px] font-mono text-xs" value={form.configuration_data} onChange={(e) => setForm({ ...form, configuration_data: e.target.value })} />
          </div>
          <button type="button" className="btn-primary mt-3" onClick={() => void submit()} disabled={busy || !form.configuration_name.trim()}>{busy ? "Saving..." : "Store snapshot"}</button>
        </Card>
      ) : null}

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      <Card>
        {rows === null ? <SkeletonRows rows={4} /> : rows.length === 0 ? (
          <EmptyState title="No snapshots" description="Upload an expected document and an actual export for the same configuration name, then run drift detection." />
        ) : (
          <Table headers={["Name", "Type", "Side", "Environment", "Version", "Checksum", "Stored"]}>
            {rows.map((row) => (
              <tr key={String(row.id)} className="hover:bg-slate-50">
                <td className="td font-medium text-ink">{text(row.configuration_name)}</td>
                <td className="td">{humanise(text(row.configuration_type))}</td>
                <td className="td"><Badge value={String(row.side ?? "-")} /></td>
                <td className="td">{text(row.environment)}</td>
                <td className="td">{text(row.version)}</td>
                <td className="td font-mono text-xs">{String(row.checksum ?? "").slice(0, 12)}</td>
                <td className="td whitespace-nowrap">{formatDateTime(String(row.created_at ?? ""))}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
