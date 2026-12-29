// Small helpers shared by the migration-assurance pages.
//
// The assurance endpoints return plain JSON objects (not one fixed schema), so pages
// narrow them defensively: a missing field renders as "-" or an empty list and never
// crashes the route.
export type Row = Record<string, unknown>;

export const obj = (value: unknown): Row =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Row) : {};

export const arr = <T = Row>(value: unknown): T[] => (Array.isArray(value) ? (value as T[]) : []);

export const text = (value: unknown): string => {
  if (value === null || value === undefined || value === "") return "-";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
};

export const num = (value: unknown, digits = 1): string => {
  if (typeof value !== "number" || Number.isNaN(value)) return "-";
  return Number.isInteger(value) ? String(value) : value.toFixed(digits);
};

export const listText = (value: unknown, empty = "none"): string => {
  const items = arr<unknown>(value).map((item) => text(item));
  return items.length ? items.join(", ") : empty;
};
