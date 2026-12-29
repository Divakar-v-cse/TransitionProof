import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise, scoreTone } from "../lib/format";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

interface ProjectRow {
  id: number;
  project_name: string;
  status: string;
  owner_username: string | null;
  created_at: string;
}

interface VerificationSummary { total: number; by_status: Record<string, number>; pass_rate_pct: number | null }
interface DriftSummary { open_count: number; open_critical: number }
interface RiskSummary { open_count: number; open_critical: number }
interface ReadinessView { latest: { overall_score: number; readiness_level: string } | null; is_stale: boolean }
interface EvidenceList { total: number }

interface FleetRow extends ProjectRow {
  evidence: number | null;
  verifications: number | null;
  passRate: number | null;
  openDrifts: number | null;
  criticalDrifts: number | null;
  openRisks: number | null;
  criticalRisks: number | null;
  readiness: number | null;
  readinessLevel: string | null;
  stale: boolean;
  failed: boolean;
}

const MAX_DETAIL = 8;

export default function Dashboard() {
  const [rows, setRows] = useState<FleetRow[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const { isAdmin } = useAuth();
  const toast = useToast();
  const [ops, setOps] = useState<Record<string, unknown> | null>(null);
  const [seeding, setSeeding] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api<Record<string, unknown>>("/migration-ops/dashboard")
      .then((result) => { if (!cancelled && result && typeof result === "object") setOps(result); })
      .catch(() => { if (!cancelled) setOps(null); });
    return () => { cancelled = true; };
  }, [reloadKey]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      setError(null);
      try {
        const projects = await api<Page<ProjectRow>>("/projects", { query: { limit: 100 } });
        const detailed = projects.items.slice(0, MAX_DETAIL);
        // Real aggregation: every number below comes from a summary endpoint. Nothing is
        // hardcoded, and no number is invented when a call fails - it stays null and the
        // cell renders as "-" instead of a confident zero.
        const enriched = await Promise.all(
          detailed.map(async (project): Promise<FleetRow> => {
            const [evidence, verification, drift, risk, readiness] = await Promise.allSettled([
              api<EvidenceList>(`/projects/${project.id}/evidence`, { query: { limit: 1 } }),
              api<VerificationSummary>(`/projects/${project.id}/verification-summary`),
              api<DriftSummary>(`/projects/${project.id}/drift-summary`),
              api<RiskSummary>(`/projects/${project.id}/risk-summary`),
              api<ReadinessView>(`/projects/${project.id}/readiness`),
            ]);
            return {
              ...project,
              evidence: evidence.status === "fulfilled" ? evidence.value.total : null,
              verifications: verification.status === "fulfilled" ? verification.value.total : null,
              passRate: verification.status === "fulfilled" ? verification.value.pass_rate_pct : null,
              failed: verification.status === "fulfilled" ? (verification.value.by_status.failed ?? 0) > 0 : false,
              openDrifts: drift.status === "fulfilled" ? drift.value.open_count : null,
              criticalDrifts: drift.status === "fulfilled" ? drift.value.open_critical : null,
              openRisks: risk.status === "fulfilled" ? risk.value.open_count : null,
              criticalRisks: risk.status === "fulfilled" ? risk.value.open_critical : null,
              readiness: readiness.status === "fulfilled" && readiness.value.latest ? readiness.value.latest.overall_score : null,
              readinessLevel: readiness.status === "fulfilled" && readiness.value.latest ? readiness.value.latest.readiness_level : null,
              stale: readiness.status === "fulfilled" ? readiness.value.is_stale : false,
            };
          }),
        );
        if (cancelled) return;
        const rest = projects.items.slice(MAX_DETAIL).map<FleetRow>((project) => ({
          ...project, evidence: null, verifications: null, passRate: null, failed: false,
          openDrifts: null, criticalDrifts: null, openRisks: null, criticalRisks: null,
          readiness: null, readinessLevel: null, stale: false,
        }));
        setRows([...enriched, ...rest]);
        setTotal(projects.total);
      } catch (cause) {
        if (!cancelled) setError(errorMessage(cause));
      }
    };
    void load();
    return () => { cancelled = true; };
  }, [reloadKey]);

  const stats = useMemo(() => {
    const list = rows ?? [];
    const counted = list.filter((row) => row.evidence !== null);
    const sum = (pick: (row: FleetRow) => number | null) =>
      counted.reduce((acc, row) => acc + (pick(row) ?? 0), 0);
    const scored = list.filter((row) => row.readiness !== null);
    return {
      total,
      active: list.filter((row) => row.status === "active" || row.status === "in_progress").length,
      blocked: list.filter((row) => row.status === "blocked").length,
      completed: list.filter((row) => row.status === "completed").length,
      evidence: sum((row) => row.evidence),
      failedVerifications: counted.filter((row) => row.failed).length,
      openDrifts: sum((row) => row.openDrifts),
      criticalDrifts: sum((row) => row.criticalDrifts),
      openRisks: sum((row) => row.openRisks),
      criticalRisks: sum((row) => row.criticalRisks),
      countedProjects: counted.length,
      averageReadiness: scored.length
        ? scored.reduce((acc, row) => acc + (row.readiness ?? 0), 0) / scored.length
        : null,
    };
  }, [rows, total]);

  const seedDemo = async () => {
    setSeeding(true);
    try {
      const result = await api<{ count?: number }>("/demo/seed", { method: "POST", body: {} });
      toast.push("success", `Loaded ${result?.count ?? 0} SIMULATED demo project(s).`);
      setReloadKey((key) => key + 1);
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
      setSeeding(false);
    }
  };

  const chartData = useMemo(
    () => (rows ?? []).filter((row) => row.readiness !== null).map((row) => ({ name: row.project_name.slice(0, 14), score: row.readiness ?? 0 })),
    [rows],
  );

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle={stats.countedProjects > 0
          ? `Aggregated from ${stats.countedProjects} project${stats.countedProjects === 1 ? "" : "s"} (detail is loaded for the ${Math.min(MAX_DETAIL, total)} most recent).`
          : "Create a project to start collecting evidence."}
        actions={
          <>
            {isAdmin ? <button type="button" className="btn-ghost" disabled={seeding} onClick={() => void seedDemo()}>{seeding ? "Loading demo data..." : "Load SIMULATED demo data"}</button> : null}
            <Link className="btn-primary" to="/projects/new">New project</Link>
          </>
        }
      />

      {error ? <ErrorState message={error} onRetry={() => setReloadKey((key) => key + 1)} /> : null}

      {rows === null && !error ? (
        <Card><SkeletonRows rows={6} /></Card>
      ) : rows && rows.length === 0 ? (
        <Card>
          <EmptyState
            title="No projects yet"
            description="A project holds the evidence, verifications, configuration comparisons and risks for one migration."
            action={isAdmin ? <button type="button" className="btn-primary" disabled={seeding} onClick={() => void seedDemo()}>{seeding ? "Loading demo data..." : "Load SIMULATED demo data"}</button> : <Link className="btn-primary" to="/projects/new">Create the first project</Link>}
          />
        </Card>
      ) : (
        <div className="space-y-6">
          {ops ? <MigrationOpsStrip ops={ops} /> : null}

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <Stat label="Projects" value={stats.total} />
            <Stat label="In progress" value={stats.active} />
            <Stat label="Blocked" value={stats.blocked} tone={stats.blocked ? "text-rose-600" : ""} />
            <Stat label="Completed" value={stats.completed} />
            <Stat label="Evidence files" value={stats.evidence} hint="Most recent projects" />
            <Stat label="Failed verifications" value={stats.failedVerifications} tone={stats.failedVerifications ? "text-rose-600" : ""} hint="Projects with at least one" />
            <Stat label="Open drifts" value={stats.openDrifts} hint={`${stats.criticalDrifts} critical`} />
            <Stat label="Open risks" value={stats.openRisks} hint={`${stats.criticalRisks} critical`} />
            <Stat
              label="Average readiness"
              value={stats.averageReadiness === null ? "-" : stats.averageReadiness.toFixed(1)}
              tone={stats.averageReadiness === null ? "" : scoreTone(stats.averageReadiness)}
              hint={stats.averageReadiness === null ? "No assessment yet" : "Across assessed projects"}
            />
          </div>

          {chartData.length > 0 ? (
            <Card className="p-4">
              <h2 className="mb-2 text-sm font-semibold text-ink">Readiness by project</h2>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: -20 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis dataKey="name" tick={{ fontSize: 11 }} stroke="#94a3b8" />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} stroke="#94a3b8" />
                    <Tooltip formatter={(value: number) => [`${value}`, "Score"]} />
                    <Bar dataKey="score" radius={[4, 4, 0, 0]}>
                      {chartData.map((entry) => (
                        <Cell key={entry.name} fill={entry.score >= 90 ? "#059669" : entry.score >= 75 ? "#d97706" : entry.score >= 50 ? "#ea580c" : "#dc2626"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          ) : null}

          <Card>
            <div className="border-b border-slate-200 px-4 py-3">
              <h2 className="text-sm font-semibold text-ink">Project health</h2>
            </div>
            <Table headers={["Project", "Status", "Evidence", "Checks", "Drift", "Risks", "Readiness", "Owner", "Created"]}>
              {(rows ?? []).map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  <td className="td">
                    <Link className="font-medium text-brand-600 hover:underline" to={`/projects/${row.id}`}>{row.project_name}</Link>
                  </td>
                  <td className="td">{humanise(row.status)}</td>
                  <td className="td">{row.evidence ?? "-"}</td>
                  <td className="td">
                    {row.verifications === null ? "-" : (
                      <span className={row.failed ? "text-rose-600" : ""}>
                        {row.verifications} / {row.passRate === null ? "-" : `${row.passRate}%`}
                      </span>
                    )}
                  </td>
                  <td className="td">{row.openDrifts ?? "-"}{row.criticalDrifts ? <span className="ml-1 text-xs text-rose-600">({row.criticalDrifts} crit)</span> : null}</td>
                  <td className="td">{row.openRisks ?? "-"}{row.criticalRisks ? <span className="ml-1 text-xs text-rose-600">({row.criticalRisks} crit)</span> : null}</td>
                  <td className="td">
                    {row.readiness === null ? "-" : (
                      <span className={scoreTone(row.readiness)}>
                        {row.readiness.toFixed(1)} {row.stale ? <span className="ml-1 text-xs text-amber-600">stale</span> : null}
                      </span>
                    )}
                  </td>
                  <td className="td">{row.owner_username ?? "-"}</td>
                  <td className="td whitespace-nowrap">{formatDateTime(row.created_at)}</td>
                </tr>
              ))}
            </Table>
          </Card>
        </div>
      )}
    </>
  );
}

