import { useState } from "react";
import type { ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";

const linkBase = "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition";

function itemClass(active: boolean): string {
  return active ? `${linkBase} bg-brand-50 text-brand-700` : `${linkBase} text-slate-600 hover:bg-slate-100 hover:text-ink`;
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout, isAdmin } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="min-h-screen bg-surface">
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
        <Link to="/" className="text-base font-semibold text-ink">TransitionProof</Link>
        <button type="button" className="btn-ghost" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
          Menu
        </button>
      </header>

      <div className="flex">
        <aside className={`${open ? "block" : "hidden"} w-full shrink-0 border-b border-slate-200 bg-white p-4 lg:block lg:w-64 lg:border-b-0 lg:border-r lg:min-h-screen`}>
          <div className="mb-6 hidden lg:block">
            <Link to="/" className="block text-lg font-semibold text-ink">TransitionProof</Link>
            <p className="mt-1 text-xs text-slate-500">Migration verification and readiness</p>
          </div>

          <nav className="space-y-1">
            <NavLink to="/" end className={({ isActive }) => itemClass(isActive)}>Dashboard</NavLink>
            <NavLink to="/projects" className={({ isActive }) => itemClass(isActive)}>Projects</NavLink>
            {isAdmin ? <NavLink to="/admin/users" className={({ isActive }) => itemClass(isActive)}>Users</NavLink> : null}
            <NavLink to="/profile" className={({ isActive }) => itemClass(isActive)}>Profile</NavLink>
          </nav>

          <div className="mt-8 rounded-lg bg-slate-50 p-3">
            <p className="truncate text-sm font-medium text-ink">{user?.username}</p>
            <p className="truncate text-xs text-slate-500">{user?.email}</p>
            <p className="mt-2 inline-flex rounded-full bg-white px-2 py-0.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-200">
              {user?.role}
            </p>
            <button type="button" className="btn-ghost mt-3 w-full" onClick={handleLogout}>
              Sign out
            </button>
          </div>
        </aside>

        <main className="min-w-0 flex-1 p-4 sm:p-6 lg:p-8">{children}</main>
      </div>
    </div>
  );
}
