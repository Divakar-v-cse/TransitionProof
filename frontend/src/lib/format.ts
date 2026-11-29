const STATUS_STYLES: Record<string, string> = {
  passed: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  ready: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  resolved: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  mitigated: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  closed: "bg-slate-100 text-slate-700 ring-slate-200",
  completed: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  active: "bg-blue-50 text-blue-700 ring-blue-200",
  in_progress: "bg-blue-50 text-blue-700 ring-blue-200",
  conditionally_ready: "bg-amber-50 text-amber-800 ring-amber-200",
  needs_review: "bg-amber-50 text-amber-800 ring-amber-200",
  needs_improvement: "bg-amber-50 text-amber-800 ring-amber-200",
  acknowledged: "bg-amber-50 text-amber-800 ring-amber-200",
  assigned: "bg-amber-50 text-amber-800 ring-amber-200",
  accepted_risk: "bg-violet-50 text-violet-700 ring-violet-200",
  accepted: "bg-violet-50 text-violet-700 ring-violet-200",
  pending: "bg-slate-100 text-slate-600 ring-slate-200",
  draft: "bg-slate-100 text-slate-600 ring-slate-200",
  new: "bg-slate-100 text-slate-600 ring-slate-200",
  open: "bg-slate-100 text-slate-600 ring-slate-200",
  failed: "bg-rose-50 text-rose-700 ring-rose-200",
  blocked: "bg-rose-50 text-rose-700 ring-rose-200",
  not_ready: "bg-rose-50 text-rose-700 ring-rose-200",
  archived: "bg-slate-100 text-slate-500 ring-slate-200",
  critical: "bg-rose-600 text-white ring-rose-600",
  high: "bg-orange-50 text-orange-700 ring-orange-200",
  medium: "bg-amber-50 text-amber-800 ring-amber-200",
  low: "bg-slate-100 text-slate-600 ring-slate-200",
};

export function badgeClass(value: string | null | undefined): string {
  const key = (value ?? "").toLowerCase();
  return STATUS_STYLES[key] ?? "bg-slate-100 text-slate-600 ring-slate-200";
}

export function humanise(value: string | null | undefined): string {
  if (!value) return "-";
  return value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "2-digit" });
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "-";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(1)} ${units[index]}`;
}

export function scoreTone(score: number): string {
  if (score >= 90) return "text-emerald-600";
  if (score >= 75) return "text-amber-600";
  if (score >= 50) return "text-orange-600";
  return "text-rose-600";
}
