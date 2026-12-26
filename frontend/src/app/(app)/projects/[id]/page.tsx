"use client";
import Link from "next/link";
import { use, useMemo, useState } from "react";
import { AlertTriangle, CalendarClock, ExternalLink, FileBarChart, Link2, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { cn, fmtDate, fmtDateTime } from "@/lib/utils";
import {
  Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Dialog, DialogContent, Field, Input, PageLoader, Progress, Select, Stat, Table, Tabs, Td, Textarea, Th,
} from "@/components/ui";
import { SimulatedBadge, StatusBadge } from "@/components/status";

/* eslint-disable @typescript-eslint/no-explicit-any */
type View = "board" | "table" | "timeline" | "overview" | "reports";
const COLUMNS = ["not_started", "in_progress", "blocked", "completed"];

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const { data, error, reload } = useData<any>(`/projects/${id}`);
  const [view, setView] = useState<View>("board");
  const [selected, setSelected] = useState<any>(null);
  const [notice, setNotice] = useState("");
  if (error) return <Alert tone="red">{error}</Alert>;
  if (!data) return <PageLoader />;
  const p = data.project;
  const m = data.metrics;
  const top = data.tasks.filter((x: any) => !x.parent_task_id);
  const pending = data.approvals.filter((a: any) => a.status === "pending");

  const genReport = async () => {
    await api.post(`/projects/${p.id}/report`);
    setNotice(t("Progress report generated."));
    setView("reports");
    reload();
  };

  return (
    <div>
      <Link href="/projects" className="text-xs text-muted-foreground hover:underline">← {t("Projects")}</Link>
      <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight"><span className="font-mono text-base text-muted-foreground">{p.key}</span> {p.title}</h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <StatusBadge status={p.status} />
            <span>{p.department ?? "—"}</span>
            {p.owner && <span>· {t("owner")}: {p.owner}</span>}
            <span>· {fmtDate(p.start_date, locale)} → {fmtDate(p.end_date, locale)}</span>
            {p.source_meeting_id && <Link className="text-primary hover:underline" href={`/meetings/${p.source_meeting_id}`}>· {t("source meeting")}</Link>}
          </div>
        </div>
        <div className="flex gap-2">
          {pending.length > 0 && <Link href="/approvals"><Button variant="outline">{t("{n} pending approval(s)", { n: pending.length })}</Button></Link>}
          {can("reports.read") && <Button variant="outline" onClick={genReport}><FileBarChart />{t("Generate report")}</Button>}
        </div>
      </div>
      {notice && <Alert tone="green" className="mt-3">{notice}</Alert>}

      <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label={t("Tasks")} value={m.total} />
        <Stat label={t("Completed")} value={m.completed} />
        <Stat label={t("Average progress")} value={`${Math.round(m.avg_progress)}%`} />
        <Stat label={t("Overdue")} value={m.overdue.length} tone={m.overdue.length ? "red" : undefined} />
        <Stat label={t("Blocked")} value={m.blocked.length} tone={m.blocked.length ? "amber" : undefined} />
      </div>

      {data.warnings.length > 0 && (
        <Alert tone="amber" className="mt-3" title={t("Dependency & timeline warnings")}>
          <ul className="list-disc ps-5">{data.warnings.map((w: any, i: number) => <li key={i}><Badge tone={w.severity === "high" ? "red" : "amber"} className="me-1">{t(w.type.replaceAll("_", " "))}</Badge>{w.message}</li>)}</ul>
        </Alert>
      )}

      <Tabs<View> className="mt-4" value={view} onChange={setView} tabs={[
        { value: "board", label: t("Board") }, { value: "table", label: t("Tasks") }, { value: "timeline", label: t("Timeline") },
        { value: "overview", label: t("Overview") }, { value: "reports", label: t("Reports & follow-ups") },
      ]} />
      <div className="mt-4">
        {view === "board" && <Board tasks={top} onOpen={setSelected} reload={reload} meEmployee={me?.employee_id} />}
        {view === "table" && <TaskTable tasks={top} subtasks={data.tasks} onOpen={setSelected} />}
        {view === "timeline" && <Gantt project={p} tasks={top} ext={data.external_dependencies} deps={data.dependencies} />}
        {view === "overview" && <Overview data={data} />}
        {view === "reports" && <Reports data={data} />}
      </div>
      {selected && <TaskDialog task={data.tasks.find((x: any) => x.id === selected.id) ?? selected} all={[...data.tasks, ...data.external_dependencies]} deps={data.dependencies} onClose={() => setSelected(null)} reload={reload} />}
    </div>
  );
}

