import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3 px-4 text-center">
      <p className="text-sm font-semibold uppercase tracking-wide text-slate-400">404</p>
      <h1 className="text-2xl font-semibold text-ink">This page does not exist</h1>
      <p className="max-w-md text-sm text-slate-500">The link may be out of date, or the record may have been removed by its owner.</p>
      <Link className="btn-primary mt-2" to="/">Back to dashboard</Link>
    </div>
  );
}
