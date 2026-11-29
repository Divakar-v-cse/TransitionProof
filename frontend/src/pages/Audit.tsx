import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, type Page } from "../lib/api";
import { formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, Pagination, SkeletonRows, Table } from "../components/ui";

type Row = Record<string, unknown>;
const LIMIT = 25;
const text = (v: unknown) => (v === null || v === undefined || v === "" ? "-" : String(v));

export default function Audit() {
  const { id } = useParams();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [action, setAction] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setRows(null);
    api<Page<Row>>(`/projects/${id}/audit-logs`, {
      query: {
        limit: LIMIT,
        offset,
        action: action || undefined,
        from: from ? new Date(from).toISOString() : undefined,
        to: to ? new Date(to).toISOString() : undefined,
      },
    })
      .then((data) => { if (!cancelled) { setRows(data.items); setTotal(data.total); } })
      .catch((cause) => { if (!cancelled) setError(errorMessage(cause)); });
    return () => { cancelled = true; };
  }, [id, offset, action, from, to]);

  return (
    <>
      <PageHeader title="Audit history" subtitle="Append-only record of who changed what. Passwords, tokens and file contents are never stored here." />
      <ProjectNav />

      <div className="mb-4 grid gap-2 sm:grid-cols-3">
        <input className="input" placeholder="Filter by action, e.g. evidence.upload" value={action} onChange={(event) => { setOffset(0); setAction(event.target.value); }} />
        <div><label className="label" htmlFor="from">From</label><input id="from" className="input" type="date" value={from} onChange={(event) => { setOffset(0); setFrom(event.target.value); }} /></div>
        <div><label className="label" htmlFor="to">To</label><input id="to" className="input" type="date" value={to} onChange={(event) => { setOffset(0); setTo(event.target.value); }} /></div>
      </div>

      {error ? <ErrorState message={error} onRetry={() => setOffset(offset)} /> : null}
      <Card>
        {rows === null ? <SkeletonRows rows={6} /> : rows.length === 0 ? (
          <EmptyState title="No audit activity" description="Activity appears here as soon as someone uploads evidence, executes a check or changes a status." />
        ) : (
          <>
            <Table headers={["When", "Actor", "Action", "Entity", "Description"]}>
              {rows.map((row) => (
                <tr key={String(row.id)} className="hover:bg-slate-50">
                  <td className="td whitespace-nowrap">{formatDateTime(String(row.timestamp ?? row.created_at ?? ""))}</td>
                  <td className="td">{text(row.username ?? row.user_id)}</td>
                  <td className="td"><Badge value={String(row.action ?? "")} label={humanise(String(row.action ?? ""))} /></td>
                  <td className="td text-xs text-slate-500">{text(row.entity_type)}{row.entity_id ? ` #${String(row.entity_id)}` : ""}</td>
                  <td className="td">{text(row.description)}</td>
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
