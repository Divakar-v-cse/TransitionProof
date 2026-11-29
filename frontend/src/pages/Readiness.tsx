import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime, humanise, scoreTone } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));

interface View {
  latest: Row | null;
  is_stale: boolean;
  history_count: number;
}

export default function Readiness() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [view, setView] = useState<View | null>(null);
  const [history, setHistory] = useState<Row[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setError(null);
    try {
      const [current, past] = await Promise.all([
        api<View>(`/projects/${id}/readiness`),
        api<Page<Row>>(`/projects/${id}/readiness-history`, { query: { limit: 20 } }),
      ]);
      setView(current);
      setHistory(past.items);
    } catch (cause) { setError(errorMessage(cause)); }
  };

  useEffect(() => { void load(); }, [id]);

  const assess = async () => {
    setBusy(true);
    try {
      await api<Row>(`/projects/${id}/readiness-assessment`, { method: "POST", body: {} });
      toast.push("success", "Assessment stored. Earlier assessments are preserved.");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const latest = view?.latest ?? null;
  const dimensions = (latest?.dimension_scores ?? []) as Row[];
  const blockers = (latest?.blocking_reasons ?? []) as string[];
  const counts = (latest?.counts ?? {}) as Record<string, number>;
  const score = Number(latest?.overall_score ?? 0);

  return (
    <>
      <PageHeader
        title="Migration readiness"
        subtitle="Weighted score with safety gates. A high average cannot hide a critical failure."
        actions={canWrite ? <button type="button" className="btn-primary" onClick={() => void assess()} disabled={busy}>{busy ? "Assessing..." : "Run assessment"}</button> : undefined}
      />
      <ProjectNav />

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      {view === null ? <SkeletonRows rows={5} /> : !latest ? (
        <Card><EmptyState title="Not assessed yet" description="Readiness is computed from evidence, verifications, drift and risks. Run an assessment when those exist." /></Card>
      ) : (
        <div className="space-y-4">
          <Card className="p-5">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-xs uppercase tracking-wide text-slate-500">Overall score</p>
                <p className={`mt-1 text-4xl font-semibold ${scoreTone(score)}`}>{score.toFixed(1)}</p>
                <p className="mt-1 text-sm text-slate-500">out of 100 - {humanise(String(latest.readiness_level ?? ""))}</p>
              </div>
              <div className="flex flex-col items-start gap-2 sm:items-end">
                <Badge value={String(latest.readiness_level ?? "")} />
                {view.is_stale ? <span className="text-xs font-medium text-amber-700">Inputs changed since this assessment</span> : <span className="text-xs text-slate-500">Current</span>}
                <span className="text-xs text-slate-500">Assessed {formatDateTime(String(latest.created_at ?? ""))}</span>
                <span className="text-xs text-slate-500">{view.history_count} assessment(s) on record</span>
              </div>
            </div>
          </Card>

          {blockers.length > 0 ? (
            <Card className="border-rose-200 p-5">
              <h2 className="text-sm font-semibold text-rose-700">Blocking reasons ({blockers.length})</h2>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-rose-700">
                {blockers.map((reason) => <li key={reason}>{reason}</li>)}
              </ul>
            </Card>
          ) : (
            <Card className="border-emerald-200 p-5"><p className="text-sm text-emerald-700">No blocking reasons recorded for this assessment.</p></Card>
          )}

          <Card>
            <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Dimension breakdown</h2></div>
            <Table headers={["Dimension", "Weight", "Score", "Points", "Detail"]}>
              {dimensions.map((row) => (
                <tr key={String(row.dimension)}>
                  <td className="td font-medium text-ink">{humanise(String(row.dimension))}</td>
                  <td className="td">{text(row.weight)}</td>
                  <td className={`td font-semibold ${scoreTone(Number(row.score ?? 0))}`}>{text(row.score)}</td>
                  <td className="td">{text(row.weighted_points)}</td>
                  <td className="td text-xs text-slate-500">{text(row.detail)}</td>
                </tr>
              ))}
            </Table>
          </Card>

          <Card className="p-5">
            <h2 className="mb-3 text-sm font-semibold text-ink">Counts behind the score</h2>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {Object.entries(counts).map(([key, value]) => (
                <div key={key}>
                  <p className="text-xs uppercase tracking-wide text-slate-500">{humanise(key)}</p>
                  <p className="mt-1 text-lg font-semibold text-ink">{String(value)}</p>
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">History</h2></div>
            {history.length === 0 ? <EmptyState title="No history" /> : (
              <Table headers={["Assessed", "Score", "Level", "Blockers"]}>
                {history.map((row) => (
                  <tr key={String(row.id)}>
                    <td className="td whitespace-nowrap">{formatDateTime(String(row.created_at ?? ""))}</td>
                    <td className={`td font-semibold ${scoreTone(Number(row.overall_score ?? 0))}`}>{Number(row.overall_score ?? 0).toFixed(1)}</td>
                    <td className="td"><Badge value={String(row.readiness_level ?? "")} /></td>
                    <td className="td">{text(row.blocking_count)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
