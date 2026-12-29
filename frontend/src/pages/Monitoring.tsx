import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise, scoreTone } from "../lib/format";
import { arr, num, obj, text, type Row } from "../lib/assurance";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

function parseSteps(raw: string): Array<{ name: string; duration_minutes: number; verified: boolean }> {
  return raw.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
    const [name, minutes, verified] = line.split("|").map((part) => part.trim());
    return { name: name || "Recovery step", duration_minutes: Number(minutes) || 0, verified: /^(y|yes|true|1)$/i.test(verified ?? "") };
  });
}

export default function Monitoring() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [predictions, setPredictions] = useState<Row | null>(null);
  const [runs, setRuns] = useState<Row[]>([]);
  const [security, setSecurity] = useState<Row | null>(null);
  const [resources, setResources] = useState<Row[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [metricForm, setMetricForm] = useState({ resource_id: "", metric: "cpu_percent", value: "", simulated: true });
  const [drForm, setDrForm] = useState({ name: "SIMULATED DR drill", failure_resource_id: "", rto_target: "60", rpo_target: "15", measured_rto: "45", measured_rpo: "10", steps: "Restore from verified backup | 30 | yes\nValidate application health | 15 | yes", notes: "SIMULATED drill - no system was touched" });

  const load = useCallback(async () => {
    setError(null);
    try {
      const [pred, dr, sec, infra] = await Promise.all([
        api<Row>(`/projects/${id}/predictions`),
        api<Row>(`/projects/${id}/dr-simulations`),
        api<Row>(`/projects/${id}/security-assessment`).catch(() => null),
        api<Page<Row>>(`/projects/${id}/infrastructure`, { query: { limit: 200 } }),
      ]);
      setPredictions(obj(pred));
      setRuns(arr<Row>(dr.items));
      setSecurity(sec ? obj(sec) : null);
      setResources(arr<Row>(infra.items));
    } catch (cause) { setError(errorMessage(cause)); }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const addMetric = async () => {
    setBusy(true);
    try {
      const sample: Row = { resource_id: Number(metricForm.resource_id), metric: metricForm.metric, value: Number(metricForm.value), is_simulated: metricForm.simulated };
      await api<Row>(`/projects/${id}/metrics`, { method: "POST", body: { samples: [sample] } });
      toast.push("success", "Metric sample recorded. Predictions need at least three samples per series.");
      setMetricForm({ ...metricForm, value: "" });
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const runSecurity = async () => {
    setBusy(true);
    try {
      setSecurity(obj(await api<Row>(`/projects/${id}/security-assessment`, { method: "POST", body: {} })));
      toast.push("success", "Security assessment recorded.");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const runDr = async () => {
    setBusy(true);
    try {
      const body: Row = {
        name: drForm.name.trim() || "SIMULATED DR drill",
        rto_target_minutes: Number(drForm.rto_target),
        rpo_target_minutes: Number(drForm.rpo_target),
        measured_rto_minutes: drForm.measured_rto ? Number(drForm.measured_rto) : null,
        measured_rpo_minutes: drForm.measured_rpo ? Number(drForm.measured_rpo) : null,
        steps: parseSteps(drForm.steps),
        notes: drForm.notes || null,
        is_simulated: true,
      };
      if (drForm.failure_resource_id) body.failure_resource_id = Number(drForm.failure_resource_id);
      await api<Row>(`/projects/${id}/dr-simulations`, { method: "POST", body });
      toast.push("success", "Simulated DR drill recorded.");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;
  if (predictions === null) return (<><PageHeader title="Predictive monitoring, DR & security" /><ProjectNav /><Card><SkeletonRows rows={6} /></Card></>);

  const predictionsList = arr<Row>(predictions.predictions);
  const risky = predictionsList.filter((row) => row.predicted_risk === "high");
  const anomalies = predictionsList.filter((row) => row.anomaly_detected);
  const secFindings = arr<Row>(security?.findings);
  const secScore = typeof security?.score === "number" ? (security.score as number) : null;

  return (
    <>
      <PageHeader
        title="Predictive monitoring, DR & security"
        subtitle="Statistical capacity and availability forecasts from recorded metrics, disaster-recovery simulations and the security assessment."
      />
      <ProjectNav />

      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Series analysed" value={text(predictions.series_analysed)} hint={`${text(predictions.insufficient_data)} with insufficient data`} />
          <Stat label="High risk signals" value={risky.length} tone={risky.length ? "text-rose-600" : ""} />
          <Stat label="Anomalies detected" value={anomalies.length} tone={anomalies.length ? "text-amber-600" : ""} />
          <Stat label="Security score" value={secScore === null ? "-" : secScore.toFixed(0)} tone={secScore === null ? "" : scoreTone(secScore)} hint={security ? `Severity ${text(security.severity)}` : "Not assessed yet"} />
        </div>

        <Card>
          <div className="border-b border-slate-200 px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Predictive infrastructure monitoring</h2>
            <p className="text-xs text-slate-500">Least-squares trend + z-score anomalies against fixed thresholds (CPU 80%, memory/disk 85%, availability 99%). Estimates, not confirmed failures.</p>
          </div>
          {canWrite ? (
            <div className="flex flex-wrap items-end gap-2 border-b border-slate-100 px-4 py-3">
              <label className="text-xs text-slate-600">Resource<select className="input mt-1 block" value={metricForm.resource_id} onChange={(event) => setMetricForm({ ...metricForm, resource_id: event.target.value })}><option value="">Select...</option>{resources.map((resource) => <option key={text(resource.id)} value={String(resource.id)}>{text(resource.name)} [{text(resource.side)}]</option>)}</select></label>
              <label className="text-xs text-slate-600">Metric<select className="input mt-1 block" value={metricForm.metric} onChange={(event) => setMetricForm({ ...metricForm, metric: event.target.value })}>{["cpu_percent", "memory_percent", "disk_percent", "availability_percent"].map((metric) => <option key={metric} value={metric}>{metric}</option>)}</select></label>
              <label className="text-xs text-slate-600">Value (%)<input className="input mt-1 block w-28" type="number" step="0.1" value={metricForm.value} onChange={(event) => setMetricForm({ ...metricForm, value: event.target.value })} /></label>
              <label className="flex items-center gap-2 pb-2 text-sm text-slate-700"><input type="checkbox" checked={metricForm.simulated} onChange={(event) => setMetricForm({ ...metricForm, simulated: event.target.checked })} />SIMULATED</label>
              <button type="button" className="btn-ghost" disabled={busy || !metricForm.resource_id || metricForm.value === ""} onClick={() => void addMetric()}>Record metric sample</button>
            </div>
          ) : null}
          {predictionsList.length === 0 ? <EmptyState title="No metric history yet" description="Ingest cpu_percent, memory_percent, disk_percent or availability_percent samples for resources to enable forecasting. The demo data does not include metrics - use the API (POST /projects/{id}/metrics) or the Monitoring docs." /> : (
            <Table headers={["Resource", "Metric", "Samples", "Current", "Threshold", "Trend / day", "Forecast to threshold", "Anomaly", "Risk", "Confidence", "Summary"]}>
              {predictionsList.map((row, index) => (
                <tr key={`${text(row.resource_id)}-${text(row.metric)}-${index}`} className="hover:bg-slate-50">
                  <td className="td font-medium">{text(row.resource_name)}</td>
                  <td className="td">{humanise(text(row.metric))}</td>
                  <td className="td">{text(row.samples)}</td>
                  <td className="td">{num(row.current)}</td>
                  <td className="td">{num(row.threshold)}</td>
                  <td className="td">{num(row.trend_per_day, 2)}</td>
                  <td className="td">{row.forecast_hours_to_threshold === null || row.forecast_hours_to_threshold === undefined ? "-" : `${num(row.forecast_hours_to_threshold)} h`}</td>
                  <td className="td">{row.anomaly_detected ? <Badge value="medium" label={`z=${num(row.z_score, 2)}`} /> : "-"}</td>
                  <td className="td"><Badge value={text(row.predicted_risk)} /></td>
                  <td className="td">{humanise(text(row.confidence))}</td>
                  <td className="td max-w-sm text-xs">{text(row.summary)}</td>
                </tr>
              ))}
            </Table>
          )}
          <p className="px-4 py-2 text-xs text-slate-500">{text(predictions.disclaimer)}</p>
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-ink">Security & compliance assessment</h2>
              <p className="text-xs text-slate-500">Rule-based findings mapped to generic control categories. Advisory only - not a certification, attestation or audit opinion.</p>
            </div>
            {canWrite ? <button type="button" className="btn-primary" disabled={busy} onClick={() => void runSecurity()}>{security ? "Run again" : "Run assessment"}</button> : null}
          </div>
          {!security ? <p className="text-sm text-slate-500">No security assessment has been recorded for this project yet.</p> : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <span className="text-2xl font-semibold">{secScore === null ? "-" : secScore.toFixed(0)}</span>
                <Badge value={text(security.severity)} />
                <span className="text-xs text-slate-500">Recorded {formatDateTime(text(security.created_at))}</span>
              </div>
              {secFindings.length === 0 ? <p className="text-sm text-emerald-700">No findings raised by the security rules.</p> : (
                <Table headers={["Severity", "Finding", "Detail", "Remediation"]}>
                  {secFindings.map((row, index) => (
                    <tr key={`${text(row.code)}-${index}`}>
                      <td className="td"><Badge value={text(row.severity)} /></td>
                      <td className="td font-medium">{text(row.title ?? row.code)}<div className="text-xs text-slate-500">{text(row.code)}</div></td>
                      <td className="td max-w-lg">{text(row.detail ?? row.explanation ?? row.message)}</td>
                      <td className="td max-w-sm">{text(row.remediation)}</td>
                    </tr>
                  ))}
                </Table>
              )}
              <p className="text-xs text-slate-500">{text(security.disclaimer)}</p>
            </div>
          )}
        </Card>

        <Card>
          <div className="border-b border-slate-200 px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Disaster recovery simulations</h2>
            <p className="text-xs text-slate-500">Planning exercises that compare measured RTO/RPO and step verification against targets. Nothing is executed against any system.</p>
          </div>
          {canWrite ? (
            <div className="grid gap-2 border-b border-slate-100 px-4 py-3 sm:grid-cols-3 lg:grid-cols-6">
              <label className="text-xs text-slate-600 lg:col-span-2">Drill name<input className="input mt-1 w-full" value={drForm.name} onChange={(event) => setDrForm({ ...drForm, name: event.target.value })} /></label>
              <label className="text-xs text-slate-600">Failed resource (optional)<select className="input mt-1 w-full" value={drForm.failure_resource_id} onChange={(event) => setDrForm({ ...drForm, failure_resource_id: event.target.value })}><option value="">None</option>{resources.map((resource) => <option key={text(resource.id)} value={String(resource.id)}>{text(resource.name)} [{text(resource.side)}]</option>)}</select></label>
              <label className="text-xs text-slate-600">RTO target (min)<input className="input mt-1 w-full" type="number" value={drForm.rto_target} onChange={(event) => setDrForm({ ...drForm, rto_target: event.target.value })} /></label>
              <label className="text-xs text-slate-600">RPO target (min)<input className="input mt-1 w-full" type="number" value={drForm.rpo_target} onChange={(event) => setDrForm({ ...drForm, rpo_target: event.target.value })} /></label>
              <label className="text-xs text-slate-600">Measured RTO (min)<input className="input mt-1 w-full" type="number" value={drForm.measured_rto} onChange={(event) => setDrForm({ ...drForm, measured_rto: event.target.value })} /></label>
              <label className="text-xs text-slate-600">Measured RPO (min)<input className="input mt-1 w-full" type="number" value={drForm.measured_rpo} onChange={(event) => setDrForm({ ...drForm, measured_rpo: event.target.value })} /></label>
              <label className="text-xs text-slate-600 sm:col-span-3 lg:col-span-4">Steps (one per line: name | minutes | verified yes/no)<textarea className="input mt-1 w-full" rows={2} value={drForm.steps} onChange={(event) => setDrForm({ ...drForm, steps: event.target.value })} /></label>
              <div className="flex items-end sm:col-span-2"><button type="button" className="btn-primary" disabled={busy} onClick={() => void runDr()}>Record simulated drill</button></div>
            </div>
          ) : null}
          {runs.length === 0 ? <EmptyState title="No DR simulations recorded" description="Record a simulated drill to measure RTO/RPO against the targets." /> : (
            <Table headers={["Drill", "Failed resource", "RTO target", "RTO measured", "RPO target", "RPO measured", "Outcome", "Steps", "Simulated", "Recorded"]}>
              {runs.map((row) => (
                <tr key={text(row.id)} className="hover:bg-slate-50">
                  <td className="td font-medium">{text(row.name)}</td>
                  <td className="td">{text(row.failure_resource_name)}</td>
                  <td className="td">{num(row.rto_target_minutes)} min</td>
                  <td className="td">{num(row.measured_rto_minutes)} min</td>
                  <td className="td">{num(row.rpo_target_minutes)} min</td>
                  <td className="td">{num(row.measured_rpo_minutes)} min</td>
                  <td className="td"><Badge value={text(row.outcome)} /></td>
                  <td className="td">{arr(row.steps).filter((step) => obj(step).verified).length}/{arr(row.steps).length} verified</td>
                  <td className="td">{row.is_simulated ? <Badge value="simulated" label="SIMULATED" /> : "-"}</td>
                  <td className="td">{formatDateTime(text(row.created_at))}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      </div>
    </>
  );
}
