import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise } from "../lib/format";
import { arr, listText, obj, text, type Row } from "../lib/assurance";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

const ROLLBACK_ITEMS: Array<[string, string]> = [
  ["rollback_plan_documented", "Rollback plan documented"],
  ["previous_configuration_available", "Previous configuration available"],
  ["backup_available", "Backup available"],
  ["recovery_procedure_documented", "Recovery procedure documented"],
  ["dependencies_identified", "Required dependencies identified"],
  ["recovery_verified", "Recovery verified in a test"],
];

export default function Cutover() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [validations, setValidations] = useState<Row[] | null>(null);
  const [rollback, setRollback] = useState<Row | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  const [notes, setNotes] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      const [list, rollbackResult] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/validations`, { query: { limit: 30 } }),
        api<Row>(`/projects/${id}/rollback-assessment`).catch(() => null),
      ]);
      setValidations(arr<Row>(list.items));
      setRollback(rollbackResult ? obj(rollbackResult) : null);
    } catch (cause) { setError(errorMessage(cause)); }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const run = async (phase: "pre-cutover-validation" | "post-cutover-validation") => {
    setBusy(true);
    try {
      const result = await api<Row>(`/projects/${id}/${phase}`, { method: "POST", body: {} });
      toast.push("success", `${phase.startsWith("pre") ? "Pre-cutover" : "Post-cutover"} validation: ${text(result.outcome)}.`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const saveRollback = async () => {
    setBusy(true);
    try {
      const body: Row = { notes: notes.trim() || null };
      for (const [key] of ROLLBACK_ITEMS) body[key] = Boolean(checks[key]);
      await api<Row>(`/projects/${id}/rollback-assessments`, { method: "POST", body });
      toast.push("success", "Rollback assessment saved.");
      setNotes("");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;
  if (validations === null) return (<><PageHeader title="Cutover validation & rollback" /><ProjectNav /><Card><SkeletonRows rows={6} /></Card></>);

  const latestPre = validations.find((v) => v.phase === "pre_cutover") ?? null;
  const latestPost = validations.find((v) => v.phase === "post_cutover") ?? null;
  const renderChecks = (run: Row | null) => {
    if (!run) return <EmptyState title="No validation run yet" description="Run the validation to record its outcome and per-check evidence." />;
    return (
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge value={text(run.outcome)} />
          <span className="text-xs text-slate-500">Run {formatDateTime(text(run.created_at))}</span>
        </div>
        <Table headers={["Check", "Status", "Detail"]}>
          {arr<Row>(run.checks).map((check) => (
            <tr key={text(check.code)}>
              <td className="td font-medium">{text(check.title)}<div className="text-xs text-slate-500">{text(check.code)}</div></td>
              <td className="td"><Badge value={text(check.status)} /></td>
              <td className="td max-w-xl">{text(check.detail)}</td>
            </tr>
          ))}
        </Table>
      </div>
    );
  };

  return (
    <>
      <PageHeader
        title="Cutover validation & rollback"
        subtitle="Deterministic pre-cutover and post-cutover checks and the rollback readiness assessment."
        actions={canWrite ? (
          <>
            <button type="button" className="btn-primary" disabled={busy} onClick={() => void run("pre-cutover-validation")}>Run pre-cutover</button>
            <button type="button" className="btn-ghost" disabled={busy} onClick={() => void run("post-cutover-validation")}>Run post-cutover</button>
          </>
        ) : undefined}
      />
      <ProjectNav />

      <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Latest pre-cutover" value={<Badge value={text(latestPre?.outcome)} />} hint={latestPre ? formatDateTime(text(latestPre.created_at)) : "Not run yet"} />
          <Stat label="Latest post-cutover" value={<Badge value={text(latestPost?.outcome)} />} hint={latestPost ? formatDateTime(text(latestPost.created_at)) : "Not run yet"} />
          <Stat label="Rollback readiness" value={<Badge value={text(rollback?.status)} />} hint={rollback ? `${arr(rollback.checks).length} checks` : "Not assessed"} />
          <Stat label="Validation runs" value={validations.length} hint="Recorded history" />
        </div>

        <Card className="p-4">
          <h2 className="mb-3 text-sm font-semibold text-ink">Pre-cutover validation (go / go with conditions / no-go)</h2>
          {renderChecks(latestPre)}
        </Card>

        <Card className="p-4">
          <h2 className="mb-3 text-sm font-semibold text-ink">Post-cutover validation (passed / warnings / failed / unverified)</h2>
          {renderChecks(latestPost)}
        </Card>

        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-semibold text-ink">Rollback readiness</h2>
            {!rollback ? <p className="text-sm text-slate-500">No rollback assessment recorded yet.</p> : (
              <>
                <div className="mb-2 flex items-center gap-2 text-sm"><Badge value={text(rollback.status)} /><span className="text-xs text-slate-500">{formatDateTime(text(rollback.created_at))}</span></div>
                <ul className="space-y-1 text-sm">
                  {arr<Row>(rollback.checks).map((check) => (
                    <li key={text(check.code)} className="flex items-center justify-between gap-2">
                      <span>{text(check.title)}</span>
                      <Badge value={check.passed ? "passed" : "failed"} label={check.passed ? "Passed" : "Missing"} />
                    </li>
                  ))}
                </ul>
                {arr<unknown>(rollback.missing).length > 0 ? <p className="mt-2 text-xs text-rose-600">Missing: {listText(rollback.missing)}</p> : null}
                {rollback.notes ? <p className="mt-2 text-xs text-slate-500">{text(rollback.notes)}</p> : null}
              </>
            )}
          </Card>

          {canWrite ? (
            <Card className="p-4">
              <h2 className="mb-3 text-sm font-semibold text-ink">Record a rollback assessment</h2>
              <div className="space-y-2">
                {ROLLBACK_ITEMS.map(([key, label]) => (
                  <label key={key} className="flex items-center gap-2 text-sm text-slate-700">
                    <input type="checkbox" checked={Boolean(checks[key])} onChange={(event) => setChecks({ ...checks, [key]: event.target.checked })} />
                    {label}
                  </label>
                ))}
                <label className="block text-xs text-slate-600">Notes<textarea className="input mt-1 w-full" rows={2} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>
                <button type="button" className="btn-primary" disabled={busy} onClick={() => void saveRollback()}>Save rollback assessment</button>
              </div>
            </Card>
          ) : null}
        </div>

        <Card>
          <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Validation history</h2></div>
          {validations.length === 0 ? <EmptyState title="No validations recorded" /> : (
            <Table headers={["Phase", "Outcome", "Checks", "Passed", "Failed", "Warning", "Unverified", "Run at"]}>
              {validations.map((run) => {
                const list = arr<Row>(run.checks);
                const count = (status: string) => list.filter((check) => check.status === status).length;
                return (
                  <tr key={text(run.id)} className="hover:bg-slate-50">
                    <td className="td">{humanise(text(run.phase))}</td>
                    <td className="td"><Badge value={text(run.outcome)} /></td>
                    <td className="td">{list.length}</td>
                    <td className="td">{count("passed")}</td>
                    <td className="td">{count("failed")}</td>
                    <td className="td">{count("warning")}</td>
                    <td className="td">{count("unverified")}</td>
                    <td className="td">{formatDateTime(text(run.created_at))}</td>
                  </tr>
                );
              })}
            </Table>
          )}
        </Card>
      </div>
    </>
  );
}
