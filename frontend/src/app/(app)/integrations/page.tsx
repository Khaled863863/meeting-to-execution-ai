"use client";
import { useState } from "react";
import { Ban, MessageSquare, Plug, Ticket, Users } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { fmtDateTime } from "@/lib/utils";
import { Alert, Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, PageHeader, PageLoader, Select, Table, Tabs, Td, Th } from "@/components/ui";
import { SimulatedBadge, StatusBadge } from "@/components/status";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Tab = "overview" | "jira" | "slack" | "activity";
const ICON: Record<string, any> = { hr: Users, jira: Ticket, slack: MessageSquare };

export default function IntegrationsPage() {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("overview");
  const { data, reload } = useData<any>("/integrations");
  return (
    <div>
      <PageHeader title={t("Integrations")} description={t("HR, Jira and Slack are reached only through the policy-enforcing tool gateway. In demo mode every record is local and labelled simulated.")} />
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[{ value: "overview", label: t("Connections & tools") }, { value: "jira", label: t("Jira issues") }, { value: "slack", label: t("Slack messages") }, { value: "activity", label: t("Tool activity") }]} />
      <div className="mt-4">
        {!data ? <PageLoader /> : tab === "overview" ? <Overview data={data} reload={reload} /> : tab === "jira" ? <Jira /> : tab === "slack" ? <Slack /> : <Activity data={data} />}
      </div>
    </div>
  );
}

function Overview({ data, reload }: { data: any; reload: () => void }) {
  const { t } = useI18n();
  const { can } = useSession();
  const [err, setErr] = useState("");
  const setMode = async (provider: string, mode: string) => {
    setErr("");
    try {
      await api.patch(`/integrations/${provider}`, { mode });
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="space-y-4">
      {err && <Alert tone="red">{err}</Alert>}
      <div className="grid gap-3 lg:grid-cols-3">
        {data.integrations.map((i: any) => {
          const Icon = ICON[i.provider] ?? Plug;
          return (
            <Card key={i.provider}>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2 uppercase"><Icon className="size-4" />{i.provider}</CardTitle>
                  {i.mode === "demo" ? <SimulatedBadge /> : i.verified ? <Badge tone="green">{t("connected (verified)")}</Badge> : <Badge tone="amber">{t("connected (unverified)")}</Badge>}
                </div>
                <CardDescription>{t(i.verification_note)}</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <p>{t("Credentials configured on server")}: <span className="font-medium">{i.credentials_configured ? t("yes") : t("no")}</span></p>
                <p>{t("Scopes")}: {i.scopes.join(", ")}</p>
                {can("integrations.manage") && (
                  <div className="flex items-center gap-2"><span className="text-muted-foreground">{t("Mode")}</span>
                    <Select value={i.mode} onChange={(e) => setMode(i.provider, e.target.value)} className="h-8 w-40 text-xs"><option value="demo">{t("demo (simulated)")}</option><option value="connected">{t("connected")}</option></Select>
                  </div>
                )}
                <div className="space-y-1 border-t border-border pt-2">
                  {i.tools.map((tool: any) => (
                    <div key={tool.name} className="flex items-start justify-between gap-2">
                      <span><code className="text-[11px]">{tool.name}</code><span className="block text-[11px] text-muted-foreground">{tool.purpose}</span></span>
                      <span className="flex shrink-0 gap-1"><Badge tone={tool.access === "write" ? "amber" : "slate"}>{t(tool.access)}</Badge>{tool.requires_approval && <Badge tone="red">{t("approval")}</Badge>}</span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2"><Ban className="size-4" />{t("Never exposed to the agent")}</CardTitle><CardDescription>{t("Examples of tools that are not on the allowlist; any request for them is blocked and logged.")}</CardDescription></CardHeader>
        <CardContent className="flex flex-wrap gap-1.5">{data.forbidden_tools_examples.map((f: string) => <Badge key={f} tone="red"><code>{f}</code></Badge>)}</CardContent>
      </Card>
    </div>
  );
}

function Jira() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { data, reload } = useData<any[]>("/integrations/jira/issues");
  const setStatus = async (key: string, status: string) => {
    await api.post(`/integrations/jira/issues/${key}/status?status=${encodeURIComponent(status)}`);
    reload();
  };
  if (!data) return <PageLoader />;
  return (
    <div className="space-y-2">
      <Alert tone="amber">{t("Simulated Jira: issues are stored locally and were not sent to a real Jira instance.")}</Alert>
      <Table>
        <thead><tr><Th>{t("Key")}</Th><Th>{t("Summary")}</Th><Th>{t("Assignee")}</Th><Th>{t("Due")}</Th><Th>{t("Status")}</Th><Th>{t("Origin")}</Th><Th>{t("Created")}</Th></tr></thead>
        <tbody>
          {data.map((i) => (
            <tr key={i.key} data-testid="jira-issue">
              <Td className="font-mono text-xs">{i.key}</Td>
              <Td dir="auto">{i.summary}</Td>
              <Td>{i.assignee || "—"}</Td>
              <Td className="whitespace-nowrap">{i.due_date ?? "—"}</Td>
              <Td>{can("integrations.manage") ? <Select value={i.status} onChange={(e) => setStatus(i.key, e.target.value)} className="h-7 w-32 text-xs" title={t("Simulate a change made inside Jira")}>{["To Do", "In Progress", "Blocked", "Done"].map((s) => <option key={s}>{s}</option>)}</Select> : i.status}</Td>
              <Td><span className="flex items-center gap-1 text-xs">{t(i.origin)}<SimulatedBadge simulated={i.simulated} /></span></Td>
              <Td className="whitespace-nowrap text-xs text-muted-foreground">{fmtDateTime(i.created_at, locale)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Slack() {
  const { t, locale } = useI18n();
  const { data } = useData<any[]>("/integrations/slack/messages");
  if (!data) return <PageLoader />;
  return (
    <div className="space-y-2">
      <Alert tone="amber">{t("Simulated Slack: messages are stored locally and were not delivered to a real workspace.")}</Alert>
      {data.map((m) => (
        <Card key={m.id} className="p-3" data-testid="slack-message">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-medium">{m.channel || `${t("DM")} → ${m.recipient}`}</span>
            <Badge tone="slate">{t(m.kind)}</Badge><span className="text-muted-foreground">{t("from")} {m.author}</span><SimulatedBadge simulated={m.simulated} />
            <span className="ms-auto text-muted-foreground">{fmtDateTime(m.created_at, locale)}</span>
          </div>
          <p className="mt-1 whitespace-pre-line text-sm" dir="auto">{m.text}</p>
        </Card>
      ))}
    </div>
  );
}

function Activity({ data }: { data: any }) {
  const { t, locale } = useI18n();
  return (
    <Table>
      <thead><tr><Th>{t("Time")}</Th><Th>{t("Tool")}</Th><Th>{t("Actor")}</Th><Th>{t("Outcome")}</Th><Th>{t("Details")}</Th></tr></thead>
      <tbody>
        {data.recent_activity.map((a: any) => (
          <tr key={a.id}>
            <Td className="whitespace-nowrap text-xs">{fmtDateTime(a.created_at, locale)}</Td>
            <Td className="font-mono text-xs">{a.action.replace(/^tool\./, "")}</Td>
            <Td className="text-xs">{a.actor}</Td>
            <Td><StatusBadge status={a.outcome === "success" ? "completed" : a.outcome === "denied" ? "rejected" : "failed"} /></Td>
            <Td className="max-w-md truncate font-mono text-[11px] text-muted-foreground">{JSON.stringify(a.details)}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
