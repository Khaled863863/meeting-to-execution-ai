"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { cn, fmtDate } from "@/lib/utils";
import { Alert, Button, Card, Empty, Input, PageHeader, PageLoader, Progress, Select } from "@/components/ui";
import { StatusBadge } from "@/components/status";

/* eslint-disable @typescript-eslint/no-explicit-any */
export default function TasksPage() {
  const { t } = useI18n();
  const { me } = useSession();
  const [mine, setMine] = useState(true);
  const { data, error, reload } = useData<any[]>(`/tasks${mine ? "?mine=true" : ""}`);
  return (
    <div>
      <PageHeader title={t("Tasks")} description={me?.employee_id ? t("Update progress on your tasks. Status changes sync to Jira under the status-sync policy.") : t("Your account is not linked to an employee profile, so no tasks are assigned to you.")} actions={
        me?.role !== "employee" && <Select value={mine ? "mine" : "all"} onChange={(e) => setMine(e.target.value === "mine")} className="w-48"><option value="mine">{t("My tasks")}</option><option value="all">{t("All tasks in scope")}</option></Select>
      } />
      {error && <Alert tone="red">{error}</Alert>}
      {!data ? <PageLoader /> : data.length === 0 ? <Empty title={t("No tasks")} /> : (
        <div className="space-y-2">{data.map((x) => <TaskRow key={x.id} task={x} reload={reload} />)}</div>
      )}
    </div>
  );
}

function TaskRow({ task, reload }: { task: any; reload: () => void }) {
  const { t, locale } = useI18n();
  const { me, can } = useSession();
  const [progress, setProgress] = useState(task.progress);
  const [status, setStatus] = useState(task.execution_status);
  const [blocker, setBlocker] = useState(task.blocker_note ?? "");
  const [msg, setMsg] = useState<{ tone: "green" | "red"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const editable = task.approval_status === "approved" && (can("tasks.update") || (can("tasks.update_own") && task.assignee_id === me?.employee_id));
  const overdue = task.due_date && task.due_date < new Date().toISOString().slice(0, 10) && task.execution_status !== "completed";
  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.patch(`/tasks/${task.id}/progress`, { progress, execution_status: status, blocker_note: blocker });
      setMsg({ tone: "green", text: r.jira_sync?.synced ? t("Saved. Jira issue {key} status synchronized ({mode}).", { key: r.jira_sync.key, mode: r.jira_sync.simulated ? t("simulated") : t("live") }) : t("Saved.") });
      reload();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="p-3" data-testid="task-row">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-muted-foreground">{task.key}</span>
        <Link href={`/projects/${task.project_id}`} className="font-medium hover:underline" dir="auto">{task.title}</Link>
        <StatusBadge status={task.execution_status} />
        {task.approval_status !== "approved" && <StatusBadge status={task.approval_status} />}
        <span className={cn("ms-auto text-xs", overdue ? "text-danger" : "text-muted-foreground")}>{t("due")} {fmtDate(task.due_date, locale)}</span>
      </div>
      <p className="mt-0.5 text-xs text-muted-foreground">{task.assignee ?? t("unassigned")}</p>
      {editable ? (
        <div className="mt-2 grid items-end gap-2 md:grid-cols-[1fr_180px_1fr_auto]">
          <label className="text-xs text-muted-foreground">{t("Progress")} {progress}%<input type="range" className="block w-full" min={0} max={100} step={5} value={progress} onChange={(e) => setProgress(Number(e.target.value))} /></label>
          <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label={t("Status")}>{["not_started", "in_progress", "blocked", "completed"].map((c) => <option key={c} value={c}>{t(c.replaceAll("_", " "))}</option>)}</Select>
          <Input placeholder={t("Blocker (if any)")} value={blocker} onChange={(e) => setBlocker(e.target.value)} />
          <Button size="sm" onClick={save} loading={busy}>{t("Save")}</Button>
        </div>
      ) : <Progress value={task.progress} className="mt-2" />}
      {msg && <Alert tone={msg.tone} className="mt-2">{msg.text}</Alert>}
    </Card>
  );
}
