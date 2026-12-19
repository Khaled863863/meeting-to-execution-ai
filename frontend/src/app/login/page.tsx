"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Languages, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { Alert, Button, Card, Field, Input } from "@/components/ui";

const DEMO = [
  ["organizer@nahda.example", "Meeting organizer"],
  ["layla@nahda.example", "Operations manager (approver)"],
  ["sara@nahda.example", "Employee"],
  ["board@nahda.example", "Executive"],
  ["admin@nahda.example", "Organization admin"],
  ["viewer@nahda.example", "Read-only viewer"],
];

export default function LoginPage() {
  const { t, locale, setLocale } = useI18n();
  const { me, refresh } = useSession();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (me) router.replace("/");
  }, [me, router]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.post("/auth/login", { email, password });
      await refresh();
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-sidebar p-4">
      <div className="grid w-full max-w-4xl gap-6 md:grid-cols-2">
        <div className="flex flex-col justify-center text-slate-200">
          <div className="mb-4 flex size-10 items-center justify-center rounded-lg bg-primary text-sm font-bold text-white">M2E</div>
          <h1 className="text-2xl font-semibold text-white">{t("Meeting-to-Execution Agent")}</h1>
          <p className="mt-2 text-sm text-slate-300">{t("Turn meeting discussions into approved projects, assigned tasks and tracked follow-ups — with human approval before anything is executed.")}</p>
          <ul className="mt-5 space-y-2 text-sm text-slate-300">
            {["Ideas are separated from decisions, with citations to the transcript.", "Nothing is sent to Jira or Slack without an authorized approval.", "Permissions, approvals and tool access are enforced by the backend, not the AI."].map((x) => (
              <li key={x} className="flex gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-400" />{t(x)}</li>
            ))}
          </ul>
        </div>
        <Card className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-semibold">{t("Sign in")}</h2>
            <Button variant="ghost" size="sm" type="button" onClick={() => setLocale(locale === "en" ? "ar" : "en")}>
              <Languages /> {locale === "en" ? "العربية" : "English"}
            </Button>
          </div>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <Field label={t("Email")}>
              <Input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required dir="ltr" />
            </Field>
            <Field label={t("Password")}>
              <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required dir="ltr" />
            </Field>
            {error && <Alert tone="red">{t(error)}</Alert>}
            <Button type="submit" loading={busy} className="mt-1">{t("Sign in")}</Button>
          </form>
          <div className="mt-6 border-t border-border pt-4">
            <p className="mb-2 text-xs font-medium text-muted-foreground">{t("Demo accounts (fictional company Nahda Logistics). Password: demo1234")}</p>
            <div className="grid gap-1">
              {DEMO.map(([e, r]) => (
                <button key={e} type="button" onClick={() => { setEmail(e); setPassword("demo1234"); }} className="flex items-center justify-between rounded px-2 py-1 text-start text-xs hover:bg-muted">
                  <span dir="ltr" className="font-mono">{e}</span>
                  <span className="text-muted-foreground">{t(r)}</span>
                </button>
              ))}
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
