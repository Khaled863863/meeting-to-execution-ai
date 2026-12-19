"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Bell, BookOpen, Building2, CheckSquare, ClipboardCheck, FolderKanban, Gauge, Languages, LogOut, Menu, Mic, Plug, Shield, Users,
} from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { cn } from "@/lib/utils";
import { Badge, Button, PageLoader } from "./ui";

const NAV = [
  { href: "/", label: "Dashboard", icon: Gauge, perm: null },
  { href: "/meetings", label: "Meetings", icon: Mic, perm: "meetings.read" },
  { href: "/projects", label: "Projects", icon: FolderKanban, perm: "projects.read" },
  { href: "/tasks", label: "My tasks", icon: CheckSquare, perm: "tasks.read" },
  { href: "/approvals", label: "Approvals", icon: ClipboardCheck, perm: "approvals.read" },
  { href: "/knowledge", label: "Knowledge", icon: BookOpen, perm: "knowledge.read" },
  { href: "/team", label: "Team", icon: Users, perm: "team.read" },
  { href: "/integrations", label: "Integrations", icon: Plug, perm: "projects.read" },
  { href: "/admin", label: "Administration", icon: Shield, perm: "audit.read|observability.read|users.manage" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { me, loading, can, refresh } = useSession();
  const { t, locale, setLocale } = useI18n();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [unread, setUnread] = useState(0);
  const [pending, setPending] = useState(0);

  useEffect(() => {
    if (!loading && !me) router.replace("/login");
  }, [loading, me, router]);

  useEffect(() => {
    if (!me) return;
    const load = () => {
      api.get<{ read: boolean }[]>("/notifications").then((n) => setUnread(n.filter((x) => !x.read).length)).catch(() => {});
      if (can("approvals.read"))
        api.get<{ status: string; can_decide: boolean }[]>("/approvals?status=pending").then((a) => setPending(a.filter((x) => x.can_decide).length)).catch(() => {});
    };
    load();
    const id = window.setInterval(load, 20000);
    return () => window.clearInterval(id);
  }, [me, can, pathname]);

  if (loading || !me) return <PageLoader />;

  const nav = NAV.filter((n) => !n.perm || n.perm.split("|").some((p) => can(p)));
  const logout = async () => {
    await api.post("/auth/logout").catch(() => {});
    await refresh();
    router.replace("/login");
  };
  const switchOrg = async (id: number) => {
    await api.post("/auth/switch-org", { org_id: id });
    await refresh();
    router.push("/");
  };

  return (
    <div className="flex min-h-screen">
      <aside className={cn("fixed inset-y-0 start-0 z-30 w-60 shrink-0 bg-sidebar text-slate-200 transition-transform md:static md:translate-x-0", open ? "translate-x-0" : "-translate-x-full rtl:translate-x-full md:rtl:translate-x-0")}>
        <div className="flex h-14 items-center gap-2 border-b border-white/10 px-4">
          <div className="flex size-7 items-center justify-center rounded bg-primary text-xs font-bold text-white">M2E</div>
          <div className="leading-tight">
            <p className="text-sm font-semibold text-white">{t("Meeting-to-Execution")}</p>
            <p className="text-[10px] text-slate-400">{t("Agent workspace")}</p>
          </div>
        </div>
        <nav className="flex flex-col gap-0.5 p-2">
          {nav.map((n) => {
            const active = n.href === "/" ? pathname === "/" : pathname.startsWith(n.href);
            return (
              <Link key={n.href} href={n.href} onClick={() => setOpen(false)} className={cn("flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors", active ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5 hover:text-white")}>
                <n.icon className="size-4" />
                <span className="flex-1">{t(n.label)}</span>
                {n.href === "/approvals" && pending > 0 && <span className="rounded-full bg-amber-400 px-1.5 text-[10px] font-semibold text-slate-900">{pending}</span>}
              </Link>
            );
          })}
        </nav>
        <div className="absolute bottom-0 w-full border-t border-white/10 p-3 text-[11px] text-slate-400">
          <p>{t("Fictional demo data. Integrations run in demo mode unless marked live.")}</p>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-20 bg-black/30 md:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-border bg-surface/95 px-4 backdrop-blur">
          <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setOpen(true)} aria-label="Menu">
            <Menu />
          </Button>
          <div className="flex min-w-0 items-center gap-2">
            <Building2 className="size-4 text-muted-foreground" />
            {me.orgs.length > 1 ? (
              <select aria-label={t("Organization")} className="max-w-56 truncate rounded border-none bg-transparent text-sm font-medium focus:outline-none" value={me.org.id} onChange={(e) => switchOrg(Number(e.target.value))}>
                {me.orgs.map((o) => (
                  <option key={o.id} value={o.id}>{o.name}</option>
                ))}
              </select>
            ) : (
              <span className="truncate text-sm font-medium">{me.org.name}</span>
            )}
          </div>
          <div className="ms-auto flex items-center gap-1">
            <Button variant="ghost" size="sm" onClick={() => setLocale(locale === "en" ? "ar" : "en")} aria-label="Language">
              <Languages /> {locale === "en" ? "العربية" : "English"}
            </Button>
            <Link href="/notifications" className="relative rounded-md p-2 hover:bg-muted" aria-label={t("Notifications")}>
              <Bell className="size-4" />
              {unread > 0 && <span className="absolute -end-0.5 -top-0.5 rounded-full bg-danger px-1 text-[10px] font-semibold text-white">{unread}</span>}
            </Link>
            <div className="hidden text-end leading-tight sm:block">
              <p className="text-sm font-medium" data-testid="current-user">{me.user.name}</p>
              <p className="text-[11px] text-muted-foreground">{t(me.role.replaceAll("_", " "))}</p>
            </div>
            <Button variant="ghost" size="icon" onClick={logout} aria-label={t("Sign out")} title={t("Sign out")}>
              <LogOut className="flip-rtl" />
            </Button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1400px] flex-1 p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}

export function RoleBadge({ role }: { role: string }) {
  const { t } = useI18n();
  return <Badge tone="blue">{t(role.replaceAll("_", " "))}</Badge>;
}
