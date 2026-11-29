import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorMessage, type Project } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDate, formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, ConfirmDialog, ErrorState, PageHeader, SkeletonRows, useToast } from "../components/ui";

export default function ProjectDetail() {
  const { id } = useParams();
  const { canWrite, isAdmin } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setProject(await api<Project>(`/projects/${id}`));
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const remove = async () => {
    setBusy(true);
    try {
      await api<void>(`/projects/${id}`, { method: "DELETE" });
      toast.push("success", "Project deleted.");
      navigate("/projects");
    } catch (cause) {
      toast.push("error", errorMessage(cause));
      setBusy(false);
    }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;
  if (!project) return <SkeletonRows rows={5} />;

  const fields: Array<[string, string]> = [
    ["Status", humanise(project.status)],
    ["Owner", project.owner_username ?? String(project.owner_id)],
    ["Source", project.source_environment ?? "-"],
    ["Target", project.target_environment ?? "-"],
    ["Cloud", project.cloud_provider ?? "-"],
    ["Database", project.database_type ?? "-"],
    ["Application", project.application_name ?? "-"],
    ["Migration date", formatDate(project.migration_date)],
    ["Created", formatDateTime(project.created_at)],
    ["Updated", formatDateTime(project.updated_at)],
  ];

  return (
    <>
      <PageHeader
        title={project.project_name}
        subtitle={project.description ?? undefined}
        actions={
          <>
            <Link className="btn-ghost" to="/projects">Back</Link>
            {canWrite ? <Link className="btn-ghost" to={`/projects/${id}/edit`}>Edit</Link> : null}
            {isAdmin ? <button type="button" className="btn-danger" onClick={() => setConfirmDelete(true)}>Delete</button> : null}
          </>
        }
      />
      <ProjectNav />

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <h2 className="mb-3 text-sm font-semibold text-ink">Project details</h2>
          <dl className="grid gap-4 sm:grid-cols-2">
            {fields.map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs uppercase tracking-wide text-slate-500">{label}</dt>
                <dd className="mt-1 text-sm text-ink">{label === "Status" ? <Badge value={project.status} /> : value}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-ink">Where to go next</h2>
          <ul className="mt-3 space-y-2 text-sm">
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/evidence`}>Upload evidence</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/verifications`}>Run verification checks</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/configurations`}>Add configuration snapshots</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/drifts`}>Compare configurations</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/risks`}>Assess risks</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/readiness`}>Score readiness</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/reports`}>Generate a report</Link></li>
          </ul>
        </Card>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title="Delete this project?"
        message="The database cascades this delete to its evidence, verifications, snapshots, drifts, risks and assessments. It cannot be undone from the UI."
        confirmLabel="Delete project"
        busy={busy}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() => void remove()}
      />
    </>
  );
}
