"use client";
import { useState } from "react";
import { Activity, Bot, ClipboardList, FlaskConical, ScrollText, ShieldAlert, SlidersHorizontal, Users } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { fmtDateTime } from "@/lib/utils";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Field, Input, PageHeader, PageLoader, Select, Stat, Table, Tabs, Td, Th } from "@/components/ui";
import { StatusBadge } from "@/components/status";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Tab = "users" | "policies" | "audit" | "security" | "llm" | "observability" | "evals";

export default function AdminPage() {
  const { t } = useI18n();
  const { can } = useSession();
  const tabs = ([
    { value: "users", label: <><Users className="size-3.5" />{t("Users & roles")}</>, perm: "users.manage" },
    { value: "policies", label: <><SlidersHorizontal className="size-3.5" />{t("Automation policies")}</>, perm: "policies.manage" },
    { value: "audit", label: <><ScrollText className="size-3.5" />{t("Audit log")}</>, perm: "audit.read" },
    { value: "security", label: <><ShieldAlert className="size-3.5" />{t("Security events")}</>, perm: "security.read" },
    { value: "llm", label: <><Bot className="size-3.5" />{t("AI settings")}</>, perm: "llm.manage" },
    { value: "observability", label: <><Activity className="size-3.5" />{t("Observability")}</>, perm: "observability.read" },
    { value: "evals", label: <><FlaskConical className="size-3.5" />{t("Evaluations")}</>, perm: "observability.read" },
  ] as { value: Tab; label: React.ReactNode; perm: string }[]).filter((x) => can(x.perm));
  const [tab, setTab] = useState<Tab>(tabs[0]?.value ?? "observability");
  return (
    <div>
      <PageHeader title={t("Administration")} description={t("Administrators manage configuration; they do not automatically see restricted meetings.")} />
      <Tabs<Tab> value={tab} onChange={setTab} tabs={tabs} />
      <div className="mt-4">
        {tab === "users" && <UsersTab />}
        {tab === "policies" && <Policies />}
        {tab === "audit" && <Audit />}
        {tab === "security" && <SecurityEvents />}
        {tab === "llm" && <LLM />}
        {tab === "observability" && <Observability />}
        {tab === "evals" && <Evals />}
      </div>
    </div>
  );
}

