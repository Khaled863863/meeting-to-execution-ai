"use client";
import Link from "next/link";
import { useState } from "react";
import { useI18n } from "@/lib/i18n";
import { useData } from "@/lib/use-data";
import { fmtDate } from "@/lib/utils";
import { Alert, Card, Empty, PageHeader, PageLoader, Progress, Select } from "@/components/ui";
import { StatusBadge } from "@/components/status";

/* eslint-disable @typescript-eslint/no-explicit-any */
export default function ProjectsPage() {
  const { t, locale } = useI18n();
  const [status, setStatus] = useState("");
  const { data, error } = useData<any[]>(`/projects${status ? `?status=${status}` : ""}`);
  return (
    <div>
      <PageHeader title={t("Projects")} description={t("Projects generated from meetings and existing initiatives.")} actions={
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44" aria-label={t("Status")}>
          <option value="">{t("All statuses")}</option>
          {["awaiting_approval", "approved", "active", "on_hold", "completed", "rejected"].map((s) => <option key={s} value={s}>{t(s.replaceAll("_", " "))}</option>)}
        </Select>
      } />
      {error && <Alert tone="red">{error}</Alert>}
      {!data ? <PageLoader /> : data.length === 0 ? <Empty title={t("No projects")} /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.map((p) => (
            <Link key={p.id} href={`/projects/${p.id}`}>
              <Card className="h-full p-4 transition-shadow hover:shadow-md">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-mono text-xs text-muted-foreground">{p.key}</span>
                  <StatusBadge status={p.status} />
                </div>
                <h3 className="mt-1 font-medium leading-snug">{p.title}</h3>
                <p className="mt-1 line-clamp-2 text-xs text-muted-foreground" dir="auto">{p.problem_statement}</p>
                <div className="mt-3 flex items-center gap-2">
                  <Progress value={(p.metrics?.completion_rate ?? 0) * 100} />
                  <span className="text-xs tabular-nums text-muted-foreground">{Math.round((p.metrics?.completion_rate ?? 0) * 100)}%</span>
                </div>
                <div className="mt-2 flex flex-wrap gap-x-3 text-[11px] text-muted-foreground">
                  <span>{p.department ?? "—"}</span>
                  <span>{p.metrics?.total ?? 0} {t("tasks")}</span>
                  {p.metrics?.overdue?.length > 0 && <span className="text-danger">{p.metrics.overdue.length} {t("overdue")}</span>}
                  <span>{fmtDate(p.start_date, locale)} → {fmtDate(p.end_date, locale)}</span>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
