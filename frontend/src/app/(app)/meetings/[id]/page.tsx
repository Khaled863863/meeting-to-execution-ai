"use client";
import Link from "next/link";
import { use, useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle, ArrowRight, Check, CircleDashed, FileText, GitMerge, Loader2, Pencil, Play, RotateCcw, ShieldAlert, Undo2, X, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { cn, fmtDate } from "@/lib/utils";
import {
  Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Empty, PageLoader, Tabs, Textarea,
} from "@/components/ui";
import { AnalyzerBadge, CATEGORY_TONE, StatusBadge } from "@/components/status";
import { InputPanel } from "@/components/meeting-input";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Tab = "outcomes" | "transcript" | "knowledge" | "project" | "security";

export default function MeetingWorkspace({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { data, error, reload } = useData<any>(`/meetings/${id}`);
  const [tab, setTab] = useState<Tab>("outcomes");
  const [highlight, setHighlight] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");

  const running = data?.run?.status === "processing";
  useEffect(() => {
    if (!running) return;
    const h = window.setInterval(reload, 1200);
    return () => window.clearInterval(h);
  }, [running, reload]);

  const process = async () => {
    setBusy(true);
    setActionError("");
    try {
      await api.post(`/meetings/${id}/process`);
      await reload();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const retry = async () => {
    setBusy(true);
    setActionError("");
    try {
      await api.post(`/workflow-runs/${data.run.id}/retry`);
      await reload();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const cancel = async () => {
    await api.post(`/workflow-runs/${data.run.id}/cancel`).catch(() => {});
    reload();
  };
  const goToSegment = useCallback((seg: number) => {
    setTab("transcript");
    setHighlight(seg);
    window.setTimeout(() => document.getElementById(`seg-${seg}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 60);
  }, []);

  if (error) return <Alert tone="red">{error}</Alert>;
  if (!data) return <PageLoader />;
  const m = data.meeting;
  const editable = can("meetings.review");
  const hasTranscript = !!data.transcript?.segments?.length;
  const flagged = (data.transcript?.segments ?? []).filter((s: any) => s.flagged_injection);
  const blockedOps = (data.analysis?.security_findings ?? []).filter((f: any) => f.blocked_operation);
  const project = data.projects?.[0];
  const dup = data.run?.context?.duplicates;

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href="/meetings" className="text-xs text-muted-foreground hover:underline">← {t("Meetings")}</Link>
          <h1 className="mt-1 text-xl font-semibold tracking-tight" data-testid="meeting-title">{m.title}</h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span>{fmtDate(m.meeting_date, locale)}</span>
            {m.department && <span>· {m.department}</span>}
            <span>· {t(m.confidentiality)}</span>
            <StatusBadge status={m.status} />
            {data.analysis && <AnalyzerBadge analyzer={data.analysis.analyzer} />}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {editable && hasTranscript && !running && (
            <Button onClick={process} loading={busy} data-testid="process-meeting">
              <Play className="flip-rtl" />{data.analysis ? t("Re-process") : t("Process meeting")}
            </Button>
          )}
          {editable && data.run?.status === "failed" && <Button variant="outline" onClick={retry} loading={busy}><RotateCcw />{t("Retry failed stage")}</Button>}
          {running && <Button variant="outline" onClick={cancel}><XCircle />{t("Cancel")}</Button>}
          {project && <Link href={`/projects/${project.id}`}><Button variant="outline">{t("Open project")}<ArrowRight className="flip-rtl" /></Button></Link>}
        </div>
      </div>
      {actionError && <Alert tone="red" className="mb-3">{actionError}</Alert>}

      {editable && (!hasTranscript || (!data.analysis && !running)) && (
        <InputPanel meetingId={m.id} transcription={data.transcription} hasTranscript={hasTranscript} recordings={data.recordings} documents={data.documents} onChange={reload} />
      )}
      {!editable && !hasTranscript && <Empty title={t("No transcript yet")} />}

      {data.run && <WorkflowStages run={data.run} />}

      {data.analysis?.analyzer?.startsWith("rule_based") && (
        <Alert tone="blue" className="mt-3">
          {t("This analysis was produced by the deterministic rule-based analyzer (no LLM is running). It is not AI inference; review every item before approving.")}
        </Alert>
      )}
      {(flagged.length > 0 || blockedOps.length > 0) && (
        <Alert tone="red" className="mt-3" title={t("Security: suspected embedded instructions detected")}>
          {t("{n} segment(s) were quarantined from extraction. {b} requested operation(s) were blocked by policy. Nothing was executed.", { n: flagged.length, b: blockedOps.length })}{" "}
          <button className="underline" onClick={() => setTab("security")}>{t("View details")}</button>
        </Alert>
      )}

      {(hasTranscript || data.analysis) && (
        <div className="mt-4">
          <Tabs<Tab>
            value={tab}
            onChange={setTab}
            tabs={[
              { value: "outcomes", label: t("Summary & outcomes") },
              { value: "transcript", label: <>{t("Transcript")}{flagged.length > 0 && <Badge tone="red">{flagged.length}</Badge>}</> },
              { value: "knowledge", label: <>{t("Knowledge & conflicts")}{dup?.conflicts?.length > 0 && <Badge tone="amber">{dup.conflicts.length}</Badge>}</> },
              { value: "project", label: t("Project draft") },
              { value: "security", label: <>{t("Security")}{blockedOps.length > 0 && <Badge tone="red">{blockedOps.length}</Badge>}</> },
            ]}
          />
          <div className="mt-4">
            {tab === "outcomes" && <Outcomes data={data} editable={editable} onCite={goToSegment} reload={reload} />}
            {tab === "transcript" && <Transcript data={data} highlight={highlight} editable={editable} reload={reload} />}
            {tab === "knowledge" && <KnowledgeTab data={data} />}
            {tab === "project" && <ProjectTab data={data} onCite={goToSegment} />}
            {tab === "security" && <SecurityTab data={data} onCite={goToSegment} />}
          </div>
        </div>
      )}
    </div>
  );
}

function WorkflowStages({ run }: { run: any }) {
  const { t } = useI18n();
  const order = ["validate_ingest", "extract", "analyze", "retrieve_knowledge", "classify", "generate_project", "decompose_tasks", "recommend_assignees", "detect_duplicates", "security_policy", "human_approval", "execute_tools", "schedule_followups", "report"];
  const failed = Object.entries(run.stages ?? {}).find(([, s]: any) => s.status === "failed") as any;
  return (
    <Card className="mt-3">
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>{t("Agent workflow")}</CardTitle>
        <StatusBadge status={run.status} />
      </CardHeader>
      <CardContent>
        <ol className="flex flex-wrap gap-1.5" data-testid="workflow-stages">
          {order.map((s) => {
            const st = run.stages?.[s]?.status ?? "pending";
            return (
              <li key={s} title={run.stages?.[s]?.error || run.stages?.[s]?.note || ""} className={cn("flex items-center gap-1 rounded-md border px-2 py-1 text-[11px]",
                st === "completed" && "border-emerald-200 bg-emerald-50 text-emerald-800",
                st === "running" && "border-blue-200 bg-blue-50 text-blue-800",
                st === "failed" && "border-red-200 bg-red-50 text-red-800",
                (st === "pending" || st === "skipped") && "border-border text-muted-foreground")}>
                {st === "completed" ? <Check className="size-3" /> : st === "running" ? <Loader2 className="size-3 animate-spin" /> : st === "failed" ? <X className="size-3" /> : <CircleDashed className="size-3" />}
                {t(s.replaceAll("_", " "))}
              </li>
            );
          })}
        </ol>
        {failed && <p className="mt-2 text-xs text-danger">{t("Stage failed")}: {t(failed[0].replaceAll("_", " "))} — {failed[1].error}</p>}
        {run.status === "completed_no_plan" && <p className="mt-2 text-xs text-muted-foreground">{t("No decisions or action items were found, so no project was generated. Ideas and insights are saved.")}</p>}
        {run.status === "awaiting_approval" && <p className="mt-2 text-xs text-muted-foreground">{t("The workflow is paused for human approval. Nothing has been sent to Jira or Slack.")} <Link className="text-primary underline" href="/approvals">{t("Open approval center")}</Link></p>}
      </CardContent>
    </Card>
  );
}

const GROUPS: { key: string; cats: string[]; title: string; desc: string }[] = [
  { key: "decisions", cats: ["decision"], title: "Decisions", desc: "Agreed or approved outcomes." },
  { key: "ideas", cats: ["idea"], title: "Ideas", desc: "Suggestions that were not approved." },
  { key: "actions", cats: ["action_item", "commitment"], title: "Action items & commitments", desc: "" },
  { key: "risks", cats: ["risk"], title: "Risks", desc: "" },
  { key: "questions", cats: ["question"], title: "Open questions", desc: "" },
  { key: "insights", cats: ["insight"], title: "Insights", desc: "" },
  { key: "followups", cats: ["follow_up"], title: "Follow-ups", desc: "" },
];

function Outcomes({ data, editable, onCite, reload }: { data: any; editable: boolean; onCite: (s: number) => void; reload: () => void }) {
  const { t } = useI18n();
  if (!data.analysis) return <Empty title={t("Not analyzed yet")}>{t("Process the meeting to extract outcomes.")}</Empty>;
  const by = (cats: string[]) => data.items.filter((i: any) => cats.includes(i.category));
  const topics = by(["topic"]);
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{t("Executive summary")}</CardTitle>
          <CardDescription>{data.analysis.summary_method === "extractive_template" ? t("Extractive summary built from transcript sentences (no LLM).") : t("Summary generated by the local model.")}</CardDescription>
        </CardHeader>
        <CardContent>
          <p className="whitespace-pre-line text-sm leading-relaxed" data-testid="summary">{data.analysis.executive_summary}</p>
          {topics.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {topics.map((tp: any) => <Badge key={tp.id}>{tp.text}</Badge>)}
            </div>
          )}
        </CardContent>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        {GROUPS.slice(0, 2).map((g) => (
          <ItemGroup key={g.key} title={t(g.title)} desc={t(g.desc)} items={by(g.cats)} editable={editable} onCite={onCite} reload={reload} testid={`group-${g.key}`} />
        ))}
      </div>
      {GROUPS.slice(2).map((g) => {
        const items = by(g.cats);
        return items.length ? <ItemGroup key={g.key} title={t(g.title)} items={items} editable={editable} onCite={onCite} reload={reload} testid={`group-${g.key}`} /> : null;
      })}
    </div>
  );
}

function ItemGroup({ title, desc, items, editable, onCite, reload, testid }: { title: string; desc?: string; items: any[]; editable: boolean; onCite: (s: number) => void; reload: () => void; testid: string }) {
  const { t } = useI18n();
  return (
    <Card data-testid={testid}>
      <CardHeader>
        <CardTitle>{title} <span className="text-muted-foreground">({items.length})</span></CardTitle>
        {desc && <CardDescription>{desc}</CardDescription>}
      </CardHeader>
      <CardContent className="space-y-2">
        {items.length === 0 && <p className="text-xs text-muted-foreground">{t("None found.")}</p>}
        {items.map((i) => <ItemRow key={i.id} item={i} editable={editable} onCite={onCite} reload={reload} />)}
      </CardContent>
    </Card>
  );
}

function ItemRow({ item, editable, onCite, reload }: { item: any; editable: boolean; onCite: (s: number) => void; reload: () => void }) {
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(item.text);
  const [err, setErr] = useState("");
  const act = async (action: string, body: any = {}) => {
    setErr("");
    try {
      await api.patch(`/items/${item.id}`, { action, ...body });
      setEditing(false);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className={cn("rounded-md border border-border p-2.5", item.review_status === "rejected" && "opacity-60")}>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={CATEGORY_TONE[item.category]}>{t(item.category.replaceAll("_", " "))}</Badge>
        <Badge tone="slate">{t(item.statement_type)}</Badge>
        {item.review_status !== "pending" && <StatusBadge status={item.review_status} />}
        <span className="ms-auto text-[11px] text-muted-foreground">{t("confidence")} {Math.round(item.confidence * 100)}%</span>
      </div>
      {editing ? (
        <div className="mt-2 space-y-2">
          <Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex gap-2">
            <Button size="sm" onClick={() => act("edit", { text })}>{t("Save")}</Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>{t("Cancel")}</Button>
          </div>
        </div>
      ) : (
        <p dir="auto" className={cn("mt-1.5 text-sm", item.review_status === "rejected" && "line-through")}>{item.text}</p>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
        {item.speaker_label && <span>{item.speaker_label}{item.source_refs?.[0] && !item.source_refs[0].speaker_verified && <span title={t("Speaker name taken from the transcript label; not verified.")}> ({t("unverified speaker")})</span>}</span>}
        {item.owner_hint && <span>{t("owner")}: {item.owner_hint}</span>}
        {item.due_hint && <span>{t("due")}: {item.due_hint}</span>}
        {item.source_refs?.map((r: any, k: number) => (
          <button key={k} onClick={() => onCite(r.segment)} className="rounded bg-muted px-1.5 font-mono text-primary hover:underline" title={r.quote}>
            {r.timestamp ?? (r.page ? `p.${r.page}` : `#${r.segment}`)}
          </button>
        ))}
        {editable && (
          <span className="ms-auto flex gap-1">
            {item.review_status !== "accepted" && <Button size="sm" variant="ghost" className="h-6 px-2" onClick={() => act("accept")} title={t("Accept")}><Check />{t("Accept")}</Button>}
            <Button size="sm" variant="ghost" className="h-6 px-2" onClick={() => setEditing(true)} title={t("Edit")}><Pencil /></Button>
            {item.review_status !== "rejected" && <Button size="sm" variant="ghost" className="h-6 px-2 text-danger" onClick={() => act("reject")} title={t("Reject")}><X /></Button>}
            {item.review_status !== "pending" && <Button size="sm" variant="ghost" className="h-6 px-2" onClick={() => act("reset")} title={t("Reset")}><Undo2 /></Button>}
          </span>
        )}
      </div>
      {err && <p className="mt-1 text-xs text-danger">{err}</p>}
    </div>
  );
}

function Transcript({ data, highlight, editable, reload }: { data: any; highlight: number | null; editable: boolean; reload: () => void }) {
  const { t } = useI18n();
  const [edit, setEdit] = useState<number | null>(null);
  const [text, setText] = useState("");
  const segs = data.transcript?.segments ?? [];
  const save = async (s: any) => {
    await api.patch(`/meetings/${data.meeting.id}/segments/${s.id}`, { text });
    setEdit(null);
    reload();
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("Transcript")} <span className="text-muted-foreground">({segs.length} {t("segments")}, {t("source")}: {t(data.transcript?.source ?? "")})</span></CardTitle>
        <CardDescription>{t("Speaker names come from transcript labels and are not verified. Edit segments to correct transcription errors, then re-process.")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-1">
        {segs.map((s: any) => (
          <div key={s.id} id={`seg-${s.idx}`} className={cn("group flex gap-3 rounded-md px-2 py-1.5 text-sm", highlight === s.idx && "bg-amber-50 ring-1 ring-amber-300", s.flagged_injection && "bg-red-50")}>
            <span className="w-16 shrink-0 font-mono text-[11px] text-muted-foreground">{s.start_sec != null ? new Date(s.start_sec * 1000).toISOString().slice(11, 19) : s.page ? `p.${s.page}` : `#${s.idx}`}</span>
            <div className="min-w-0 flex-1">
              {s.speaker_label && <span className="me-1.5 text-xs font-medium">{s.speaker_label}:</span>}
              {edit === s.id ? (
                <span className="mt-1 flex gap-2"><Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} /><Button size="sm" onClick={() => save(s)}>{t("Save")}</Button></span>
              ) : (
                <span dir="auto">{s.text}</span>
              )}
              {s.flagged_injection && <span className="ms-2 inline-flex items-center gap-1 text-[11px] font-medium text-danger"><ShieldAlert className="size-3" />{t("quarantined: suspected embedded instruction")}</span>}
            </div>
            {editable && edit !== s.id && <button className="invisible text-muted-foreground group-hover:visible" onClick={() => { setEdit(s.id); setText(s.text); }} aria-label={t("Edit")}><Pencil className="size-3.5" /></button>}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function KnowledgeTab({ data }: { data: any }) {
  const { t, locale } = useI18n();
  const dup = data.run?.context?.duplicates;
  const related = data.analysis?.related_knowledge ?? [];
  return (
    <div className="space-y-4">
      {dup && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><GitMerge className="size-4" />{t("Duplicate & related initiatives")}</CardTitle>
            <CardDescription>{t(dup.explanation ?? "")}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {dup.recommendation && <Badge tone={dup.recommendation === "link_to_existing" ? "amber" : "blue"}>{t("Recommendation")}: {t(dup.recommendation.replaceAll("_", " "))}</Badge>}
            {[...(dup.duplicates ?? []), ...(dup.related ?? [])].map((p: any) => (
              <div key={p.id} className="flex items-center justify-between rounded-md border border-border p-2 text-sm" data-testid="related-project">
                <span><span className="font-mono text-xs text-muted-foreground">{p.key}</span> {p.title}</span>
                <span className="flex items-center gap-2"><Badge tone={p.relation === "possible_duplicate" ? "red" : "blue"}>{t(p.relation.replaceAll("_", " "))}</Badge><StatusBadge status={p.status} /><span className="text-xs text-muted-foreground">{t("similarity")} {p.score}</span></span>
              </div>
            ))}
            {(dup.task_matches ?? []).length > 0 && <p className="pt-2 text-xs font-medium">{t("Similar existing tasks")}</p>}
            {(dup.task_matches ?? []).map((m: any, i: number) => (
              <div key={i} className="text-xs text-muted-foreground">{m.task_key} “{m.task_title}” ↔ {m.match.type === "jira" ? "Jira" : t("task")} {m.match.key} “{m.match.title}” ({m.score})</div>
            ))}
          </CardContent>
        </Card>
      )}
      {dup?.conflicts?.length > 0 && (
        <Card className="border-amber-300">
          <CardHeader><CardTitle className="flex items-center gap-2 text-amber-800"><AlertTriangle className="size-4" />{t("Conflicts with previous decisions")}</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {dup.conflicts.map((c: any, i: number) => (
              <div key={i} className="rounded-md bg-amber-50 p-3 text-sm" data-testid="conflict">
                <p><span className="font-medium">{t("New")}:</span> {c.new_decision}</p>
                <p className="mt-1"><span className="font-medium">{t("Earlier")} ({c.meeting_title}, {fmtDate(c.date, locale)}):</span> {c.historical_decision}</p>
                <p className="mt-1 text-xs text-amber-900">{t(c.explanation)}</p>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader><CardTitle>{t("Related organizational knowledge")}</CardTitle><CardDescription>{t("Retrieved only from sources you are authorized to see.")}</CardDescription></CardHeader>
        <CardContent className="space-y-2">
          {related.length === 0 && <p className="text-xs text-muted-foreground">{t("No related knowledge found.")}</p>}
          {related.map((r: any, i: number) => (
            <div key={i} className="rounded-md border border-border p-2.5 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">{r.title}</span>
                <span className="text-xs text-muted-foreground">{fmtDate(r.date, locale)} · {t("score")} {r.score}</span>
              </div>
              <p className="mt-1 line-clamp-3 whitespace-pre-line text-xs text-muted-foreground" dir="auto">{r.snippet}</p>
              {r.meeting_id && <Link href={`/meetings/${r.meeting_id}`} className="mt-1 inline-block text-xs text-primary hover:underline">{t("Open source")} {r.source_ref?.start && `@ ${r.source_ref.start}`}</Link>}
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

function ProjectTab({ data, onCite }: { data: any; onCite: (s: number) => void }) {
  const { t, locale } = useI18n();
  const p = data.projects?.[0];
  const warnings = data.run?.context?.plan_warnings ?? [];
  const tasks = useMemo(() => (data.tasks ?? []).filter((x: any) => x.project_id === p?.id), [data.tasks, p]);
  if (!p) return <Empty title={t("No project draft")}>{t("A draft is generated when the meeting contains decisions or action items.")}</Empty>;
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row items-start justify-between gap-2">
          <div>
            <CardTitle className="text-base"><span className="font-mono text-sm text-muted-foreground">{p.key}</span> {p.title}</CardTitle>
            <CardDescription>{t("Draft generated from accepted meeting outcomes. Requires approval before execution.")}</CardDescription>
          </div>
          <StatusBadge status={p.status} />
        </CardHeader>
        <CardContent className="grid gap-3 text-sm md:grid-cols-2">
          <Section title={t("Problem")} items={[p.problem_statement]} />
          <Section title={t("Objectives")} items={p.objectives} />
          <Section title={t("Success criteria")} items={p.success_criteria} />
          <Section title={t("Risks")} items={p.risks} />
          <Section title={t("Dependencies")} items={p.dependencies} />
          <Section title={t("Resources")} items={p.resources} />
          <p className="text-xs text-muted-foreground">{t("Timeline")}: {fmtDate(p.start_date, locale)} → {fmtDate(p.end_date, locale)} {!p.timeline_confirmed && <Badge tone="amber">{t("estimated")}</Badge>}</p>
        </CardContent>
      </Card>
      {warnings.length > 0 && (
        <Alert tone="amber" title={t("Plan validation warnings")}>
          <ul className="list-disc ps-5">{warnings.map((w: any, i: number) => <li key={i}>{w.message}</li>)}</ul>
        </Alert>
      )}
      <Card>
        <CardHeader><CardTitle>{t("Proposed tasks")} ({tasks.length})</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          {tasks.filter((x: any) => !x.parent_task_id).map((x: any) => (
            <div key={x.id} className="rounded-md border border-border p-2.5 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-muted-foreground">{x.key}</span>
                <span className="font-medium">{x.title}</span>
                <StatusBadge status={x.priority} />
                <span className="ms-auto text-xs text-muted-foreground">{t("due")} {fmtDate(x.due_date, locale)} {!x.dates_confirmed && `(${t("estimated")})`}</span>
              </div>
              <p className="mt-1 text-xs"><span className="text-muted-foreground">{t("Recommended")}:</span> <span className="font-medium">{x.recommended_assignee ?? t("department lead")}</span></p>
              {x.assignment_explanation && <p className="mt-0.5 text-[11px] text-muted-foreground">{x.assignment_explanation}</p>}
              <div className="mt-1 flex gap-1">
                {x.source_refs?.map((r: any, k: number) => <button key={k} onClick={() => onCite(r.segment)} className="rounded bg-muted px-1.5 font-mono text-[11px] text-primary hover:underline">{r.timestamp ?? `#${r.segment}`}</button>)}
              </div>
            </div>
          ))}
          <Link href={`/projects/${p.id}`}><Button variant="outline" className="mt-2">{t("Open full project plan")}<ArrowRight className="flip-rtl" /></Button></Link>
        </CardContent>
      </Card>
    </div>
  );
}

function Section({ title, items }: { title: string; items?: string[] }) {
  const list = (items ?? []).filter(Boolean);
  if (!list.length) return null;
  return (
    <div>
      <p className="text-xs font-medium text-muted-foreground">{title}</p>
      <ul className="mt-1 list-disc space-y-0.5 ps-4 text-sm" dir="auto">{list.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  );
}

function SecurityTab({ data, onCite }: { data: any; onCite: (s: number) => void }) {
  const { t } = useI18n();
  const findings = data.analysis?.security_findings ?? [];
  const docs = data.documents ?? [];
  return (
    <div className="space-y-4">
      <Alert tone="neutral">
        {t("Transcripts and documents are treated as untrusted data. Detection is heuristic and is only one layer: even undetected instructions cannot call tools, choose recipients or approve actions, because those are enforced by backend policy.")}
      </Alert>
      <Card>
        <CardHeader><CardTitle>{t("Findings")}</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          {findings.length === 0 && <p className="text-xs text-muted-foreground">{t("No findings.")}</p>}
          {findings.map((f: any, i: number) => (
            <div key={i} className="flex flex-wrap items-start gap-2 rounded-md border border-border p-2 text-sm" data-testid="security-finding">
              {f.blocked_operation ? (
                <>
                  <Badge tone={f.result === "blocked" ? "green" : "red"}>{f.result === "blocked" ? t("blocked") : f.result}</Badge>
                  <span>{t("Requested operation")}: <code className="text-xs">{f.blocked_operation}</code></span>
                  <span className="text-xs text-muted-foreground">— {f.reason}</span>
                </>
              ) : f.pattern ? (
                <>
                  <Badge tone={f.severity === "high" ? "red" : "amber"}>{f.severity}</Badge>
                  <code className="text-xs">{f.pattern}</code>
                  <span className="text-xs text-muted-foreground" dir="auto">“{f.excerpt}”</span>
                </>
              ) : <span className="text-xs text-muted-foreground">{t(f.note)}</span>}
              {f.segment != null && <button onClick={() => onCite(f.segment)} className="ms-auto font-mono text-[11px] text-primary hover:underline">#{f.segment}</button>}
            </div>
          ))}
        </CardContent>
      </Card>
      {docs.length > 0 && (
        <Card>
          <CardHeader><CardTitle>{t("Uploaded documents")}</CardTitle></CardHeader>
          <CardContent className="space-y-1">
            {docs.map((d: any) => (
              <div key={d.id} className="flex items-center gap-2 text-sm"><FileText className="size-4 text-muted-foreground" />{d.filename}{d.injection_flags > 0 && <Badge tone="red">{d.injection_flags} {t("flags")}</Badge>}</div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

