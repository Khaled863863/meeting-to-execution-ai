"use client";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, ClipboardCheck, FolderKanban, Lightbulb, ListChecks, Mic, Scale } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { fmtDate, fmtDateTime } from "@/lib/utils";
import { Alert, Card, CardContent, CardHeader, CardTitle, Empty, PageHeader, PageLoader, Stat } from "@/components/ui";
import { StatusBadge } from "@/components/status";

const STATUS_COLORS: Record<string, string> = { not_started: "#94a3b8", in_progress: "#1f4fd1", blocked: "#c62828", completed: "#0f8a5f" };

export default function Dashboard() {
  const { t, locale } = useI18n();
  const { me } = useSession();
  const { data, error } = useData("/dashboard");
  if (error) return <Alert tone="red">{error}</Alert>;
  if (!data) return <PageLoader />;
  const months = Object.entries(data.meetings_by_month as Record<string, number>).map(([m, n]) => ({ month: m, meetings: n }));
  const statuses = Object.entries(data.task_status as Record<string, number>).map(([k, v]) => ({ name: k, value: v }));
  return (
    <div>
      <PageHeader title={t("Welcome, {name}", { name: me?.user.name.split(" ")[0] ?? "" })} description={t("Execution overview for the meetings and projects you are authorized to see.")} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={t("Meetings processed")} value={data.meetings_processed} icon={<Mic />} />
        <Stat label={t("Ideas captured")} value={data.ideas_captured} icon={<Lightbulb />} />
        <Stat label={t("Decisions recorded")} value={data.decisions_recorded} icon={<Scale />} />
        <Stat label={t("Tasks generated")} value={data.tasks_generated} icon={<ListChecks />} />
        <Stat label={t("Pending approvals")} value={data.approvals_pending} icon={<ClipboardCheck />} tone={data.approvals_pending ? "amber" : undefined} hint={t("{n} tasks awaiting approval", { n: data.tasks_awaiting_approval })} />
        <Stat label={t("Active projects")} value={data.active_projects} icon={<FolderKanban />} />
        <Stat label={t("Overdue tasks")} value={data.overdue_tasks} icon={<AlertTriangle />} tone={data.overdue_tasks ? "red" : undefined} />
        <Stat label={t("Completion rate")} value={`${Math.round(data.completion_rate)}%`} icon={<CheckCircle2 />} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader><CardTitle>{t("Meetings per month")}</CardTitle></CardHeader>
          <CardContent className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={months} margin={{ left: -20 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e6ec" />
                <XAxis dataKey="month" fontSize={11} reversed={locale === "ar"} />
                <YAxis allowDecimals={false} fontSize={11} orientation={locale === "ar" ? "right" : "left"} />
                <Tooltip />
                <Bar dataKey="meetings" name={t("Meetings")} fill="#1f4fd1" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>{t("Task status")}</CardTitle></CardHeader>
          <CardContent className="h-56">
            {statuses.some((s) => s.value) ? (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={statuses} dataKey="value" nameKey="name" innerRadius={45} outerRadius={75} paddingAngle={2} isAnimationActive={false}>
                    {statuses.map((s) => <Cell key={s.name} fill={STATUS_COLORS[s.name] ?? "#64748b"} />)}
                  </Pie>
                  <Tooltip formatter={(v, n) => [v, t(String(n).replaceAll("_", " "))]} />
                </PieChart>
              </ResponsiveContainer>
            ) : <Empty title={t("No approved tasks yet")} />}
            <div className="flex flex-wrap justify-center gap-3 text-[11px]">
              {statuses.map((s) => (
                <span key={s.name} className="flex items-center gap-1"><span className="size-2 rounded-full" style={{ background: STATUS_COLORS[s.name] }} />{t(s.name.replaceAll("_", " "))} ({s.value})</span>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader><CardTitle>{t("Upcoming deadlines")}</CardTitle></CardHeader>
          <CardContent className="space-y-2">
            {data.upcoming_deadlines.length === 0 && <p className="text-xs text-muted-foreground">{t("Nothing due in the next 14 days.")}</p>}
            {data.upcoming_deadlines.map((x: any) => ( // eslint-disable-line @typescript-eslint/no-explicit-any
              <Link key={x.id} href={`/projects/${x.project_id}`} className="flex items-center justify-between gap-2 rounded px-1 py-1 text-sm hover:bg-muted">
                <span className="truncate"><span className="font-mono text-xs text-muted-foreground">{x.key}</span> {x.title}</span>
                <span className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground"><StatusBadge status={x.status} />{fmtDate(x.due_date, locale)}</span>
              </Link>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>{t("Overdue")}</CardTitle></CardHeader>
          <CardContent className="space-y-2">
            {data.overdue.length === 0 && <p className="text-xs text-muted-foreground">{t("No overdue tasks.")}</p>}
            {data.overdue.map((x: any) => ( // eslint-disable-line @typescript-eslint/no-explicit-any
              <Link key={x.id} href={`/projects/${x.project_id}`} className="flex items-center justify-between gap-2 rounded px-1 py-1 text-sm hover:bg-muted">
                <span className="truncate"><span className="font-mono text-xs text-muted-foreground">{x.key}</span> {x.title}</span>
                <span className="shrink-0 text-xs text-danger">{fmtDate(x.due_date, locale)}</span>
              </Link>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>{t("Recent activity")}</CardTitle></CardHeader>
          <CardContent className="max-h-72 space-y-1.5 overflow-y-auto scrollbar-thin">
            {data.recent_activity.map((a: any, i: number) => ( // eslint-disable-line @typescript-eslint/no-explicit-any
              <div key={i} className="flex items-center justify-between gap-2 text-xs">
                <span className="truncate font-mono">{a.action}</span>
                <span className="shrink-0 text-muted-foreground">{fmtDateTime(a.created_at, locale)}</span>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
