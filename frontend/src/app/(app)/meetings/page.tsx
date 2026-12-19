"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Lock, Plus, Search } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { fmtDate } from "@/lib/utils";
import { Alert, Badge, Button, Dialog, DialogContent, DialogTrigger, Empty, Field, Input, PageHeader, PageLoader, Select, Table, Td, Textarea, Th } from "@/components/ui";
import { StatusBadge } from "@/components/status";

export default function MeetingsPage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [q, setQ] = useState("");
  const { data, error } = useData<any[]>(`/meetings${q ? `?q=${encodeURIComponent(q)}` : ""}`); // eslint-disable-line @typescript-eslint/no-explicit-any
  return (
    <div>
      <PageHeader title={t("Meetings")} description={t("Only meetings you are authorized to access are listed.")} actions={can("meetings.create") && <NewMeetingDialog />} />
      <div className="mb-3 flex max-w-sm items-center gap-2">
        <Search className="size-4 text-muted-foreground" />
        <Input placeholder={t("Search meetings")} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {error && <Alert tone="red">{error}</Alert>}
      {!data ? <PageLoader /> : data.length === 0 ? <Empty title={t("No meetings found")} /> : (
        <Table>
          <thead><tr><Th>{t("Meeting")}</Th><Th>{t("Date")}</Th><Th>{t("Department")}</Th><Th>{t("Access")}</Th><Th>{t("Outcomes")}</Th><Th>{t("Status")}</Th></tr></thead>
          <tbody>
            {data.map((m) => (
              <tr key={m.id} className="hover:bg-muted/40">
                <Td><Link href={`/meetings/${m.id}`} className="font-medium text-primary hover:underline">{m.title}</Link></Td>
                <Td className="whitespace-nowrap text-muted-foreground">{fmtDate(m.meeting_date, locale)}</Td>
                <Td>{m.department ?? "—"}</Td>
                <Td>{m.confidentiality === "organization" ? <span className="text-xs text-muted-foreground">{t("organization")}</span> : <Badge tone={m.confidentiality === "restricted" ? "red" : "amber"}><Lock className="size-3" />{t(m.confidentiality)}</Badge>}</Td>
                <Td className="text-xs text-muted-foreground whitespace-nowrap">
                  {m.counts?.decision ?? 0} {t("decisions")} · {m.counts?.idea ?? 0} {t("ideas")} · {(m.counts?.action_item ?? 0) + (m.counts?.commitment ?? 0)} {t("actions")}
                </Td>
                <Td><StatusBadge status={m.status} /></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}

function NewMeetingDialog() {
  const { t } = useI18n();
  const router = useRouter();
  const { data: depts } = useData<any[]>("/departments"); // eslint-disable-line @typescript-eslint/no-explicit-any
  const [form, setForm] = useState({ title: "", description: "", meeting_date: new Date().toISOString().slice(0, 10), department_id: "", confidentiality: "organization", language: "auto", participants: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const m = await api.post("/meetings", {
        ...form,
        department_id: form.department_id ? Number(form.department_id) : null,
        participants: form.participants.split(",").map((p) => p.trim()).filter(Boolean).map((p) => ({ display_name: p })),
      });
      router.push(`/meetings/${m.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };
  return (
    <Dialog>
      <DialogTrigger asChild><Button data-testid="new-meeting"><Plus />{t("New meeting")}</Button></DialogTrigger>
      <DialogContent title={t("New meeting")} description={t("After creating the meeting you can record audio, upload a transcript or documents, or load the demo transcript.")}>
        <form onSubmit={submit} className="flex flex-col gap-3">
          <Field label={t("Title")}><Input required minLength={2} value={form.title} onChange={(e) => set("title", e.target.value)} name="title" /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("Date")}><Input type="date" required value={form.meeting_date} onChange={(e) => set("meeting_date", e.target.value)} /></Field>
            <Field label={t("Department")}>
              <Select value={form.department_id} onChange={(e) => set("department_id", e.target.value)} name="department">
                <option value="">—</option>
                {depts?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </Select>
            </Field>
            <Field label={t("Confidentiality")}>
              <Select value={form.confidentiality} onChange={(e) => set("confidentiality", e.target.value)}>
                <option value="organization">{t("organization")}</option>
                <option value="department">{t("department")}</option>
                <option value="restricted">{t("restricted")}</option>
              </Select>
            </Field>
            <Field label={t("Language")}>
              <Select value={form.language} onChange={(e) => set("language", e.target.value)}>
                <option value="auto">{t("Auto-detect")}</option><option value="en">English</option><option value="ar">العربية</option><option value="mixed">{t("Mixed")}</option>
              </Select>
            </Field>
          </div>
          <Field label={t("Description")}><Textarea rows={2} value={form.description} onChange={(e) => set("description", e.target.value)} /></Field>
          <Field label={t("Participants")} hint={t("Comma-separated names. Restricted meetings are visible only to the organizer and participants.")}><Input value={form.participants} onChange={(e) => set("participants", e.target.value)} /></Field>
          {error && <Alert tone="red">{error}</Alert>}
          <Button type="submit" loading={busy}>{t("Create meeting")}</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
