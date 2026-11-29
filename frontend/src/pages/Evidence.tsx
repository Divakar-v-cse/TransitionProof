import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorMessage, tokenStore, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatBytes, formatDateTime, humanise } from "../lib/format";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, ConfirmDialog, EmptyState, ErrorState, PageHeader, Pagination, SkeletonRows, Table, useToast } from "../components/ui";

type Row = Record<string, unknown>;
const CATEGORIES = ["source_infrastructure", "target_infrastructure", "network_configuration", "security_configuration", "database_migration", "application_migration", "performance_test", "backup_and_recovery", "validation_report", "other"];
const LIMIT = 15;

const text = (value: unknown): string => (value === null || value === undefined || value === "" ? "-" : String(value));

export default function Evidence() {
  const { id } = useParams();
  const { canWrite, isAdmin } = useAuth();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [category, setCategory] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<Row | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async (nextOffset: number) => {
    setError(null);
    try {
      const data = await api<Page<Row>>(`/projects/${id}/evidence`, {
        query: { limit: LIMIT, offset: nextOffset, category: category || undefined },
      });
      setRows(data.items);
      setTotal(data.total);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  };

  useEffect(() => { void load(offset); }, [offset, category, id]);

  const upload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) { toast.push("error", "Choose a file first."); return; }
    const form = new FormData();
    form.append("file", file);
    form.append("category", category || "other");
    setUploading(true);
    try {
      await api<Row>(`/projects/${id}/evidence`, { method: "POST", formData: form });
      toast.push("success", `${file.name} uploaded.`);
      if (fileRef.current) fileRef.current.value = "";
      await load(offset);
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
      setUploading(false);
    }
  };

  const download = async (row: Row) => {
    try {
      // The download endpoint is authenticated, so a plain <a href> cannot work: the
      // bearer token must travel in a header. Fetch the bytes, then hand a blob to the browser.
      const response = await fetch(`/api/v1/evidence/${row.id}/download`, {
        headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` },
      });
      if (!response.ok) throw new Error(`Download failed with status ${response.status}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = String(row.file_name ?? "evidence");
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    }
  };

  const remove = async () => {
    if (!pendingDelete) return;
    setBusy(true);
    try {
      await api<void>(`/evidence/${pendingDelete.id}`, { method: "DELETE" });
      toast.push("success", "Evidence deleted.");
      setPendingDelete(null);
      await load(offset);
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Evidence" subtitle="Files a verification rule can read. JSON and CSV can prove a value; a screenshot cannot." />
      <ProjectNav />

      {canWrite ? (
        <Card className="mb-4 p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1">
              <label className="label" htmlFor="file">File</label>
              <input id="file" ref={fileRef} className="input" type="file" />
            </div>
            <div className="sm:w-64">
              <label className="label" htmlFor="category">Category</label>
              <select id="category" className="input" value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="">Other</option>
                {CATEGORIES.map((item) => <option key={item} value={item}>{humanise(item)}</option>)}
              </select>
            </div>
            <button type="button" className="btn-primary" onClick={() => void upload()} disabled={uploading}>
              {uploading ? "Uploading..." : "Upload"}
            </button>
          </div>
          <p className="mt-2 text-xs text-slate-500">Duplicates are rejected by checksum, executables are refused, and archives are inspected before storage.</p>
        </Card>
      ) : null}

      {error ? <ErrorState message={error} onRetry={() => void load(offset)} /> : null}

      <Card>
        {rows === null ? <SkeletonRows rows={5} /> : rows.length === 0 ? (
          <EmptyState title="No evidence yet" description="Upload the exports your checks will read: target inventory JSON, security configuration, validation CSV." />
        ) : (
          <>
            <Table headers={["File", "Category", "Size", "Uploaded by", "Uploaded", ""]}>
              {rows.map((row) => (
                <tr key={String(row.id)} className="hover:bg-slate-50">
                  <td className="td font-medium text-ink">{text(row.file_name)}</td>
                  <td className="td"><Badge value={String(row.category ?? "other")} /></td>
                  <td className="td whitespace-nowrap">{formatBytes(Number(row.file_size ?? 0))}</td>
                  <td className="td">{text(row.uploaded_by_username ?? row.uploaded_by)}</td>
                  <td className="td whitespace-nowrap">{formatDateTime(String(row.created_at ?? ""))}</td>
                  <td className="td">
                    <div className="flex gap-2">
                      <button type="button" className="btn-ghost" onClick={() => void download(row)}>Download</button>
                      {isAdmin ? <button type="button" className="btn-ghost text-rose-600" onClick={() => setPendingDelete(row)}>Delete</button> : null}
                    </div>
                  </td>
                </tr>
              ))}
            </Table>
            <Pagination total={total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>

      <ConfirmDialog
        open={pendingDelete !== null}
        title="Delete this evidence?"
        message="Verifications that used it keep their verdict and are marked as having lost their source file. They must be re-executed against new evidence."
        confirmLabel="Delete file"
        busy={busy}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => void remove()}
      />
    </>
  );
}
