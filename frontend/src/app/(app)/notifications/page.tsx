"use client";
import Link from "next/link";
import { useState } from "react";
import { Bell, Check } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useData } from "@/lib/use-data";
import { cn, fmtDateTime } from "@/lib/utils";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, Empty, Field, Input, PageHeader, PageLoader } from "@/components/ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
export default function NotificationsPage() {
  const { t, locale } = useI18n();
  const { data, reload } = useData<any[]>("/notifications");
  const read = async (id: number) => {
    await api.post(`/notifications/${id}/read`);
    reload();
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
      <div>
        <PageHeader title={t("Notifications")} description={t("Reminders, escalations, approvals and reports addressed to you.")} />
        {!data ? <PageLoader /> : data.length === 0 ? <Empty title={t("You're all caught up")} /> : (
          <div className="space-y-2">
            {data.map((n) => (
              <Card key={n.id} className={cn("flex items-start gap-3 p-3", !n.read && "border-primary/40 bg-blue-50/40")}>
                <Bell className="mt-0.5 size-4 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2"><Badge tone="blue">{t(n.kind.replaceAll("_", " "))}</Badge><span className="text-sm font-medium">{n.title}</span></div>
                  <p className="mt-0.5 whitespace-pre-line text-sm text-muted-foreground" dir="auto">{n.body}</p>
                  <p className="mt-1 text-[11px] text-muted-foreground">{fmtDateTime(n.created_at, locale)} {n.link && <Link href={n.link} className="ms-2 text-primary hover:underline">{t("Open")}</Link>}</p>
                </div>
                {!n.read && <Button size="sm" variant="ghost" onClick={() => read(n.id)}><Check />{t("Mark read")}</Button>}
              </Card>
            ))}
          </div>
        )}
      </div>
      <Preferences />
    </div>
  );
}

function Preferences() {
  const { t } = useI18n();
  const { data } = useData<any>("/preferences");
  const [form, setForm] = useState<any>(null);
  const [msg, setMsg] = useState("");
  const f = form ?? data;
  if (!f) return null;
  const toggle = (ch: string) => setForm({ ...f, channels: f.channels.includes(ch) ? f.channels.filter((c: string) => c !== ch) : [...f.channels, ch] });
  return (
    <Card className="h-fit">
      <CardHeader><CardTitle>{t("Reminder preferences")}</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        <Field label={t("Reminder frequency (days)")}><Input type="number" min={1} max={30} value={f.reminder_frequency_days} onChange={(e) => setForm({ ...f, reminder_frequency_days: Number(e.target.value) })} /></Field>
        <div className="flex gap-4">{["in_app", "slack"].map((ch) => <label key={ch} className="flex items-center gap-1.5"><input type="checkbox" checked={f.channels.includes(ch)} onChange={() => toggle(ch)} />{t(ch === "in_app" ? "In-app" : "Slack DM")}</label>)}</div>
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={f.muted} onChange={(e) => setForm({ ...f, muted: e.target.checked })} />{t("Mute reminders")}</label>
        <Button size="sm" onClick={async () => { await api.put("/preferences", f); setMsg(t("Saved.")); }}>{t("Save")}</Button>
        {msg && <Alert tone="green">{msg}</Alert>}
      </CardContent>
    </Card>
  );
}
