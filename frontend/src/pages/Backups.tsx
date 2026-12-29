import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatBytes, formatDateTime, humanise } from "../lib/format";
import { arr, obj, text, type Row } from "../lib/assurance";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

const BACKUP_TYPES = ["full", "incremental", "differential", "snapshot"];

export default function Backups() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [backups, setBackups] = useState<Row[] | null>(null);
  const [alerts, setAlerts] = useState<Row[]>([]);
  const [resources, setResources] = useState<Row[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ resource_id: "", backup_name: "", backup_type: "full", checksum: "", restore_tested: false });

  const load = useCallback(async () => {
    setError(null);
    try {
      const [list, alertResult, infra] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/backups`, { query: { limit: 100 } }),
        api<Row>(`/projects/${id}/backup-alerts`),
        api<Page<Row>>(`/projects/${id}/infrastructure`, { query: { limit: 200 } }),
      ]);
      setBackups(arr<Row>(list.items));
      setAlerts(arr<Row>(alertResult.alerts));
      setResources(arr<Row>(infra.items));
    } catch (cause) { setError(errorMessage(cause)); }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const resourceName = (resourceId: unknown) => {
    const match = resources.find((resource) => String(resource.id) === String(resourceId));
    return match ? text(match.name) : `#${text(resourceId)}`;
  };

  const addBackup = async () => {
    if (!form.resource_id || !form.backup_name.trim()) { toast.push("error", "Choose a resource and give the backup a name."); return; }
    setBusy(true);
    try {
      const body: Row = { resource_id: Number(form.resource_id), backup_name: form.backup_name.trim(), backup_type: form.backup_type, restore_tested: form.restore_tested };
      if (form.checksum.trim()) body.checksum_sha256 = form.checksum.trim();
      await api<Row>(`/projects/${id}/backups`, { method: "POST", body });
      toast.push("success", "Backup registered.");
      setForm({ resource_id: "", backup_name: "", backup_type: "full", checksum: "", restore_tested: false });
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const verify = async (row: Row) => {
    const checksum = text(row.checksum_sha256);
    if (!checksum || checksum === "-") { toast.push("error", "This backup has no recorded checksum to verify against."); return; }
    setBusy(true);
    try {
      const result = await api<Row>(`/backups/${row.id}/verify`, { method: "POST", body: { checksum } });
      toast.push("success", `Verification: ${text(result.status ?? result.verification_status ?? "done")}`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const restoreTest = async (row: Row) => {
    setBusy(true);
    try {
      await api<Row>(`/backups/${row.id}/restore-test`, { method: "POST", body: {} });
      toast.push("success", "Restore test recorded (recorded evidence only - no system was touched).");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;
  if (backups === null) return (<><PageHeader title="Backup verification" /><ProjectNav /><Card><SkeletonRows rows={6} /></Card></>);

  const count = (status: string) => backups.filter((row) => row.status === status).length;
  const neverTested = backups.filter((row) => !row.restore_tested).length;

  return (
    <>
      <PageHeader
        title="Backup verification"
        subtitle="The backup register: status, SHA-256 verification, restore-test evidence and the backup alerts derived from it."
      />
      <ProjectNav />

      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
          <Stat label="Backups" value={backups.length} />
          <Stat label="Valid" value={count("valid")} tone="text-emerald-600" />
          <Stat label="Failed" value={count("failed")} tone={count("failed") ? "text-rose-600" : ""} />
          <Stat label="Unverified" value={count("unverified")} />
          <Stat label="Never restore-tested" value={neverTested} tone={neverTested ? "text-amber-600" : ""} />
          <Stat label="Backup alerts" value={alerts.length} tone={alerts.length ? "text-rose-600" : ""} />
        </div>

        {alerts.length > 0 ? (
          <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold text-ink">Backup alerts</h2>
            <ul className="list-disc pl-5 text-sm text-rose-700">
              {alerts.map((alert, index) => (
                <li key={index}>{text(alert.title ?? alert.code ?? alert.message ?? JSON.stringify(alert))}{alert.detail ? ` - ${text(alert.detail)}` : ""}</li>
              ))}
            </ul>
          </Card>
        ) : null}

        {canWrite ? (
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-semibold text-ink">Register a backup</h2>
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-xs text-slate-600">Resource<select className="input mt-1 block" value={form.resource_id} onChange={(event) => setForm({ ...form, resource_id: event.target.value })}><option value="">Select...</option>{resources.map((resource) => <option key={text(resource.id)} value={String(resource.id)}>{text(resource.name)} [{text(resource.side)}]</option>)}</select></label>
              <label className="text-xs text-slate-600">Backup name<input className="input mt-1 block" value={form.backup_name} onChange={(event) => setForm({ ...form, backup_name: event.target.value })} /></label>
              <label className="text-xs text-slate-600">Type<select className="input mt-1 block" value={form.backup_type} onChange={(event) => setForm({ ...form, backup_type: event.target.value })}>{BACKUP_TYPES.map((type) => <option key={type} value={type}>{humanise(type)}</option>)}</select></label>
              <label className="text-xs text-slate-600">SHA-256 checksum (optional)<input className="input mt-1 block w-64" value={form.checksum} onChange={(event) => setForm({ ...form, checksum: event.target.value })} /></label>
              <label className="flex items-center gap-2 pb-2 text-sm text-slate-700"><input type="checkbox" checked={form.restore_tested} onChange={(event) => setForm({ ...form, restore_tested: event.target.checked })} />Restore already tested</label>
              <button type="button" className="btn-primary" disabled={busy} onClick={() => void addBackup()}>Save backup</button>
            </div>
          </Card>
        ) : null}

        <Card>
          <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Backup register</h2></div>
          {backups.length === 0 ? <EmptyState title="No backups recorded" description="Register a backup, or use the demo data, to drive backup verification and rollback checks." /> : (
            <Table headers={["Backup", "Resource", "Type", "Status", "Size", "Taken", "Verified", "Restore tested", "Simulated", ""]}>
              {backups.map((row) => (
                <tr key={text(row.id)} className="hover:bg-slate-50">
                  <td className="td font-medium">{text(row.backup_name)}<div className="text-xs text-slate-500">{text(row.checksum_sha256).slice(0, 16)}…</div></td>
                  <td className="td">{resourceName(row.resource_id)}</td>
                  <td className="td">{humanise(text(row.backup_type))}</td>
                  <td className="td"><Badge value={text(row.status)} /></td>
                  <td className="td">{formatBytes(typeof row.size_bytes === "number" ? row.size_bytes : null)}</td>
                  <td className="td">{formatDateTime(text(row.taken_at))}</td>
                  <td className="td">{row.verified_at ? formatDateTime(text(row.verified_at)) : "-"}</td>
                  <td className="td">{row.restore_tested ? <Badge value="passed" label="Yes" /> : <Badge value="pending" label="No" />}</td>
                  <td className="td">{row.is_simulated ? <Badge value="simulated" label="SIMULATED" /> : "-"}</td>
                  <td className="td whitespace-nowrap">
                    {canWrite ? (
                      <span className="flex gap-2 text-xs">
                        <button type="button" className="text-brand-600 hover:underline" disabled={busy} onClick={() => void verify(row)}>Verify checksum</button>
                        {!row.restore_tested ? <button type="button" className="text-brand-600 hover:underline" disabled={busy} onClick={() => void restoreTest(row)}>Record restore test</button> : null}
                      </span>
                    ) : null}
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <p className="text-xs text-slate-500">"Verify checksum" re-checks the recorded SHA-256 through the verification engine and updates the backup status; "Record restore test" records restore-test evidence. Neither touches a real system.</p>
      </div>
    </>
  );
}
