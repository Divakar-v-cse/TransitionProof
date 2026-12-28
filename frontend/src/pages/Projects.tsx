import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage, type Page, type Project } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDate, humanise } from "../lib/format";
import { Badge, Card, EmptyState, ErrorState, PageHeader, Pagination, SkeletonRows, Table } from "../components/ui";

const LIMIT = 15;

export default function Projects() {
  const { canWrite } = useAuth();
  const [rows, setRows] = useState<Project[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setRows(null);
    api<Page<Project>>("/projects", { query: { limit: LIMIT, offset, status: status || undefined } })
      .then((data) => { if (!cancelled) { setRows(data.items); setTotal(data.total); } })
      .catch((cause) => { if (!cancelled) setError(errorMessage(cause)); });
    return () => { cancelled = true; };
  }, [offset, status]);

  const visible = useMemo(() => {
    if (!rows) return null;
    const term = search.trim().toLowerCase();
    if (!term) return rows;
    // Filtering the current page client-side; the status filter is a real query parameter
    // so it also narrows `total`, which is what the pager counts.
    return rows.filter((row) => row.project_name.toLowerCase().includes(term));
  }, [rows, search]);

  return (
    <>
      <PageHeader
        title="Projects"
        subtitle="Each project is one migration: its evidence, checks, configuration comparison and risks."
        actions={canWrite ? <Link className="btn-primary" to="/projects/new">New project</Link> : undefined}
      />

      <div className="mb-4 flex flex-col gap-2 sm:flex-row">
        {/* aria-label because the placeholder disappears once typing starts, and a
            <select> with no label is read out only as "combobox" by a screen reader. */}
        <input className="input sm:max-w-xs" aria-label="Search projects" placeholder="Search this page..." value={search} onChange={(event) => setSearch(event.target.value)} />
        <select className="input sm:max-w-[12rem]" aria-label="Filter by status" value={status} onChange={(event) => { setOffset(0); setStatus(event.target.value); }}>
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="in_progress">In progress</option>
          <option value="blocked">Blocked</option>
          <option value="completed">Completed</option>
          <option value="archived">Archived</option>
        </select>
      </div>

      {error ? <ErrorState message={error} onRetry={() => setOffset(offset)} /> : null}

      <Card>
        {visible === null ? <SkeletonRows rows={6} /> : visible.length === 0 ? (
          <EmptyState
            title={search || status ? "No project matches these filters" : "No projects yet"}
            description={search || status ? "Clear the filters to see everything." : "Create a project to start recording evidence."}
            action={canWrite ? <Link className="btn-primary" to="/projects/new">Create project</Link> : undefined}
          />
        ) : (
          <>
            <Table headers={["Project", "Status", "Source", "Target", "Migration date", "Owner"]}>
              {visible.map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  <td className="td">
                    <Link className="font-medium text-brand-600 hover:underline" to={`/projects/${row.id}`}>{row.project_name}</Link>
                    {row.application_name ? <p className="text-xs text-slate-500">{row.application_name}</p> : null}
                  </td>
                  <td className="td"><Badge value={row.status} /></td>
                  <td className="td">{row.source_environment}</td>
                  <td className="td">{row.target_environment}</td>
                  <td className="td whitespace-nowrap">{formatDate(row.migration_date)}</td>
                  <td className="td">{row.owner_username ?? humanise(String(row.owner_id))}</td>
                </tr>
              ))}
            </Table>
            <Pagination total={total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  );
}
