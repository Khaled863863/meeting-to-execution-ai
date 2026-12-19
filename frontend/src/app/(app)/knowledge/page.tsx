"use client";
import Link from "next/link";
import { useState } from "react";
import { BookOpen, FileText, Search, Send, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useData } from "@/lib/use-data";
import { fmtDate } from "@/lib/utils";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Empty, Input, PageHeader, Select, Tabs } from "@/components/ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Tab = "ask" | "search" | "documents";

export default function KnowledgePage() {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("ask");
  return (
    <div>
      <PageHeader title={t("Organizational knowledge")} description={t("Answers are grounded in meetings, decisions, projects and documents you are allowed to access, with citations.")} />
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[{ value: "ask", label: t("Ask") }, { value: "search", label: t("Search") }, { value: "documents", label: t("Documents") }]} />
      <div className="mt-4">{tab === "ask" ? <Ask /> : tab === "search" ? <SearchTab /> : <Documents />}</div>
    </div>
  );
}

const EXAMPLES = ["Was the help center idea discussed before?", "Why was the loyalty program postponed?", "What is the status of the SSO upgrade?", "ما هو هدف وقت الاستجابة لتذاكر الدعم؟"];

function Ask() {
  const { t, locale } = useI18n();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const ask = async (question: string) => {
    setQ(question);
    setBusy(true);
    setErr("");
    try {
      setRes(await api.post("/knowledge/ask", { question }));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-4">
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }} className="flex gap-2">
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Ask a question about past meetings, decisions or projects")} dir="auto" data-testid="ask-input" />
        <Button type="submit" loading={busy} disabled={q.trim().length < 3}><Send className="flip-rtl" />{t("Ask")}</Button>
      </form>
      <div className="flex flex-wrap gap-2">{EXAMPLES.map((x) => <button key={x} onClick={() => ask(x)} className="rounded-full border border-border bg-surface px-3 py-1 text-xs hover:bg-muted" dir="auto">{x}</button>)}</div>
      {err && <Alert tone="red">{err}</Alert>}
      {res && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={res.method.startsWith("extractive") ? "slate" : "violet"}>{t(res.method)}</Badge>
              {res.cache?.hit && <Badge tone="green">{t("cached")} ({t("similarity")} {res.cache.similarity})</Badge>}
              <span className="text-[11px] text-muted-foreground">{Math.round(res.latency_ms)} ms</span>
              {res.excluded_flagged_sources > 0 && <Badge tone="amber">{t("{n} suspicious source(s) excluded", { n: res.excluded_flagged_sources })}</Badge>}
            </div>
          </CardHeader>
          <CardContent>
            {res.security_notice && <Alert tone="amber" className="mb-3">{t(res.security_notice)}</Alert>}
            <p className="whitespace-pre-line text-sm leading-relaxed" dir="auto" data-testid="answer">{res.answer}</p>
            {res.citations?.length > 0 && (
              <div className="mt-4 space-y-2 border-t border-border pt-3">
                <p className="text-xs font-medium text-muted-foreground">{t("Sources")}</p>
                {res.citations.map((c: any) => (
                  <div key={c.n} className="rounded-md bg-muted/50 p-2 text-xs" data-testid="citation">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">[{c.n}] {c.title}</span>
                      <span className="text-muted-foreground">{t(c.source_type)} · {fmtDate(c.date, locale)}</span>
                    </div>
                    <p className="mt-1 text-muted-foreground" dir="auto">{c.snippet}</p>
                    {c.meeting_id && <Link className="mt-1 inline-block text-primary hover:underline" href={`/meetings/${c.meeting_id}`}>{t("Open source")}{c.source_ref?.start && ` @ ${c.source_ref.start}`}</Link>}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function SearchTab() {
  const { t, locale } = useI18n();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<any[] | null>(null);
  const run = async (e: React.FormEvent) => {
    e.preventDefault();
    setHits(await api.get(`/knowledge/search?q=${encodeURIComponent(q)}`));
  };
  return (
    <div className="space-y-3">
      <form onSubmit={run} className="flex gap-2"><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Keywords or a phrase")} dir="auto" /><Button type="submit" disabled={q.trim().length < 2}><Search />{t("Search")}</Button></form>
      {hits && hits.length === 0 && <Empty title={t("No results")} />}
      {hits?.map((h) => (
        <Card key={h.chunk_id} className="p-3">
          <div className="flex items-center justify-between gap-2 text-xs"><span className="font-medium">{h.title}</span><span className="text-muted-foreground">{t(h.source_type)} · {fmtDate(h.date, locale)} · {t("score")} {h.score}</span></div>
          <p className="mt-1 line-clamp-3 whitespace-pre-line text-sm" dir="auto">{h.text}</p>
          {h.flagged_injection && <Badge tone="red" className="mt-1">{t("contains suspected instructions")}</Badge>}
        </Card>
      ))}
    </div>
  );
}

function Documents() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { data, reload } = useData<any[]>("/knowledge/documents");
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState("policy");
  const [msg, setMsg] = useState<{ tone: "green" | "red" | "amber"; text: string } | null>(null);
  const upload = async () => {
    const fd = new FormData();
    fd.append("file", file!);
    fd.append("doc_type", docType);
    try {
      const r = await api.form("/knowledge/documents", fd);
      setMsg(r.injection_flags ? { tone: "amber", text: t("Indexed, but {n} suspicious passage(s) were flagged and will be excluded from answers.", { n: r.injection_flags }) } : { tone: "green", text: t("Document indexed.") });
      reload();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };
  return (
    <div className="space-y-4">
      {can("knowledge.upload") && (
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><Upload className="size-4" />{t("Add a document")}</CardTitle><CardDescription>{t("Policies, plans and minutes become searchable for users who can access them.")}</CardDescription></CardHeader>
          <CardContent className="flex flex-wrap items-center gap-2">
            <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} accept=".txt,.md,.pdf,.docx,.pptx,.csv,.xlsx" className="text-sm file:me-3 file:rounded-md file:border-0 file:bg-muted file:px-3 file:py-1.5" />
            <Select value={docType} onChange={(e) => setDocType(e.target.value)} className="w-40">{["policy", "reference", "minutes"].map((d) => <option key={d} value={d}>{t(d)}</option>)}</Select>
            <Button onClick={upload} disabled={!file}>{t("Upload")}</Button>
            {msg && <Alert tone={msg.tone} className="w-full">{msg.text}</Alert>}
          </CardContent>
        </Card>
      )}
      {data && data.length === 0 && <Empty title={t("No documents yet")} />}
      <div className="grid gap-2 md:grid-cols-2">
        {data?.map((d) => (
          <Card key={d.id} className="flex items-start gap-3 p-3">
            <FileText className="mt-0.5 size-5 text-muted-foreground" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{d.title}</p>
              <p className="text-xs text-muted-foreground">{t(d.doc_type)} · {fmtDate(d.created_at, locale)} {d.page_count ? `· ${d.page_count} ${t("pages")}` : ""}</p>
            </div>
            {d.injection_flags > 0 && <Badge tone="red">{d.injection_flags} {t("flags")}</Badge>}
            <BookOpen className="hidden" />
          </Card>
        ))}
      </div>
    </div>
  );
}
