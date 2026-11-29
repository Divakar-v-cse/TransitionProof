import { useEffect, useState } from "react";
import { api, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { formatDateTime } from "../lib/format";
import { Badge, Card, ConfirmDialog, ErrorState, PageHeader, Pagination, SkeletonRows, Table, useToast } from "../components/ui";

interface UserRow {
  id: number;
  username: string;
  email: string;
  role: "admin" | "engineer" | "viewer";
  is_active: boolean;
  created_at: string;
}

const ROLES: UserRow["role"][] = ["viewer", "engineer", "admin"];
const LIMIT = 20;

export default function Users() {
  const { user: me } = useAuth();
  const toast = useToast();
  const [page, setPage] = useState<UserRow[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ user: UserRow; role: UserRow["role"]; active: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async (nextOffset: number) => {
    setError(null);
    try {
      const data = await api<Page<UserRow>>("/users", { query: { limit: LIMIT, offset: nextOffset } });
      setPage(data.items);
      setTotal(data.total);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  };

  useEffect(() => { void load(offset); }, [offset]);

  const apply = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      await api<UserRow>(`/users/${pending.user.id}`, {
        method: "PATCH",
        body: { role: pending.role, is_active: pending.active },
      });
      toast.push("success", `${pending.user.username} updated.`);
      setPending(null);
      await load(offset);
    } catch (cause) {
      toast.push("error", errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Users" subtitle="Role and activation are enforced by the backend; this page only asks it to change them." />
      {error ? <ErrorState message={error} onRetry={() => void load(offset)} /> : null}
      <Card>
        {page === null ? <SkeletonRows rows={6} /> : (
          <>
            <Table headers={["Username", "Email", "Role", "Status", "Created", "Change"]}>
              {page.map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  <td className="td font-medium text-ink">{row.username}{row.id === me?.id ? <span className="ml-2 text-xs text-slate-400">(you)</span> : null}</td>
                  <td className="td">{row.email}</td>
                  <td className="td"><Badge value={row.role} /></td>
                  <td className="td">{row.is_active ? "Active" : "Disabled"}</td>
                  <td className="td whitespace-nowrap">{formatDateTime(row.created_at)}</td>
                  <td className="td">
                    <button
                      type="button"
                      className="btn-ghost"
                      disabled={row.id === me?.id}
                      title={row.id === me?.id ? "You cannot change your own role" : undefined}
                      onClick={() => setPending({ user: row, role: row.role, active: row.is_active })}
                    >
                      Edit
                    </button>
                  </td>
                </tr>
              ))}
            </Table>
            <Pagination total={total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>

      <ConfirmDialog
        open={pending !== null}
        title={pending ? `Update ${pending.user.username}` : "Update user"}
        message="Role changes take effect on the user's next request. Deactivating a user does not delete their records."
        confirmLabel="Save changes"
        busy={busy}
        onCancel={() => setPending(null)}
        onConfirm={() => void apply()}
      />

      {pending ? (
        <div className="mt-4">
          <Card className="p-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="role">Role</label>
                <select
                  id="role"
                  className="input"
                  value={pending.role}
                  onChange={(event) => setPending({ ...pending, role: event.target.value as UserRow["role"] })}
                >
                  {ROLES.map((role) => <option key={role} value={role}>{role}</option>)}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="active">Account status</label>
                <select
                  id="active"
                  className="input"
                  value={pending.active ? "active" : "disabled"}
                  onChange={(event) => setPending({ ...pending, active: event.target.value === "active" })}
                >
                  <option value="active">Active</option>
                  <option value="disabled">Disabled</option>
                </select>
              </div>
            </div>
          </Card>
        </div>
      ) : null}
    </>
  );
}
