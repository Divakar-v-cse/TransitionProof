import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise } from "../lib/format";
import { arr, num, obj, text, type Row } from "../lib/assurance";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

export default function Incidents() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [alerts, setAlerts] = useState<Row[]>([]);
  const [incidents, setIncidents] = useState<Row[] | null>(null);
  const [resources, setResources] = useState<Row[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<Row | null>(null);
  const [plan, setPlan] = useState<Row[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [alertForm, setAlertForm] = useState({ resource_id: "", alert_type: "high_cpu", severity: "high", message: "", simulated: true });

  const load = useCallback(async () => {
    setError(null);
    try {
      const [alertList, incidentList, infra] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/alerts`, { query: { limit: 100 } }),
        api<Page<Row>>(`/projects/${id}/incidents`),
        api<Page<Row>>(`/projects/${id}/infrastructure`, { query: { limit: 200 } }),
      ]);
      setAlerts(arr<Row>(alertList.items));
      const list = arr<Row>(incidentList.items);
      setIncidents(list);
      setResources(arr<Row>(infra.items));
      setSelectedId((current) => current ?? (list.length > 0 ? Number(list[0].id) : null));
    } catch (cause) { setError(errorMessage(cause)); }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const loadDetail = useCallback(async (incidentId: number) => {
    try {
      const [incident, troubleshooting] = await Promise.all([
        api<Row>(`/incidents/${incidentId}`),
        api<Row>(`/incidents/${incidentId}/troubleshooting`),
      ]);
      setDetail(obj(incident));
      setPlan(arr<Row>(obj(troubleshooting).plan));
    } catch (cause) { toast.push("error", errorMessage(cause)); }
  }, [toast]);

  useEffect(() => { if (selectedId !== null) void loadDetail(selectedId); }, [selectedId, loadDetail]);

  const resourceName = (resourceId: unknown) => {
    if (resourceId === null || resourceId === undefined) return "-";
    const match = resources.find((resource) => String(resource.id) === String(resourceId));
    return match ? text(match.name) : `#${text(resourceId)}`;
  };

  const addAlert = async () => {
    if (!alertForm.message.trim()) { toast.push("error", "Describe the alert message."); return; }
    setBusy(true);
    try {
      const alert: Row = { alert_type: alertForm.alert_type, severity: alertForm.severity, message: alertForm.message.trim(), is_simulated: alertForm.simulated };
      if (alertForm.resource_id) alert.resource_id = Number(alertForm.resource_id);
      await api<Row>(`/projects/${id}/alerts`, { method: "POST", body: { alerts: [alert] } });
      toast.push("success", "Alert recorded. Use Correlate alerts to group it into an incident.");
      setAlertForm({ ...alertForm, message: "" });
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const correlate = async () => {
    setBusy(true);
    try {
      const result = await api<Row>(`/projects/${id}/alerts/correlate`, { method: "POST", body: {} });
      toast.push("success", `Correlated ${text(result.alerts_processed)} alert(s): ${text(result.incidents_created)} new, ${text(result.incidents_updated)} updated, ${text(result.duplicates_flagged)} duplicate(s) flagged.`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const setStatus = async (incidentId: number, status: string) => {
    setBusy(true);
    try {
      await api<Row>(`/incidents/${incidentId}/status`, { method: "PATCH", body: { status } });
      toast.push("success", `Incident marked ${status}.`);
      await load();
      await loadDetail(incidentId);
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const decide = async (incidentId: number, stepOrder: number, decision: "approved" | "rejected") => {
    setBusy(true);
    try {
      await api<Row>(`/incidents/${incidentId}/troubleshooting/approvals`, { method: "POST", body: { step_order: stepOrder, decision, notes: "Recorded from the incidents page" } });
      toast.push("success", `Step ${stepOrder} ${decision}. Nothing was executed - approval is recorded for the audit trail.`);
      await loadDetail(incidentId);
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;
  if (incidents === null) return (<><PageHeader title="Incidents & alert correlation" /><ProjectNav /><Card><SkeletonRows rows={6} /></Card></>);

  const duplicates = alerts.filter((alert) => alert.is_duplicate).length;
  const openCount = incidents.filter((incident) => incident.status !== "resolved").length;

  return (
    <>
      <PageHeader
        title="Incidents & alert correlation"
        subtitle="Alert history, correlation into prioritised incidents, and evidence-based troubleshooting plans with recorded human approvals."
        actions={canWrite ? <button type="button" className="btn-primary" disabled={busy} onClick={() => void correlate()}>Correlate alerts</button> : undefined}
      />
      <ProjectNav />

      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Alerts recorded" value={alerts.length} />
          <Stat label="Duplicate alerts flagged" value={duplicates} />
          <Stat label="Incidents" value={incidents.length} hint={`${openCount} open`} />
          <Stat label="Active alerts (no duplicate)" value={alerts.length - duplicates} />
        </div>

        <Card>
          <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Incidents (priority order)</h2></div>
          {incidents.length === 0 ? <EmptyState title="No incidents yet" description="Record alerts (POST /projects/{id}/alerts) and click Correlate alerts to group them into prioritised incidents." /> : (
            <Table headers={["Priority", "Title", "Severity", "Status", "Alerts", "First seen", "Last seen", ""]}>
              {incidents.map((row) => (
                <tr key={text(row.id)} className={`hover:bg-slate-50 ${selectedId === Number(row.id) ? "bg-brand-50/40" : ""}`}>
                  <td className="td font-semibold">{num(row.priority_score, 0)}</td>
                  <td className="td font-medium">{text(row.title)}</td>
                  <td className="td"><Badge value={text(row.severity)} /></td>
                  <td className="td"><Badge value={text(row.status)} /></td>
                  <td className="td">{text(row.alert_count)} <span className="text-xs text-slate-500">({text(row.duplicate_alert_count)} dup)</span></td>
                  <td className="td">{formatDateTime(text(row.first_seen_at))}</td>
                  <td className="td">{formatDateTime(text(row.last_seen_at))}</td>
                  <td className="td"><button type="button" className="text-xs text-brand-600 hover:underline" onClick={() => setSelectedId(Number(row.id))}>Inspect</button></td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        {selectedId !== null && detail ? (
          <Card className="p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-ink">Incident #{selectedId}: {text(detail.title)}</h2>
                <p className="text-xs text-slate-500">Priority {num(detail.priority_score, 0)} · business impact {text(detail.business_impact)} · <Badge value={text(detail.status)} /></p>
              </div>
              {canWrite ? (
                <div className="flex gap-2">
                  <button type="button" className="btn-ghost" disabled={busy} onClick={() => void setStatus(selectedId, "acknowledged")}>Acknowledge</button>
                  <button type="button" className="btn-ghost" disabled={busy} onClick={() => void setStatus(selectedId, "resolved")}>Resolve</button>
                  <button type="button" className="btn-ghost" disabled={busy} onClick={() => void setStatus(selectedId, "open")}>Reopen</button>
                </div>
              ) : null}
            </div>

            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Alerts in this incident</h3>
            <div className="mb-4">
              <Table headers={["Occurred", "Type", "Severity", "Resource", "Message", "Duplicate", "Simulated"]}>
                {arr<Row>(detail.alerts).map((alert) => (
                  <tr key={text(alert.id)}>
                    <td className="td">{formatDateTime(text(alert.occurred_at))}</td>
                    <td className="td">{text(alert.alert_type)}</td>
                    <td className="td"><Badge value={text(alert.severity)} /></td>
                    <td className="td">{resourceName(alert.resource_id)}</td>
                    <td className="td max-w-md">{text(alert.message)}</td>
                    <td className="td">{alert.is_duplicate ? <Badge value="medium" label="Duplicate" /> : "-"}</td>
                    <td className="td">{alert.is_simulated ? <Badge value="simulated" label="SIMULATED" /> : "-"}</td>
                  </tr>
                ))}
              </Table>
            </div>

            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Troubleshooting plan (read-only evidence; nothing is executed)</h3>
            {plan.length === 0 ? <p className="text-sm text-slate-500">No troubleshooting plan available for this incident.</p> : (
              <Table headers={["#", "Action", "Command (for a human to review)", "Why", "Mode", ""]}>
                {plan.map((step) => (
                  <tr key={text(step.order)}>
                    <td className="td">{text(step.order)}</td>
                    <td className="td font-medium">{text(step.action)}</td>
                    <td className="td"><code className="rounded bg-slate-100 px-1 py-0.5 text-xs">{text(step.command)}</code></td>
                    <td className="td max-w-md text-xs">{text(step.reason)}</td>
                    <td className="td">{step.read_only ? <Badge value="passed" label="Read-only" /> : <Badge value="high" label="Needs approval" />}</td>
                    <td className="td whitespace-nowrap">
                      {canWrite && step.requires_approval ? (
                        <span className="flex gap-2 text-xs">
                          <button type="button" className="text-emerald-700 hover:underline" disabled={busy} onClick={() => void decide(selectedId, Number(step.order), "approved")}>Approve</button>
                          <button type="button" className="text-rose-600 hover:underline" disabled={busy} onClick={() => void decide(selectedId, Number(step.order), "rejected")}>Reject</button>
                        </span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </Table>
            )}
            <p className="mt-2 text-xs text-slate-500">Approval decisions are recorded for the audit trail only. TransitionProof never executes a command or changes a system.</p>
          </Card>
        ) : null}

        <Card>
          <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Alert history (original alerts are never deleted)</h2></div>
          {canWrite ? (
            <div className="flex flex-wrap items-end gap-2 border-b border-slate-100 px-4 py-3">
              <label className="text-xs text-slate-600">Resource<select className="input mt-1 block" value={alertForm.resource_id} onChange={(event) => setAlertForm({ ...alertForm, resource_id: event.target.value })}><option value="">Unassigned</option>{resources.map((resource) => <option key={text(resource.id)} value={String(resource.id)}>{text(resource.name)} [{text(resource.side)}]</option>)}</select></label>
              <label className="text-xs text-slate-600">Type<select className="input mt-1 block" value={alertForm.alert_type} onChange={(event) => setAlertForm({ ...alertForm, alert_type: event.target.value })}>{["high_cpu", "memory_pressure", "disk_space", "service_down", "network_loss", "backup_failed", "latency"].map((type) => <option key={type} value={type}>{type}</option>)}</select></label>
              <label className="text-xs text-slate-600">Severity<select className="input mt-1 block" value={alertForm.severity} onChange={(event) => setAlertForm({ ...alertForm, severity: event.target.value })}>{["low", "medium", "high", "critical"].map((level) => <option key={level} value={level}>{level}</option>)}</select></label>
              <label className="text-xs text-slate-600">Message<input className="input mt-1 block w-64" value={alertForm.message} onChange={(event) => setAlertForm({ ...alertForm, message: event.target.value })} /></label>
              <label className="flex items-center gap-2 pb-2 text-sm text-slate-700"><input type="checkbox" checked={alertForm.simulated} onChange={(event) => setAlertForm({ ...alertForm, simulated: event.target.checked })} />SIMULATED</label>
              <button type="button" className="btn-ghost" disabled={busy || !alertForm.message.trim()} onClick={() => void addAlert()}>Record alert</button>
            </div>
          ) : null}
          {alerts.length === 0 ? <EmptyState title="No alerts recorded" description="Alert records come from the monitoring integration (POST /projects/{id}/alerts)." /> : (
            <Table headers={["Occurred", "Type", "Severity", "Resource", "Message", "Source", "Incident", "Duplicate", "Simulated"]}>
              {alerts.map((alert) => (
                <tr key={text(alert.id)} className="hover:bg-slate-50">
                  <td className="td">{formatDateTime(text(alert.occurred_at))}</td>
                  <td className="td">{text(alert.alert_type)}</td>
                  <td className="td"><Badge value={text(alert.severity)} /></td>
                  <td className="td">{resourceName(alert.resource_id)}</td>
                  <td className="td max-w-sm">{text(alert.message)}</td>
                  <td className="td">{text(alert.source)}</td>
                  <td className="td">{alert.incident_id ? `#${text(alert.incident_id)}` : "-"}</td>
                  <td className="td">{alert.is_duplicate ? "Yes" : "-"}</td>
                  <td className="td">{alert.is_simulated ? <Badge value="simulated" label="SIMULATED" /> : "-"}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      </div>
    </>
  );
}
