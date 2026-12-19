"use client";
import { useState } from "react";
import { useI18n } from "@/lib/i18n";
import { useData } from "@/lib/use-data";
import { cn } from "@/lib/utils";
import { Alert, Badge, Card, Empty, PageHeader, PageLoader, Progress, Select } from "@/components/ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
export default function TeamPage() {
  const { t, locale } = useI18n();
  const { data, error } = useData<any>("/team");
  const [dept, setDept] = useState("");
  if (error) return <Alert tone="red">{error}</Alert>;
  if (!data) return <PageLoader />;
  const deptName = (id: number) => { const d = data.departments.find((x: any) => x.id === id); return d ? (locale === "ar" && d.name_ar ? d.name_ar : d.name) : "—"; };
  const list = data.employees.filter((e: any) => !dept || String(e.department_id) === dept);
  const full = data.detail_level === "full";
  return (
    <div>
      <PageHeader title={t("Team")} description={<>{t(data.source)} {!full && <Badge tone="slate" className="ms-1">{t("directory view")}</Badge>}</>} actions={
        <Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-48" aria-label={t("Department")}><option value="">{t("All departments")}</option>{data.departments.map((d: any) => <option key={d.id} value={d.id}>{locale === "ar" && d.name_ar ? d.name_ar : d.name}</option>)}</Select>
      } />
      {!full && <Alert tone="neutral" className="mb-3">{t("Skills, workload and assignments are visible to managers only.")}</Alert>}
      {list.length === 0 ? <Empty title={t("No employees")} /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {list.map((e: any) => (
            <Card key={e.id} className="p-4" data-testid="employee-card">
              <div className="flex items-start justify-between gap-2">
                <div><p className="font-medium">{e.full_name}</p><p className="text-xs text-muted-foreground">{e.job_title} · {deptName(e.department_id)}</p></div>
                {e.is_manager && <Badge tone="blue">{t("manager")}</Badge>}
              </div>
              {full && (
                <>
                  <div className="mt-3 flex items-center gap-2 text-xs"><span className="w-24 text-muted-foreground">{t("Utilization")}</span><Progress value={e.utilization} className={cn(e.utilization > 100 && "[&>div]:bg-danger")} /><span className={cn("w-10 text-end tabular-nums", e.utilization > 100 && "text-danger")}>{e.utilization}%</span></div>
                  <p className="mt-1 text-[11px] text-muted-foreground">{t("{h}h open of {c}h/week · {n} open tasks", { h: Math.round(e.open_hours), c: e.capacity_hours_per_week, n: e.open_tasks })}</p>
                  <div className="mt-2 flex flex-wrap gap-1">{e.skills?.map((s: string) => <Badge key={s} tone="slate">{s}</Badge>)}</div>
                  {e.responsibilities?.length > 0 && <p className="mt-2 text-[11px] text-muted-foreground">{t("Responsible for")}: {e.responsibilities.join(", ")}</p>}
                </>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
