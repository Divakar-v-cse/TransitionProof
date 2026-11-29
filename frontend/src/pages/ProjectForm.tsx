import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, errorMessage, type Project } from "../lib/api";
import { Card, Field, PageHeader, Spinner, useToast } from "../components/ui";

const EMPTY = {
  project_name: "",
  description: "",
  source_environment: "",
  target_environment: "",
  cloud_provider: "aws",
  database_type: "",
  application_name: "",
  migration_date: "",
};

export default function ProjectForm() {
  const { id } = useParams();
  const editing = Boolean(id);
  const navigate = useNavigate();
  const toast = useToast();
  const [form, setForm] = useState(EMPTY);
  const [loading, setLoading] = useState(editing);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    api<Project>(`/projects/${id}`)
      .then((project) =>
        setForm({
          project_name: project.project_name ?? "",
          description: project.description ?? "",
          source_environment: project.source_environment ?? "",
          target_environment: project.target_environment ?? "",
          cloud_provider: project.cloud_provider ?? "aws",
          database_type: project.database_type ?? "",
          application_name: project.application_name ?? "",
          migration_date: project.migration_date ?? "",
        }),
      )
      .catch((cause) => setError(errorMessage(cause)))
      .finally(() => setLoading(false));
  }, [id]);

  const set = (key: keyof typeof EMPTY) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((current) => ({ ...current, [key]: event.target.value }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const payload = {
      ...form,
      description: form.description || null,
      application_name: form.application_name || null,
      migration_date: form.migration_date || null,
    };
    try {
      if (editing) {
        await api<Project>(`/projects/${id}`, { method: "PUT", body: payload });
        toast.push("success", "Project updated.");
        navigate(`/projects/${id}`);
      } else {
        const created = await api<Project>("/projects", { method: "POST", body: payload });
        toast.push("success", "Project created.");
        navigate(`/projects/${created.id}`);
      }
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <Spinner label="Loading project..." />;

  return (
    <>
      <PageHeader title={editing ? "Edit project" : "New project"} subtitle="Every field except description and application name is required by the API." />
      {error ? <p className="mb-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p> : null}
      <form onSubmit={submit} className="space-y-4">
        <Card className="grid gap-4 p-5 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <Field label="Project name">
              <input className="input" required value={form.project_name} onChange={set("project_name")} />
            </Field>
          </div>
          <div className="sm:col-span-2">
            <Field label="Description" hint="What is moving, and why.">
              <textarea className="input min-h-[88px]" value={form.description} onChange={set("description")} />
            </Field>
          </div>
          <Field label="Source environment"><input className="input" required value={form.source_environment} onChange={set("source_environment")} /></Field>
          <Field label="Target environment"><input className="input" required value={form.target_environment} onChange={set("target_environment")} /></Field>
          <Field label="Cloud provider"><input className="input" required value={form.cloud_provider} onChange={set("cloud_provider")} /></Field>
          <Field label="Database type"><input className="input" required value={form.database_type} onChange={set("database_type")} /></Field>
          <Field label="Application name" hint="Optional: the hostname or service name."><input className="input" value={form.application_name} onChange={set("application_name")} /></Field>
          <Field label="Migration date" hint="Optional. Used for planning, not enforcement."><input className="input" type="date" value={form.migration_date} onChange={set("migration_date")} /></Field>
        </Card>
        <div className="flex gap-2">
          <button type="submit" className="btn-primary" disabled={busy}>{busy ? "Saving..." : editing ? "Save changes" : "Create project"}</button>
          <button type="button" className="btn-ghost" onClick={() => navigate(-1)}>Cancel</button>
        </div>
      </form>
    </>
  );
}
