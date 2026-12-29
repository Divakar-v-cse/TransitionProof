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
  const [members, setMembers] = useState<Array<Record<string, unknown>>>([]);
  const [users, setUsers] = useState<Array<Record<string, unknown>>>([]);
  const [memberChoice, setMemberChoice] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      setProject(await api<Project>(`/projects/${id}`));
      const memberList = await api<{ items?: Array<Record<string, unknown>> }>(`/projects/${id}/members`);
      setMembers(Array.isArray(memberList?.items) ? memberList.items : []);
      if (isAdmin) {
        try {
          const userList = await api<{ items?: Array<Record<string, unknown>> }>("/users", { query: { limit: 100 } });
          setUsers(Array.isArray(userList?.items) ? userList.items : []);
        } catch { setUsers([]); }
      }
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }, [id, isAdmin]);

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

  const addMember = async () => {
    if (!memberChoice) return;
    setBusy(true);
    try {
      await api<Record<string, unknown>>(`/projects/${id}/members`, { method: "POST", body: { user_id: Number(memberChoice) } });
      toast.push("success", "Access granted.");
      setMemberChoice("");
      await load();
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  const removeMember = async (userId: unknown) => {
    setBusy(true);
    try {
      await api<void>(`/projects/${id}/members/${String(userId)}`, { method: "DELETE" });
      toast.push("success", "Access revoked.");
      await load();
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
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
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/infrastructure`}>Inventory & dependencies</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/migration-risk`}>Migration risk & confidence</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/cutover`}>Cutover validation & rollback</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/backups`}>Backup verification</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/monitoring`}>Predictive monitoring, DR & security</Link></li>
            <li><Link className="text-brand-600 hover:underline" to={`/projects/${id}/incidents`}>Incidents & alert correlation</Link></li>
          </ul>
        </Card>
      </div>

      <Card className="mt-4 p-5">
        <h2 className="mb-1 text-sm font-semibold text-ink">Project access</h2>
        <p className="mb-3 text-xs text-slate-500">Members can view this project. Granting and revoking access is an admin action; the owner cannot be removed here.</p>
        <ul className="space-y-2 text-sm">
          {members.map((member) => (
            <li key={String(member.user_id)} className="flex flex-wrap items-center justify-between gap-2">
              <span>
                <span className="font-medium">{String(member.username ?? "")}</span>{" "}
                <span className="text-slate-500">{String(member.email ?? "")}</span>{" "}
                <Badge value={String(member.role ?? "")} />
                {String(member.user_id) === String(project.owner_id) ? <span className="ml-2 text-xs text-slate-500">owner</span> : null}
              </span>
              {isAdmin && String(member.user_id) !== String(project.owner_id) ? (
                <button type="button" className="text-xs text-rose-600 hover:underline" disabled={busy} onClick={() => void removeMember(member.user_id)}>Remove</button>
              ) : null}
            </li>
          ))}
          {members.length === 0 ? <li className="text-slate-500">Only the owner currently has access.</li> : null}
        </ul>
        {isAdmin ? (
          <div className="mt-3 flex flex-wrap items-end gap-2">
            <label className="text-xs text-slate-600">Grant access to
              <select className="input mt-1 block" value={memberChoice} onChange={(event) => setMemberChoice(event.target.value)}>
                <option value="">Select a user...</option>
                {users.filter((user) => !members.some((member) => String(member.user_id) === String(user.id))).map((user) => (
                  <option key={String(user.id)} value={String(user.id)}>{String(user.username)} ({String(user.role)})</option>
                ))}
              </select>
            </label>
            <button type="button" className="btn-ghost" disabled={busy || !memberChoice} onClick={() => void addMember()}>Add member</button>
          </div>
        ) : null}
      </Card>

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