/** Migration operations overview from GET /migration-ops/dashboard (real stored records). */
function MigrationOpsStrip({ ops }: { ops: Record<string, unknown> }) {
  const metrics = (ops.metrics && typeof ops.metrics === "object" ? ops.metrics : {}) as Record<string, unknown>;
  const backups = (metrics.backup_verification && typeof metrics.backup_verification === "object" ? metrics.backup_verification : {}) as Record<string, unknown>;
  const rollback = (metrics.rollback_readiness && typeof metrics.rollback_readiness === "object" ? metrics.rollback_readiness : {}) as Record<string, unknown>;
  const projects = Array.isArray(ops.projects) ? (ops.projects as Array<Record<string, unknown>>) : [];
  const n = (value: unknown) => (typeof value === "number" ? value : "-");
  return (
    <Card className="p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">Migration operations</h2>
        <span className="text-xs text-slate-500">Aggregated across all projects from validations, backups and rollback assessments</span>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
        <Stat label="Ready migrations" value={n(metrics.ready_migrations)} tone="text-emerald-600" />
        <Stat label="At-risk migrations" value={n(metrics.at_risk_migrations)} tone={Number(metrics.at_risk_migrations ?? 0) > 0 ? "text-rose-600" : ""} />
        <Stat label="Critical risks" value={n(metrics.critical_risks)} />
        <Stat label="Checks passed" value={n(metrics.passed_validation_checks)} />
        <Stat label="Checks failed" value={n(metrics.failed_validation_checks)} tone={Number(metrics.failed_validation_checks ?? 0) > 0 ? "text-rose-600" : ""} />
        <Stat label="Backups verified" value={n(backups.verified)} hint={`${n(backups.missing_or_failed)} missing/failed`} />
        <Stat label="Rollback ready" value={n(rollback.ready)} hint={`${n(rollback.not_ready)} not ready`} />
        <Stat label="Projects" value={n(metrics.total_projects)} />
      </div>
      {projects.length > 0 ? (
        <div className="mt-4">
          <Table headers={["Project", "Status", "Pre-cutover", "Post-cutover", "Risk", "Rollback", "Backup alerts", "Resources"]}>
            {projects.slice(0, 10).map((project) => (
              <tr key={String(project.project_id)} className="hover:bg-slate-50">
                <td className="td"><Link className="font-medium text-brand-600 hover:underline" to={`/projects/${project.project_id}`}>{String(project.project_name ?? "")}</Link></td>
                <td className="td"><Badge value={String(project.status ?? "")} /></td>
                <td className="td">{project.pre_cutover_outcome ? <Badge value={String(project.pre_cutover_outcome)} /> : "-"}</td>
                <td className="td">{project.post_cutover_outcome ? <Badge value={String(project.post_cutover_outcome)} /> : "-"}</td>
                <td className="td">{String(project.risk_score ?? "-")} ({String(project.risk_severity ?? "-")})</td>
                <td className="td">{project.rollback_status ? <Badge value={String(project.rollback_status)} /> : "-"}</td>
                <td className="td">{String(project.backup_alerts ?? "-")}</td>
                <td className="td">{String(project.resource_count ?? "-")}</td>
              </tr>
            ))}
          </Table>
        </div>
      ) : null}
    </Card>
  );
}
