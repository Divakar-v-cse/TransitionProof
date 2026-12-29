import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { humanise, scoreTone } from "../lib/format";
import { arr, listText, num, obj, text, type Row } from "../lib/assurance";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

export default function MigrationRisk() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [risk, setRisk] = useState<Row | null>(null);
  const [confidence, setConfidence] = useState<Row | null>(null);
  const [cost, setCost] = useState<Row | null>(null);
  const [report, setReport] = useState<Row | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [riskResult, confidenceResult] = await Promise.all([
        api<Row>(`/projects/${id}/migration-risk`),
        api<Row>(`/projects/${id}/migration-confidence`),
      ]);
      setRisk(obj(riskResult));
      setConfidence(obj(confidenceResult));
    } catch (cause) { setError(errorMessage(cause)); }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const runCost = async () => {
    setBusy(true);
    try {
      setCost(obj(await api<Row>(`/projects/${id}/cost-analysis`, { method: "POST", body: {} })));
      toast.push("success", "Cost analysis complete (planning estimate, sample pricing).");
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const loadReport = async () => {
    setBusy(true);
    try {
      setReport(obj(await api<Row>(`/projects/${id}/executive-report`)));
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;
  if (!risk || !confidence) return (<><PageHeader title="Migration risk analysis" /><ProjectNav /><Card><SkeletonRows rows={6} /></Card></>);

  const findings = arr<Row>(risk.findings);
  const counts = obj(risk.counts);
  const breakdown = arr<Row>(confidence.breakdown);
  const score = typeof risk.score === "number" ? risk.score : null;
  const confScore = typeof confidence.score === "number" ? confidence.score : null;
  const recommendation = text(confidence.recommendation).toUpperCase();
  const recommended = recommendation === "GO" ? "go" : recommendation === "GO_WITH_CONDITIONS" ? "go_with_conditions" : recommendation === "NO_GO" ? "no_go" : recommendation;

  return (
    <>
      <PageHeader
        title="Migration risk analysis"
        subtitle="Explainable risk score, migration confidence with its breakdown, cost optimisation and the executive report."
        actions={<button type="button" className="btn-ghost" disabled={busy} onClick={() => void loadReport()}>Load executive report</button>}
      />
      <ProjectNav />

      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <Stat label="Risk score" value={score === null ? "-" : score} tone={score !== null && score >= 40 ? "text-rose-600" : score !== null && score >= 12 ? "text-amber-600" : "text-emerald-600"} hint="Capped sum of finding weights (max 100)" />
          <Stat label="Risk severity" value={<Badge value={text(risk.severity)} />} />
          <Stat label="Findings" value={findings.length} hint={`${text(counts.critical ?? 0)} critical, ${text(counts.high ?? 0)} high, ${text(counts.medium ?? 0)} medium`} />
          <Stat label="Confidence" value={confScore === null ? "-" : confScore.toFixed(1)} tone={confScore === null ? "" : scoreTone(confScore)} hint={`Band: ${text(confidence.band)}`} />
          <Stat label="Recommendation" value={<Badge value={recommended} label={recommendation || "-"} />} hint={confidence.go_blocked ? "A failed or unverified check blocks a GO" : "No blocking check"} />
        </div>

        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="p-4 lg:col-span-2">
            <h2 className="mb-2 text-sm font-semibold text-ink">Why the recommendation is {recommendation || "-"}</h2>
            <p className="text-sm text-slate-700">{text(confidence.decision_reason)}</p>
            <dl className="mt-3 grid gap-3 sm:grid-cols-2 text-sm">
              <div><dt className="text-xs uppercase tracking-wide text-slate-500">Pre-cutover outcome</dt><dd className="mt-1"><Badge value={text(confidence.pre_cutover_outcome)} /></dd></div>
              <div><dt className="text-xs uppercase tracking-wide text-slate-500">Risk severity</dt><dd className="mt-1"><Badge value={text(confidence.risk_severity)} /></dd></div>
              <div><dt className="text-xs uppercase tracking-wide text-slate-500">Blocking checks</dt><dd className="mt-1">{listText(confidence.blocking_checks)}</dd></div>
              <div><dt className="text-xs uppercase tracking-wide text-slate-500">Unverified checks</dt><dd className="mt-1">{listText(confidence.unverified_checks)}</dd></div>
            </dl>
            <p className="mt-3 text-xs text-slate-500">Method: {text(confidence.method)}</p>
          </Card>
          <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold text-ink">Risk rules</h2>
            <p className="text-xs text-slate-500 mb-2">{text(risk.explanation)}</p>
            <p className="text-xs text-slate-600">{arr<unknown>(risk.rules_checked).length} deterministic rule(s) checked against the inventory, backups, rollback plan and configuration.</p>
          </Card>
        </div>

        <Card>
          <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Risk findings</h2></div>
          {findings.length === 0 ? <EmptyState title="No risk findings" description="No rule currently raises a finding for this project." /> : (
            <Table headers={["Severity", "Finding", "Weight", "Why", "Remediation"]}>
              {findings.map((row, index) => (
                <tr key={text(row.code) + index} className="hover:bg-slate-50">
                  <td className="td"><Badge value={text(row.severity)} /></td>
                  <td className="td font-medium">{text(row.title)}<div className="text-xs text-slate-500">{text(row.code)}</div></td>
                  <td className="td">{text(row.weight)}</td>
                  <td className="td max-w-md">{text(row.explanation)}<div className="mt-1 text-xs text-slate-500">{listText(obj(row.evidence).differences ?? obj(row.evidence).resources ?? obj(row.evidence).applications, "")}</div></td>
                  <td className="td max-w-sm">{text(row.remediation)}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        <Card>
          <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Confidence breakdown (weighted, transparent)</h2></div>
          <Table headers={["Category", "Weight", "Earned", "Checks"]}>
            {breakdown.map((row) => (
              <tr key={text(row.category)} className="hover:bg-slate-50">
                <td className="td font-medium">{text(row.title)}</td>
                <td className="td">{text(row.weight)}</td>
                <td className="td">{num(row.earned ?? row.score)}</td>
                <td className="td">
                  <div className="flex flex-wrap gap-1">
                    {arr<Row>(row.checks).map((check) => (
                      <span key={text(check.check)} className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                        {text(check.title)}: <Badge value={text(check.status)} />
                      </span>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        </Card>

        <Card className="p-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-ink">Cost optimisation (planning estimate)</h2>
            <button type="button" className="btn-ghost" disabled={busy} onClick={() => void runCost()}>Run cost analysis</button>
          </div>
          {!cost ? <p className="text-sm text-slate-500">Uses configurable sample pricing and consumes available metric history. No cloud resource is created or changed.</p> : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Stat label="Estimated monthly cost" value={`$${num(cost.total_estimated_monthly_cost_usd, 2)}`} />
                <Stat label="Potential monthly savings" value={`$${num(cost.total_potential_monthly_savings_usd, 2)}`} tone="text-emerald-600" />
                <Stat label="Resources analysed" value={text(cost.resources_analysed)} />
                <Stat label="Skipped (no metrics)" value={text(cost.resources_skipped_no_metrics)} />
              </div>
              <p className="text-xs text-slate-500">Pricing source: {text(cost.pricing_source)} · {text(cost.disclaimer)}</p>
              {arr<Row>(cost.resources).length > 0 ? (
                <Table headers={["Resource", "Side", "Monthly cost (USD)", "Avg CPU %", "Avg memory %", "Avg disk %", "Overprovisioned", "Potential saving (USD)"]}>
                  {arr<Row>(cost.resources).slice(0, 25).map((row) => (
                    <tr key={text(row.resource_id)}>
                      <td className="td">{text(row.resource_name)}</td>
                      <td className="td">{text(row.side)}</td>
                      <td className="td">{num(row.current_monthly_cost_usd, 2)}</td>
                      <td className="td">{num(obj(row.avg_utilization_percent).cpu)}</td>
                      <td className="td">{num(obj(row.avg_utilization_percent).memory)}</td>
                      <td className="td">{num(obj(row.avg_utilization_percent).storage)}</td>
                      <td className="td">{row.overprovisioned ? <Badge value="medium" label="Yes" /> : "-"}</td>
                      <td className="td">{num(row.estimated_monthly_savings_usd, 2)}</td>
                    </tr>
                  ))}
                </Table>
              ) : null}
            </div>
          )}
        </Card>

        {report ? (
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-semibold text-ink">Executive report</h2>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Stat label="Resources" value={text(obj(report.overview).total_resources)} hint={`${text(obj(report.overview).simulated_resources)} simulated`} />
              <Stat label="Dependencies" value={text(obj(report.overview).dependencies)} />
              <Stat label="Risk score" value={text(obj(report.risk_assessment).score)} hint={`Severity ${text(obj(report.risk_assessment).severity)}`} />
              <Stat label="Evidence files" value={text(obj(report.evidence_summary).count)} />
              <Stat label="Pre-cutover" value={<Badge value={text(obj(report.pre_cutover).outcome)} />} />
              <Stat label="Post-cutover" value={<Badge value={text(obj(report.post_cutover).outcome)} />} />
              <Stat label="Rollback" value={<Badge value={text(obj(report.rollback_readiness).status)} />} />
              <Stat label="Backup alerts" value={text(obj(report.backup_verification).alerts)} />
            </div>
            {arr<unknown>(report.recommended_next_steps).length > 0 ? (
              <div className="mt-4">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Recommended next steps</h3>
                <ul className="mt-1 list-disc pl-5 text-sm text-slate-700">{arr<unknown>(report.recommended_next_steps).map((step, index) => <li key={index}>{text(step)}</li>)}</ul>
              </div>
            ) : null}
            <p className="mt-3 text-xs text-slate-500">{text(report.disclaimer)}</p>
          </Card>
        ) : null}
      </div>
    </>
  );
}
