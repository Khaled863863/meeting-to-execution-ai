"use client";
import { useEffect, useMemo, useState } from "react";
import { Check, Clock, Hash, MessageSquare, RotateCcw, ShieldCheck, Ticket, X } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useData } from "@/lib/use-data";
import { cn, fmtDate, fmtDateTime } from "@/lib/utils";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Empty, PageHeader, PageLoader, Select, Table, Tabs, Td, Textarea, Th } from "@/components/ui";
import { StatusBadge } from "@/components/status";

/* eslint-disable @typescript-eslint/no-explicit-any */
type F = "mine" | "pending" | "all";

export default function ApprovalsPage() {
  const { t, locale } = useI18n();
  const [filter, setFilter] = useState<F>("mine");
  const { data, error, reload } = useData<any[]>("/approvals");
  const [sel, setSel] = useState<number | null>(null);
  const [notice, setNotice] = useState<{ tone: "green" | "amber"; text: string } | null>(null);
  const list = useMemo(() => (data ?? []).filter((a) => filter === "all" || (a.status === "pending" && (filter === "pending" || a.can_decide))), [data, filter]);
  useEffect(() => {
    if (list.length && !list.some((a) => a.id === sel)) setSel(list[0].id);
  }, [list, sel]);
  const current = data?.find((a) => a.id === sel);
  return (
    <div>
      <PageHeader title={t("Approval center")} description={t("Every consequential action waits here. Approval is bound to the exact payload shown; any edit creates a new request.")} />
      <Tabs<F> value={filter} onChange={setFilter} tabs={[{ value: "mine", label: t("Awaiting my decision") }, { value: "pending", label: t("All pending") }, { value: "all", label: t("History") }]} />
      {error && <Alert tone="red" className="mt-3">{error}</Alert>}
      {notice && <Alert tone={notice.tone} className="mt-3">{notice.text}</Alert>}
      {!data ? <PageLoader /> : (
        <div className="mt-4 grid gap-4 lg:grid-cols-[340px_1fr]">
          <div className="space-y-2">
            {list.length === 0 && <Empty title={t("Nothing to review")} />}
            {list.map((a) => (
              <button key={a.id} onClick={() => setSel(a.id)} className={cn("w-full rounded-lg border bg-surface p-3 text-start transition-colors", sel === a.id ? "border-primary ring-1 ring-primary" : "border-border hover:border-primary/40")} data-testid="approval-item">
                <div className="flex items-center justify-between gap-2"><Badge tone="blue">{t(a.action_type.replaceAll("_", " "))}</Badge><StatusBadge status={a.status} /></div>
                <p className="mt-1.5 text-sm font-medium leading-snug">{a.title}</p>
                <p className="mt-1 text-[11px] text-muted-foreground">{t("by")} {a.requested_by} · {fmtDate(a.created_at, locale)} · <StatusBadge status={a.risk_level} /></p>
              </button>
            ))}
          </div>
          {current ? <ApprovalDetail key={current.id + current.status + current.payload_hash} a={current} onNotice={setNotice} onChanged={(id?: number) => { if (id) setSel(id); reload(); }} /> : <div />}
        </div>
      )}
    </div>
  );
}