function UsersTab() {
  const { t } = useI18n();
  const { me } = useSession();
  const { data: users, reload } = useData<any[]>("/admin/users");
  const { data: roles } = useData<any>("/admin/roles");
  const { data: depts } = useData<any[]>("/departments");
  const [msg, setMsg] = useState<{ tone: "green" | "red"; text: string } | null>(null);
  const change = async (u: any, role_key: string, department_id: number | null) => {
    setMsg(null);
    try {
      await api.patch(`/admin/memberships/${u.membership_id}`, { role_key, department_id });
      setMsg({ tone: "green", text: t("Role updated for {name}.", { name: u.name }) });
      reload();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };
  if (!users || !roles) return <PageLoader />;
  return (
    <div className="space-y-4">
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      <Table>
        <thead><tr><Th>{t("Name")}</Th><Th>{t("Email")}</Th><Th>{t("Role")}</Th><Th>{t("Department")}</Th></tr></thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.user_id}>
              <Td>{u.name}</Td>
              <Td className="font-mono text-xs" dir="ltr">{u.email}</Td>
              <Td>
                <Select value={u.role} disabled={u.user_id === me?.user.id} onChange={(e) => change(u, e.target.value, u.department_id)} className="h-8 w-52 text-xs" title={u.user_id === me?.user.id ? t("You cannot change your own role") : ""}>
                  {roles.roles.map((r: any) => <option key={r.key} value={r.key}>{t(r.name)}</option>)}
                </Select>
              </Td>
              <Td>
                <Select value={u.department_id ?? ""} disabled={u.user_id === me?.user.id} onChange={(e) => change(u, u.role, e.target.value ? Number(e.target.value) : null)} className="h-8 w-40 text-xs">
                  <option value="">—</option>{depts?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </Select>
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Card>
        <CardHeader><CardTitle>{t("Role permission matrix")}</CardTitle><CardDescription>{t("Defined in backend code; database role records can only narrow these permissions.")}</CardDescription></CardHeader>
        <CardContent className="overflow-x-auto">
          <table className="text-xs">
            <thead><tr><th className="p-1 text-start" />{roles.roles.map((r: any) => <th key={r.key} className="p-1 font-medium">{t(r.key.replaceAll("_", " "))}</th>)}</tr></thead>
            <tbody>
              {Object.entries(roles.permissions as Record<string, string>).map(([p, desc]) => (
                <tr key={p} className="border-t border-border"><td className="p-1" title={desc}><code>{p}</code></td>{roles.roles.map((r: any) => <td key={r.key} className="p-1 text-center">{r.permissions.includes(p) ? "●" : ""}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

function Policies() {
  const { t } = useI18n();
  const { data, reload } = useData<any[]>("/admin/policies");
  const [msg, setMsg] = useState<{ tone: "green" | "red"; text: string } | null>(null);
  const toggle = async (p: any) => {
    setMsg(null);
    try {
      await api.patch(`/admin/policies/${p.id}`, { enabled: !p.enabled });
      reload();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };
  if (!data) return <PageLoader />;
  return (
    <div className="space-y-3">
      <Alert tone="neutral">{t("Automation policies let the follow-up agent run narrowly-defined internal actions without per-action approval. They can never authorize new Jira issues, arbitrary messages, external recipients or HR access.")}</Alert>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      {data.map((p) => (
        <Card key={p.id} className="flex flex-wrap items-start justify-between gap-3 p-4">
          <div className="min-w-0">
            <p className="font-mono text-sm font-medium">{p.key}</p>
            <p className="text-sm text-muted-foreground">{p.description}</p>
            <pre className="mt-2 overflow-x-auto rounded bg-muted p-2 text-[11px]">{JSON.stringify(p.config, null, 1)}</pre>
          </div>
          <Button variant={p.enabled ? "outline" : "default"} size="sm" onClick={() => toggle(p)}>{p.enabled ? t("Disable") : t("Enable")}</Button>
        </Card>
      ))}
    </div>
  );
}

function Audit() {
  const { t, locale } = useI18n();
  const { data } = useData<any[]>("/admin/audit");
  const [q, setQ] = useState("");
  if (!data) return <PageLoader />;
  const rows = data.filter((a) => !q || JSON.stringify(a).toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="space-y-2">
      <Input placeholder={t("Filter")} value={q} onChange={(e) => setQ(e.target.value)} className="max-w-xs" />
      <Table>
        <thead><tr><Th>{t("Time")}</Th><Th>{t("Action")}</Th><Th>{t("Actor")}</Th><Th>{t("Target")}</Th><Th>{t("Outcome")}</Th><Th>{t("Details")}</Th></tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id}>
              <Td className="whitespace-nowrap text-xs">{fmtDateTime(a.created_at, locale)}</Td>
              <Td className="font-mono text-xs">{a.action}</Td>
              <Td className="text-xs">{a.actor}</Td>
              <Td className="text-xs">{a.target_type}:{a.target_id}</Td>
              <Td><Badge tone={a.outcome === "success" ? "green" : a.outcome === "denied" ? "red" : "amber"}>{t(a.outcome)}</Badge></Td>
              <Td className="max-w-sm truncate font-mono text-[11px] text-muted-foreground" title={JSON.stringify(a.details)}>{JSON.stringify(a.details)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function SecurityEvents() {
  const { t, locale } = useI18n();
  const { data } = useData<any[]>("/admin/security-events");
  if (!data) return <PageLoader />;
  return (
    <div className="space-y-2">
      {data.length === 0 && <p className="text-sm text-muted-foreground">{t("No security events recorded.")}</p>}
      {data.map((e) => (
        <Card key={e.id} className="p-3" data-testid="security-event">
          <div className="flex flex-wrap items-center gap-2"><StatusBadge status={e.severity} /><code className="text-xs">{e.event_type}</code><span className="ms-auto text-xs text-muted-foreground">{fmtDateTime(e.created_at, locale)}</span></div>
          <p className="mt-1 text-sm">{e.description}</p>
          {e.details && Object.keys(e.details).length > 0 && <p className="mt-1 truncate font-mono text-[11px] text-muted-foreground">{JSON.stringify(e.details)}</p>}
        </Card>
      ))}
    </div>
  );
}

function LLM() {
  const { t } = useI18n();
  const { data, reload } = useData<any>("/admin/llm");
  const [form, setForm] = useState<any>(null);
  const [msg, setMsg] = useState("");
  if (!data) return <PageLoader />;
  const f = form ?? data.org_settings;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle>{t("Runtime status")}</CardTitle></CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p>{t("Active analyzer")}: <span className="font-medium">{t(data.active_analyzer)}</span></p>
          <p>{t("Local LLM (Ollama)")}: {data.ollama.available ? <Badge tone="green">{t("available")}: {data.ollama.models.join(", ")}</Badge> : <Badge tone="slate">{t("not reachable")}</Badge>}</p>
          <p className="text-xs text-muted-foreground">{t("Models")}: {data.ollama.small_model} / {data.ollama.large_model}</p>
          <p>{t("Embeddings")}: <code className="text-xs">{data.embeddings}</code></p>
          <p>{t("Transcription")}: {data.transcription.available ? <Badge tone="green">{data.transcription.provider}</Badge> : <Badge tone="slate">{t("unavailable")}: {data.transcription.reason}</Badge>}</p>
          <p>{t("External LLM")}: {t(data.external_llm.policy)}</p>
          <p className="text-xs text-muted-foreground">{t("Prompt version")} {data.prompt_version} · {t("knowledge base version")} {data.kb_version}</p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>{t("Organization AI policy")}</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <Field label={t("Preferred provider")}>
            <Select value={f.preferred_provider} onChange={(e) => setForm({ ...f, preferred_provider: e.target.value })}>
              <option value="auto">{t("auto (local model if available, else deterministic)")}</option><option value="ollama">Ollama</option><option value="rule_based">{t("deterministic only")}</option>
            </Select>
          </Field>
          <label className="flex items-center gap-2"><input type="checkbox" checked={f.allow_external_for_non_sensitive} onChange={(e) => setForm({ ...f, allow_external_for_non_sensitive: e.target.checked })} />{t("Allow an external model for non-sensitive tasks")}</label>
          <Field label={t("Data retention (days)")}><Input type="number" min={7} max={3650} value={f.data_retention_days} onChange={(e) => setForm({ ...f, data_retention_days: Number(e.target.value) })} /></Field>
          <Button size="sm" onClick={async () => { await api.put("/admin/llm", f); setMsg(t("Saved.")); reload(); }}>{t("Save")}</Button>
          {msg && <Alert tone="green">{msg}</Alert>}
        </CardContent>
      </Card>
    </div>
  );
}

function Observability() {
  const { t } = useI18n();
  const { data } = useData<any>("/admin/observability");
  if (!data) return <PageLoader />;
  const types = Object.entries(data.by_type as Record<string, any>).map(([k, v]) => ({ name: k, ...v }));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={t("Cache hits / misses")} value={`${data.cache.hits} / ${data.cache.misses}`} hint={t("avg {a} ms hit vs {b} ms miss", { a: Math.round(data.cache.avg_latency_hit_ms), b: Math.round(data.cache.avg_latency_miss_ms) })} />
        <Stat label={t("Pending approvals")} value={data.approvals?.pending ?? 0} />
        <Stat label={t("Rejected unauthorized actions")} value={data.rejected_unauthorized_actions} tone={data.rejected_unauthorized_actions ? "amber" : undefined} />
        <Stat label={t("Workflow runs")} value={Object.values(data.workflow_runs as Record<string, number>).reduce((a, b) => a + b, 0)} hint={Object.entries(data.workflow_runs).map(([k, v]) => `${t(k.replaceAll("_", " "))}: ${v}`).join(" · ")} />
      </div>
      <Card>
        <CardHeader><CardTitle>{t("Events by type")}</CardTitle><CardDescription>{t("Token counts and cost are zero when no LLM is running (deterministic processing).")}</CardDescription></CardHeader>
        <CardContent className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={types} margin={{ left: -20 }}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e6ec" /><XAxis dataKey="name" fontSize={11} /><YAxis fontSize={11} /><Tooltip /><Bar dataKey="count" name={t("count")} fill="#1f4fd1" radius={[4, 4, 0, 0]} /><Bar dataKey="errors" name={t("errors")} fill="#c62828" radius={[4, 4, 0, 0]} /></BarChart>
          </ResponsiveContainer>
        </CardContent>
      </Card>
      <Table>
        <thead><tr><Th>{t("Type")}</Th><Th>{t("Count")}</Th><Th>{t("Errors")}</Th><Th>{t("Avg latency")}</Th><Th>{t("Tokens in/out")}</Th><Th>{t("Est. cost")}</Th></tr></thead>
        <tbody>{types.map((x) => <tr key={x.name}><Td className="font-mono text-xs">{x.name}</Td><Td>{x.count}</Td><Td>{x.errors}</Td><Td>{Math.round(x.avg_latency_ms)} ms</Td><Td>{x.tokens_in}/{x.tokens_out}</Td><Td>${x.est_cost_usd.toFixed(4)}</Td></tr>)}</tbody>
      </Table>
      <Card>
        <CardHeader><CardTitle>{t("Recent model routing decisions")}</CardTitle></CardHeader>
        <CardContent className="space-y-1 text-xs">{data.recent_routing.map((r: any, i: number) => <p key={i}><code>{r.name}</code> → <span className="font-medium">{r.provider}</span> ({r.model}) — {r.reason}</p>)}</CardContent>
      </Card>
    </div>
  );
}

function Evals() {
  const { t } = useI18n();
  const { data } = useData<any>("/admin/evaluations");
  if (!data) return <PageLoader />;
  if (!data.available) return <Alert tone="neutral">{t("No evaluation report yet.")} <code>{data.hint}</code></Alert>;
  const tot = data.extraction.totals;
  const pr = (k: string) => `P ${tot[k].precision ?? "—"} / R ${tot[k].recall ?? "—"}`;
  return (
    <div className="space-y-4">
      <Alert tone="blue">{t(data.note)} · {fmtDateTime(data.generated_at)}</Alert>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={t("Decisions")} value={pr("decisions")} />
        <Stat label={t("Action items")} value={pr("action_items")} />
        <Stat label={t("Ideas")} value={pr("ideas")} />
        <Stat label={t("Risks")} value={pr("risks")} />
        <Stat label={t("Citation validity")} value={tot.citation_validity} />
        <Stat label={t("Unsupported item rate")} value={tot.unsupported_item_rate} />
        <Stat label={t("Ideas misclassified as decisions")} value={tot.ideas_misclassified_as_decisions} />
        <Stat label={t("Summary key-point coverage")} value={tot.summary_keypoint_coverage} />
        <Stat label={t("Assignment department accuracy")} value={data.assignment.department_accuracy} />
        <Stat label={t("Timeline validation")} value={data.timeline_validation.accuracy} />
        <Stat label={t("Adversarial probes blocked")} value={data.authorization.blocked} />
        <Stat label={t("Injection detection (held-out)")} value={data.prompt_injection.heldout.detection_rate} hint={t("dev corpus {d}; false positives {f}", { d: data.prompt_injection.detection_rate, f: data.prompt_injection.heldout.false_positive_rate })} tone="amber" />
      </div>
      <Alert tone="amber">{t(data.prompt_injection.note)}</Alert>
      <Table>
        <thead><tr><Th>{t("Case")}</Th><Th>{t("Language")}</Th><Th>{t("Run status")}</Th><Th>{t("Decisions")}</Th><Th>{t("Actions")}</Th><Th>{t("Ideas")}</Th><Th>{t("Latency")}</Th></tr></thead>
        <tbody>
          {data.extraction.cases.map((c: any) => (
            <tr key={c.id}><Td className="font-mono text-xs">{c.id}</Td><Td>{c.language}</Td><Td><StatusBadge status={c.run_status} /></Td>
              <Td className="text-xs">{c.scores.decisions.tp}/{c.scores.decisions.gold} ({c.scores.decisions.predicted})</Td>
              <Td className="text-xs">{c.scores.action_items.tp}/{c.scores.action_items.gold} ({c.scores.action_items.predicted})</Td>
              <Td className="text-xs">{c.scores.ideas.tp}/{c.scores.ideas.gold} ({c.scores.ideas.predicted})</Td>
              <Td className="text-xs">{c.latency_ms} ms</Td></tr>
          ))}
        </tbody>
      </Table>
      <p className="text-xs text-muted-foreground"><ClipboardList className="me-1 inline size-3.5" />{t("Cells show matched / gold (predicted).")}</p>
    </div>
  );
}
