import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function fmtDate(d?: string | null, locale = "en") {
  if (!d) return "—";
  const dt = new Date(d.length === 10 ? d + "T00:00:00" : d);
  return dt.toLocaleDateString(locale === "ar" ? "ar-EG" : "en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function fmtDateTime(d?: string | null, locale = "en") {
  if (!d) return "—";
  return new Date(d).toLocaleString(locale === "ar" ? "ar-EG" : "en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export function pct(x?: number | null) {
  return `${Math.round((x ?? 0) * (x !== undefined && x !== null && x <= 1 ? 100 : 1))}%`;
}