function ApprovalDetail({ a, onChanged, onNotice }: { a: any; onChanged: (id?: number) => void; onNotice: (n: { tone: "green" | "amber"; text: string } | null) => void }) {
  const { t, locale } = useI18n();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ tone: "green" | "red" | "amber"; text: string } | null>(null);
  const { data: team } = useData<any>(a.action_type === "publish_tasks" && a.status === "pending" && a.can_decide ? "/team" : null);
  const p = a.payload ?? {};
  const decide = async (decision: "approve" | "reject") => {
    setBusy(decision);
    setMsg(null);
    onNotice(null);
    try {
      const r = await api.post(`/approvals/${a.id}/decide`, { decision, note, payload_hash: a.payload_hash });
      onNotice(r.warning ? { tone: "amber", text: `${a.title}: ${r.warning}` } : { tone: "green", text: `${decision === "approve" ? t("Approved and executed.") : t("Rejected.")} — ${a.title}` });
      onChanged();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const retry = async () => {
    setBusy("retry");
    try {
      await api.post(`/approvals/${a.id}/execute`);
      setMsg({ tone: "green", text: t("Execution retried. Already-created records were not duplicated.") });
      onChanged();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const editAssignee = async (taskId: number, emp: string) => {
    setMsg(null);
    try {
      const n = await api.post(`/approvals/${a.id}/edit-assignment`, { task_id: taskId, assignee_employee_id: emp ? Number(emp) : null });
      setMsg({ tone: "amber", text: t("Assignment changed. The previous request was superseded and a new one created for review.") });
      onChanged(n.id);
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };
  const jira = (p.tool_calls ?? []).filter((c: any) => c.tool.startsWith("jira."));
  const slack = (p.tool_calls ?? []).filter((c: any) => c.tool.startsWith("slack."));
  const pending = a.status === "pending";
  const names: Record<number, string> = Object.fromEntries((p.tasks ?? []).filter((x: any) => x.assignee_employee_id).map((x: any) => [x.assignee_employee_id, x.assignee_name]));
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2"><Badge tone="blue">{t(a.action_type.replaceAll("_", " "))}</Badge><StatusBadge status={a.status} /><StatusBadge status={a.risk_level} /></div>
        <CardTitle className="mt-1 text-base" data-testid="approval-title">{a.title}</CardTitle>
        <CardDescription>{a.summary}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="grid gap-2 text-xs text-muted-foreground md:grid-cols-2">
          <span>{t("Requested by")}: <span className="text-foreground">{a.requested_by}</span> · {fmtDateTime(a.created_at, locale)}</span>
          <span className="flex items-center gap-1"><ShieldCheck className="size-3.5" />{t("Required permission")}: <code>{a.required_permission}</code></span>
          <span className="flex items-center gap-1"><Clock className="size-3.5" />{t("Expires")}: {fmtDateTime(a.expires_at, locale)}</span>
          <span className="flex items-center gap-1" title={a.payload_hash}><Hash className="size-3.5" />{t("Payload hash")}: <code>{a.payload_hash.slice(0, 16)}…</code></span>
          {a.decided_by && <span>{t("Decided by")}: <span className="text-foreground">{a.decided_by}</span> · {fmtDateTime(a.decided_at, locale)}</span>}
        </div>
        {!a.can_decide && pending && <Alert tone="neutral">{t("You can view this request but you are not authorized to decide it (department scope or permission).")}</Alert>}

        {p.tasks?.length > 0 && (
          <div>
            <p className="mb-1.5 text-xs font-medium text-muted-foreground">{t("Tasks and assignments")}</p>
            <Table>
              <thead><tr><Th>{t("Task")}</Th><Th>{t("Assignee")}</Th><Th>{t("Due")}</Th><Th>{t("Priority")}</Th></tr></thead>
              <tbody>
                {p.tasks.map((x: any) => (
                  <tr key={x.task_id}>
                    <Td><span className="font-mono text-xs text-muted-foreground">{x.key}</span> <span dir="auto">{x.title}</span>{x.explanation && <p className="mt-0.5 text-[11px] text-muted-foreground">{x.explanation}</p>}</Td>
                    <Td className="min-w-44">
                      {pending && a.can_decide && team ? (
                        <Select value={x.assignee_employee_id ?? ""} onChange={(e) => editAssignee(x.task_id, e.target.value)} className="h-8 text-xs" aria-label={t("Assignee")}>
                          <option value="">{t("unassigned")}</option>
                          {team.employees.map((e: any) => <option key={e.id} value={e.id}>{e.full_name}</option>)}
                        </Select>
                      ) : (x.assignee_name ?? "—")}
                    </Td>
                    <Td className="whitespace-nowrap">{fmtDate(x.due_date, locale)}{!x.dates_confirmed && <span className="text-[10px] text-muted-foreground"> ({t("est.")})</span>}</Td>
                    <Td><StatusBadge status={x.priority} /></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        )}
        {a.action_type !== "publish_tasks" && (
          <dl className="grid gap-x-4 gap-y-1 rounded-md border border-border p-3 text-xs md:grid-cols-[auto_1fr]">
            {Object.entries(p).filter(([k]) => !["tool_calls", "tasks"].includes(k)).map(([k, v]) => (
              <div key={k} className="contents"><dt className="text-muted-foreground">{t(k.replaceAll("_", " "))}</dt><dd dir="auto">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></div>
            ))}
          </dl>
        )}
        {(jira.length > 0 || slack.length > 0) && (
          <div>
            <p className="mb-1.5 text-xs font-medium text-muted-foreground">{t("Exact external actions that will run on approval")}</p>
            <div className="space-y-1.5">
              {jira.map((c: any, i: number) => <div key={i} className="flex items-start gap-2 rounded-md bg-muted/60 p-2 text-xs"><Ticket className="mt-0.5 size-3.5 shrink-0" /><span><code>{c.tool}</code> — {c.args.summary ?? c.args.key}{c.args.due_date && ` · ${t("due")} ${c.args.due_date}`}</span></div>)}
              {slack.map((c: any, i: number) => <div key={i} className="flex items-start gap-2 rounded-md bg-muted/60 p-2 text-xs"><MessageSquare className="mt-0.5 size-3.5 shrink-0" /><span><code>{c.tool}</code> → {c.args.channel ?? `${t("DM to")} ${names[c.args.recipient_employee_id] ?? "#" + c.args.recipient_employee_id}`}: “{c.args.text?.slice(0, 160)}{c.args.text?.length > 160 && "…"}”</span></div>)}
            </div>
            <p className="mt-1 text-[11px] text-muted-foreground">{t("Integrations in demo mode write only to the local simulated Jira/Slack and are labelled as simulated.")}</p>
          </div>
        )}

        {a.evidence?.length > 0 && (
          <div>
            <p className="mb-1.5 text-xs font-medium text-muted-foreground">{t("Evidence from the meeting")}</p>
            <div className="max-h-56 space-y-1.5 overflow-y-auto scrollbar-thin">
              {a.evidence.map((e: any, i: number) => e.type === "source" ? (
                <blockquote key={i} className="border-s-2 border-primary/40 ps-2 text-xs" dir="auto">
                  “{e.quote}” <span className="text-muted-foreground">— {e.speaker ?? ""} {e.timestamp && `@ ${e.timestamp}`}</span>
                </blockquote>
              ) : e.type === "related_project" ? (
                <p key={i} className="text-xs"><Badge tone="blue">{t("related project")}</Badge> {e.key} — {e.title} <span className="text-muted-foreground">({t(e.relation?.replaceAll("_", " ") ?? "")}, {t("similarity")} {e.score})</span></p>
              ) : e.type === "conflict" ? (
                <p key={i} className="text-xs" dir="auto"><Badge tone="amber">{t("conflict")}</Badge> {e.historical_decision} <span className="text-muted-foreground">({e.meeting_title})</span></p>
              ) : (
                <p key={i} className="text-xs"><Badge tone="amber">{t((e.type ?? "").replaceAll("_", " "))}</Badge> {e.message}</p>
              ))}
            </div>
          </div>
        )}

        {a.execution_result && Object.keys(a.execution_result).length > 0 && (
          <details className="rounded-md border border-border p-2 text-xs">
            <summary className="cursor-pointer font-medium">{t("Execution result")}</summary>
            <pre className="mt-2 overflow-x-auto whitespace-pre-wrap">{JSON.stringify(a.execution_result, null, 2)}</pre>
          </details>
        )}
        {a.decision_note && <p className="text-xs"><span className="text-muted-foreground">{t("Decision note")}:</span> {a.decision_note}</p>}
        {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

        {pending && a.can_decide && (
          <div className="space-y-2 border-t border-border pt-3">
            <Textarea rows={2} placeholder={t("Optional note")} value={note} onChange={(e) => setNote(e.target.value)} />
            <div className="flex gap-2">
              <Button variant="success" loading={busy === "approve"} onClick={() => decide("approve")} data-testid="approve"><Check />{t("Approve")}</Button>
              <Button variant="outline" className="text-danger" loading={busy === "reject"} onClick={() => decide("reject")} data-testid="reject"><X />{t("Reject")}</Button>
            </div>
          </div>
        )}
        {a.status === "failed" && a.can_decide && <Button variant="outline" onClick={retry} loading={busy === "retry"}><RotateCcw />{t("Retry execution")}</Button>}
      </CardContent>
    </Card>
  );
}