function Board({ tasks, onOpen, reload, meEmployee }: { tasks: any[]; onOpen: (t: any) => void; reload: () => void; meEmployee?: number | null }) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [err, setErr] = useState("");
  const [drag, setDrag] = useState<number | null>(null);
  const move = async (task: any, status: string) => {
    setErr("");
    try {
      await api.patch(`/tasks/${task.id}/progress`, { execution_status: status, progress: status === "completed" ? 100 : undefined });
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const canMove = (task: any) => task.approval_status === "approved" && (can("tasks.update") || (can("tasks.update_own") && task.assignee_id === meEmployee));
  const drafts = tasks.filter((x) => x.approval_status !== "approved");
  return (
    <div>
      {err && <Alert tone="red" className="mb-2">{err}</Alert>}
      {drafts.length > 0 && <Alert tone="blue" className="mb-3">{t("{n} task(s) are drafts awaiting approval; they cannot be started until a manager approves publication.", { n: drafts.length })}</Alert>}
      <div className="grid gap-3 md:grid-cols-4">
        {COLUMNS.map((col) => (
          <div key={col} className="rounded-lg bg-muted/60 p-2" onDragOver={(e) => e.preventDefault()} onDrop={() => { const task = tasks.find((x) => x.id === drag); if (task && task.execution_status !== col && canMove(task)) move(task, col); setDrag(null); }} data-testid={`column-${col}`}>
            <p className="mb-2 flex items-center justify-between px-1 text-xs font-medium text-muted-foreground">{t(col.replaceAll("_", " "))}<span>{tasks.filter((x) => x.execution_status === col).length}</span></p>
            <div className="space-y-2">
              {tasks.filter((x) => x.execution_status === col).map((x) => (
                <button key={x.id} draggable={canMove(x)} onDragStart={() => setDrag(x.id)} onClick={() => onOpen(x)} className={cn("w-full rounded-md border border-border bg-surface p-2.5 text-start shadow-sm hover:border-primary/50", !canMove(x) && "cursor-pointer")}>
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-mono text-[11px] text-muted-foreground">{x.key}</span>
                    {x.approval_status !== "approved" ? <StatusBadge status={x.approval_status} /> : <StatusBadge status={x.priority} />}
                  </div>
                  <p className="mt-1 line-clamp-2 text-sm" dir="auto">{x.title}</p>
                  <Progress value={x.progress} className="mt-2" />
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-muted-foreground">
                    <span className="truncate">{x.assignee ?? (x.recommended_assignee ? `${t("rec.")} ${x.recommended_assignee}` : t("unassigned"))}</span>
                    <span className={cn(x.due_date && x.due_date < new Date().toISOString().slice(0, 10) && x.execution_status !== "completed" && "text-danger")}>{fmtDate(x.due_date, locale)}</span>
                  </div>
                  {x.external && <span className="mt-1 inline-flex items-center gap-1 text-[10px] text-muted-foreground">Jira {x.external.external_id} {x.external.simulated && `(${t("simulated")})`}</span>}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function TaskTable({ tasks, subtasks, onOpen }: { tasks: any[]; subtasks: any[]; onOpen: (t: any) => void }) {
  const { t, locale } = useI18n();
  return (
    <Table>
      <thead><tr><Th>{t("Key")}</Th><Th>{t("Task")}</Th><Th>{t("Assignee")}</Th><Th>{t("Due")}</Th><Th>{t("Effort")}</Th><Th>{t("Approval")}</Th><Th>{t("Status")}</Th><Th>{t("Progress")}</Th><Th>Jira</Th></tr></thead>
      <tbody>
        {tasks.map((x) => (
          <tr key={x.id} className="cursor-pointer hover:bg-muted/40" onClick={() => onOpen(x)}>
            <Td className="font-mono text-xs">{x.key}</Td>
            <Td><p dir="auto">{x.title}</p>{subtasks.filter((s) => s.parent_task_id === x.id).map((s) => <p key={s.id} className="ms-3 text-xs text-muted-foreground">↳ {s.title}</p>)}</Td>
            <Td className="whitespace-nowrap">{x.assignee ?? <span className="text-muted-foreground">{x.recommended_assignee ? `${t("rec.")} ${x.recommended_assignee}` : "—"}</span>}</Td>
            <Td className="whitespace-nowrap">{fmtDate(x.due_date, locale)}{!x.dates_confirmed && <span className="text-[10px] text-muted-foreground"> ({t("est.")})</span>}</Td>
            <Td>{x.estimated_effort_hours ?? "—"}h</Td>
            <Td><StatusBadge status={x.approval_status} /></Td>
            <Td><StatusBadge status={x.execution_status} /></Td>
            <Td className="w-28"><Progress value={x.progress} /></Td>
            <Td className="text-xs">{x.external ? <span className="flex items-center gap-1">{x.external.external_id}<SimulatedBadge simulated={x.external.simulated} /></span> : "—"}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Gantt({ project, tasks, ext, deps }: { project: any; tasks: any[]; ext: any[]; deps: any[] }) {
  const { t, locale } = useI18n();
  const rows = [...tasks, ...ext.map((e) => ({ ...e, isExternal: true }))].filter((x) => x.due_date);
  const dates = rows.flatMap((x) => [x.start_date ?? x.due_date, x.due_date]).concat([project.start_date, project.end_date].filter(Boolean));
  if (!rows.length) return <p className="text-sm text-muted-foreground">{t("No dated tasks.")}</p>;
  const min = new Date(dates.reduce((a, b) => (a < b ? a : b)) + "T00:00:00").getTime();
  const max = new Date(dates.reduce((a, b) => (a > b ? a : b)) + "T00:00:00").getTime() + 86400000;
  const span = max - min;
  const pos = (d: string) => ((new Date(d + "T00:00:00").getTime() - min) / span) * 100;
  const today = Date.now();
  const months: { label: string; left: number }[] = [];
  const c = new Date(min);
  c.setDate(1);
  while (c.getTime() < max) {
    if (c.getTime() >= min) months.push({ label: c.toLocaleDateString(locale === "ar" ? "ar-EG" : "en-GB", { month: "short", year: "numeric" }), left: ((c.getTime() - min) / span) * 100 });
    c.setMonth(c.getMonth() + 1);
  }
  const keyOf = Object.fromEntries(rows.map((r) => [r.id, r.key]));
  const colors: Record<string, string> = { completed: "bg-emerald-500", in_progress: "bg-primary", blocked: "bg-danger", not_started: "bg-slate-400" };
  return (
    <Card>
      <CardContent className="overflow-x-auto pt-4">
        <div className="min-w-[720px]">
          <div className="relative mb-1 ms-56 h-5 border-b border-border text-[10px] text-muted-foreground">
            {months.map((mo) => <span key={mo.left} className="absolute" style={{ insetInlineStart: `${mo.left}%` }}>{mo.label}</span>)}
          </div>
          {rows.map((x) => {
            const s = pos(x.start_date ?? x.due_date);
            const e = pos(x.due_date) + 100 / (span / 86400000);
            const pre = deps.filter((d) => d.task_id === x.id).map((d) => keyOf[d.depends_on_task_id]).filter(Boolean);
            return (
              <div key={x.id} className="flex items-center gap-2 py-1">
                <div className="w-54 shrink-0 truncate text-xs" style={{ width: "13.5rem" }} title={x.title}>
                  <span className="font-mono text-muted-foreground">{x.key}</span> {x.title}
                  {pre.length > 0 && <span className="block text-[10px] text-muted-foreground">{t("after")} {pre.join(", ")}</span>}
                </div>
                <div className="relative h-5 flex-1 rounded bg-muted/50">
                  {today >= min && today <= max && <div className="absolute inset-y-0 w-px bg-danger/60" style={{ insetInlineStart: `${((today - min) / span) * 100}%` }} />}
                  <div className={cn("absolute inset-y-0.5 rounded", x.isExternal ? "border border-dashed border-slate-500 bg-slate-200" : colors[x.execution_status] ?? "bg-slate-400", x.approval_status !== "approved" && !x.isExternal && "opacity-60")} style={{ insetInlineStart: `${s}%`, width: `${Math.max(e - s, 0.8)}%` }} title={`${fmtDate(x.start_date, locale)} → ${fmtDate(x.due_date, locale)}`}>
                    {!x.isExternal && x.progress > 0 && <div className="h-full rounded bg-black/15" style={{ width: `${x.progress}%` }} />}
                  </div>
                </div>
              </div>
            );
          })}
          {(project.milestones ?? []).filter((ms: any) => ms.due_date).map((ms: any) => (
            <div key={ms.id ?? ms.title} className="flex items-center gap-2 py-1">
              <div className="shrink-0 truncate text-xs font-medium" style={{ width: "13.5rem" }}>◆ {ms.title}</div>
              <div className="relative h-5 flex-1"><div className="absolute top-0.5 size-4 rotate-45 bg-violet-500" style={{ insetInlineStart: `calc(${pos(ms.due_date)}% - 8px)` }} title={fmtDate(ms.due_date, locale)} /></div>
            </div>
          ))}
          <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-muted-foreground">
            {Object.entries(colors).map(([k, v]) => <span key={k} className="flex items-center gap-1"><span className={cn("size-2.5 rounded", v)} />{t(k.replaceAll("_", " "))}</span>)}
            <span className="flex items-center gap-1"><span className="size-2.5 rounded border border-dashed border-slate-500 bg-slate-200" />{t("external dependency")}</span>
            <span className="flex items-center gap-1"><span className="h-2.5 w-px bg-danger" />{t("today")}</span>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function Overview({ data }: { data: any }) {
  const { t, locale } = useI18n();
  const p = data.project;
  const block = (title: string, items?: string[]) => (items ?? []).filter(Boolean).length > 0 && (
    <div><p className="text-xs font-medium text-muted-foreground">{title}</p><ul className="mt-1 list-disc space-y-0.5 ps-4 text-sm" dir="auto">{items!.filter(Boolean).map((x, i) => <li key={i}>{x}</li>)}</ul></div>
  );
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader><CardTitle>{t("Project definition")}</CardTitle><CardDescription>{t("Generated by")}: {p.generated_by === "rule_based" ? t("deterministic planner (no LLM)") : p.generated_by} · {t("confidence")} {Math.round(p.confidence * 100)}%</CardDescription></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          {block(t("Background"), [p.background])}
          {block(t("Problem"), [p.problem_statement])}
          {block(t("Objectives"), p.objectives)}
          {block(t("Expected outcomes"), p.expected_outcomes)}
          {block(t("Scope"), [p.scope])}
          {block(t("Success criteria"), p.success_criteria)}
          {block(t("Risks"), p.risks)}
          {block(t("Dependencies"), p.dependencies)}
          {block(t("Resources"), p.resources)}
        </CardContent>
      </Card>
      <div className="space-y-4">
        <Card>
          <CardHeader><CardTitle>{t("Milestones")}</CardTitle></CardHeader>
          <CardContent className="space-y-1.5">
            {(p.milestones ?? []).map((ms: any, i: number) => <div key={i} className="flex justify-between gap-2 text-sm"><span>{ms.title}</span><span className="text-xs text-muted-foreground">{fmtDate(ms.due_date, locale)}</span></div>)}
          </CardContent>
        </Card>
        {(p.related_projects ?? []).length > 0 && (
          <Card>
            <CardHeader><CardTitle>{t("Related projects")}</CardTitle></CardHeader>
            <CardContent className="space-y-1.5">{p.related_projects.map((r: any) => <Link key={r.id} href={`/projects/${r.id}`} className="block text-sm text-primary hover:underline">{r.key} — {r.title} <span className="text-xs text-muted-foreground">({t(r.relation?.replaceAll("_", " ") ?? "related")})</span></Link>)}</CardContent>
          </Card>
        )}
        <Card>
          <CardHeader><CardTitle>{t("Approvals")}</CardTitle></CardHeader>
          <CardContent className="space-y-1.5">
            {data.approvals.length === 0 && <p className="text-xs text-muted-foreground">{t("None.")}</p>}
            {data.approvals.map((a: any) => <div key={a.id} className="flex items-center justify-between gap-2 text-xs"><span className="truncate">{a.title}</span><StatusBadge status={a.status} /></div>)}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Reports({ data }: { data: any }) {
  const { t, locale } = useI18n();
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-3 lg:col-span-2">
        {data.reports.length === 0 && <p className="text-sm text-muted-foreground">{t("No reports yet.")}</p>}
        {data.reports.map((r: any) => (
          <Card key={r.id}>
            <CardHeader><CardTitle>{r.title}</CardTitle><CardDescription>{t(r.kind)} · {fmtDateTime(r.created_at, locale)}</CardDescription></CardHeader>
            <CardContent><pre className="whitespace-pre-wrap font-sans text-sm" dir="auto">{r.body}</pre></CardContent>
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2"><CalendarClock className="size-4" />{t("Scheduled follow-ups")}</CardTitle><CardDescription>{t("Internal reminders run under the enabled automation policy; other actions need approval.")}</CardDescription></CardHeader>
        <CardContent className="space-y-1.5">
          {data.followups.length === 0 && <p className="text-xs text-muted-foreground">{t("Follow-ups are scheduled after tasks are approved.")}</p>}
          {data.followups.map((f: any) => <div key={f.id} className="flex justify-between gap-2 text-xs"><span>{t(f.kind.replaceAll("_", " "))}{f.task_id ? ` · #${f.task_id}` : ""}</span><span className="text-muted-foreground">{t("next")} {fmtDate(f.next_run_at, locale)}</span></div>)}
        </CardContent>
      </Card>
    </div>
  );
}

function TaskDialog({ task, all, deps, onClose, reload }: { task: any; all: any[]; deps: any[]; onClose: () => void; reload: () => void }) {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const [progress, setProgress] = useState<number>(task.progress);
  const [status, setStatus] = useState<string>(task.execution_status);
  const [blocker, setBlocker] = useState<string>(task.blocker_note ?? "");
  const [due, setDue] = useState<string>(task.due_date ?? "");
  const [reason, setReason] = useState("");
  const [title, setTitle] = useState<string>(task.title);
  const [priority, setPriority] = useState<string>(task.priority ?? "medium");
  const [assignee, setAssignee] = useState("");
  const [depOn, setDepOn] = useState("");
  const [msg, setMsg] = useState<{ tone: "green" | "red" | "blue"; text: string } | null>(null);
  const mine = task.assignee_id && task.assignee_id === me?.employee_id;
  const canProgress = task.approval_status === "approved" && (can("tasks.update") || (can("tasks.update_own") && mine));
  const isDraft = task.approval_status !== "approved";
  const team = useData<any>(!isDraft && can("tasks.update") && can("team.read") ? "/team" : null);
  const myDeps = deps.filter((d) => d.task_id === task.id);
  const byId = useMemo(() => Object.fromEntries(all.map((x) => [x.id, x])), [all]);
  const run = async (fn: () => Promise<string>) => {
    setMsg(null);
    try {
      const text = await fn();
      setMsg({ tone: "green", text });
      reload();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`${task.key} — ${task.title}`} className="max-w-2xl">
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap gap-2"><StatusBadge status={task.approval_status} /><StatusBadge status={task.execution_status} /><StatusBadge status={task.priority} />{task.external && <Badge tone="slate"><ExternalLink className="size-3" />Jira {task.external.external_id}{task.external.simulated && ` · ${t("simulated")}`}</Badge>}</div>
          <p className="whitespace-pre-line text-muted-foreground" dir="auto">{task.description}</p>
          <div className="grid gap-2 md:grid-cols-2">
            <p><span className="text-muted-foreground">{t("Assignee")}:</span> {task.assignee ?? "—"}</p>
            <p><span className="text-muted-foreground">{t("Recommended")}:</span> {task.recommended_assignee ?? "—"}</p>
            <p><span className="text-muted-foreground">{t("Due")}:</span> {fmtDate(task.due_date, locale)} {!task.dates_confirmed && `(${t("estimated")})`}</p>
            <p><span className="text-muted-foreground">{t("Effort")}:</span> {task.estimated_effort_hours ?? "—"}h {!task.effort_confirmed && `(${t("estimated")})`}</p>
          </div>
          {task.assignment_explanation && <Alert tone="neutral"><span className="font-medium">{t("Why this assignee")}:</span> {task.assignment_explanation}</Alert>}
          {task.assignment_candidates?.length > 1 && (
            <div className="text-xs"><p className="font-medium text-muted-foreground">{t("Other candidates")}</p>{task.assignment_candidates.slice(1, 4).map((c: any) => <p key={c.employee_id}>{c.name} ({c.job_title}) — {t("score")} {c.score}: {c.reasons?.join("; ")}</p>)}</div>
          )}
          {task.acceptance_criteria?.length > 0 && <div><p className="text-xs font-medium text-muted-foreground">{t("Acceptance criteria")}</p><ul className="list-disc ps-5">{task.acceptance_criteria.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul></div>}
          <div>
            <p className="flex items-center gap-1 text-xs font-medium text-muted-foreground"><Link2 className="size-3" />{t("Depends on")}</p>
            {myDeps.length === 0 && <p className="text-xs text-muted-foreground">{t("No dependencies.")}</p>}
            {myDeps.map((d) => (
              <div key={d.depends_on_task_id} className="flex items-center gap-2 text-xs">
                <span>{byId[d.depends_on_task_id]?.key} {byId[d.depends_on_task_id]?.title}</span><StatusBadge status={byId[d.depends_on_task_id]?.execution_status} />
                {can("projects.manage") && <button className="text-danger" aria-label={t("Remove")} onClick={() => run(async () => { await api.del(`/tasks/${task.id}/dependencies/${d.depends_on_task_id}`); return t("Dependency removed."); })}><Trash2 className="size-3" /></button>}
              </div>
            ))}
            {can("projects.manage") && (
              <div className="mt-1 flex gap-2">
                <Select value={depOn} onChange={(e) => setDepOn(e.target.value)} className="h-8 text-xs"><option value="">{t("Add dependency…")}</option>{all.filter((x) => x.id !== task.id && !x.parent_task_id).map((x) => <option key={x.id} value={x.id}>{x.key} {x.title}</option>)}</Select>
                <Button size="sm" variant="outline" disabled={!depOn} onClick={() => run(async () => { await api.post(`/tasks/${task.id}/dependencies`, { depends_on_task_id: Number(depOn) }); setDepOn(""); return t("Dependency added."); })}>{t("Add")}</Button>
              </div>
            )}
          </div>

          {canProgress && (
            <Card className="p-3">
              <p className="mb-2 text-xs font-medium">{t("Update progress")}</p>
              <div className="grid gap-2 md:grid-cols-2">
                <Field label={`${t("Progress")} ${progress}%`}><input type="range" min={0} max={100} step={5} value={progress} onChange={(e) => setProgress(Number(e.target.value))} data-testid="progress-slider" /></Field>
                <Field label={t("Status")}><Select value={status} onChange={(e) => setStatus(e.target.value)}>{COLUMNS.map((c) => <option key={c} value={c}>{t(c.replaceAll("_", " "))}</option>)}</Select></Field>
              </div>
              {status === "blocked" && <Field label={t("Blocker")}><Textarea rows={2} value={blocker} onChange={(e) => setBlocker(e.target.value)} /></Field>}
              <Button size="sm" className="mt-2" data-testid="save-progress" onClick={() => run(async () => { const r = await api.patch(`/tasks/${task.id}/progress`, { progress, execution_status: status, blocker_note: blocker }); if (!r.jira_sync) return t("Saved.");
                return r.jira_sync.synced ? t("Saved. Jira issue {key} status synchronized ({mode}).", { key: r.jira_sync.key, mode: r.jira_sync.simulated ? t("simulated") : t("live") }) : t("Saved. Jira sync not performed: {reason}", { reason: r.jira_sync.reason }); })}>{t("Save progress")}</Button>
            </Card>
          )}
          {isDraft && can("projects.propose") && (
            <Card className="p-3">
              <p className="mb-2 text-xs font-medium">{t("Edit draft (supersedes the pending publish approval)")}</p>
              <div className="grid gap-2 md:grid-cols-[2fr_1fr_1fr_auto]">
                <Input aria-label={t("Title")} data-testid="edit-title" value={title} onChange={(e) => setTitle(e.target.value)} />
                <Select aria-label={t("Priority")} data-testid="edit-priority" value={priority} onChange={(e) => setPriority(e.target.value)}>{["low", "medium", "high"].map((x) => <option key={x} value={x}>{t(x)}</option>)}</Select>
                <Input type="date" aria-label={t("Due date")} value={due} onChange={(e) => setDue(e.target.value)} />
                <Button size="sm" variant="outline" data-testid="save-draft" disabled={title.trim().length < 3} onClick={() => run(async () => {
                  const body: Record<string, string> = {};
                  if (title.trim() !== task.title) body.title = title.trim();
                  if (priority !== task.priority) body.priority = priority;
                  if (due && due !== task.due_date) body.due_date = due;
                  if (!Object.keys(body).length) return t("Nothing changed.");
                  await api.patch(`/tasks/${task.id}`, body);
                  return t("Draft updated; a new approval request was created.");
                })}>{t("Save")}</Button>
              </div>
              <p className="mt-1 text-[11px] text-muted-foreground">{t("To change who does a draft task, edit the assignee in its publish approval (Approvals page).")}</p>
            </Card>
          )}
          {!isDraft && (can("tasks.update") || mine) && (
            <Card className="p-3">
              <p className="mb-2 text-xs font-medium">{t("Request a deadline change (requires approval)")}</p>
              <div className="grid gap-2 md:grid-cols-[1fr_2fr_auto]">
                <Input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
                <Input placeholder={t("Reason")} value={reason} onChange={(e) => setReason(e.target.value)} />
                <Button size="sm" variant="outline" disabled={!due || due === task.due_date} onClick={() => run(async () => { await api.post(`/tasks/${task.id}/change-request`, { due_date: due, reason }); return t("Change request submitted for approval."); })}>{t("Request")}</Button>
              </div>
            </Card>
          )}
          {!isDraft && can("tasks.update") && team.data && (
            <Card className="p-3">
              <p className="mb-2 text-xs font-medium">{t("Request a reassignment (requires approval)")}</p>
              <div className="grid gap-2 md:grid-cols-[1fr_2fr_auto]">
                <Select aria-label={t("Assignee")} data-testid="reassign-select" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                  <option value="">{t("Choose a person…")}</option>
                  {(team.data.employees ?? []).filter((e: any) => e.id !== task.assignee_id).map((e: any) => <option key={e.id} value={e.id}>{e.full_name} — {e.job_title}</option>)}
                </Select>
                <Input placeholder={t("Reason")} value={reason} onChange={(e) => setReason(e.target.value)} />
                <Button size="sm" variant="outline" data-testid="reassign-request" disabled={!assignee} onClick={() => run(async () => { await api.post(`/tasks/${task.id}/change-request`, { assignee_employee_id: Number(assignee), reason }); setAssignee(""); return t("Change request submitted for approval."); })}>{t("Request")}</Button>
              </div>
            </Card>
          )}
          {task.blocker_note && <Alert tone="red"><AlertTriangle className="me-1 inline size-3.5" />{task.blocker_note}</Alert>}
          {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
        </div>
      </DialogContent>
    </Dialog>
  );
}
