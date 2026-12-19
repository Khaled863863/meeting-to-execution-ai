"use client";
import { Badge } from "./ui";
import { useI18n } from "@/lib/i18n";

type Tone = "neutral" | "blue" | "green" | "amber" | "red" | "violet" | "slate";
const TONES: Record<string, Tone> = {
  // workflow / meeting
  uploaded: "slate", processing: "blue", analysis_completed: "blue", awaiting_approval: "amber", approved: "green",
  synchronized: "green", in_progress: "blue", completed: "green", failed: "red", cancelled: "slate",
  completed_no_plan: "green", pending: "slate", running: "blue", skipped: "slate",
  // project
  draft: "slate", active: "green", on_hold: "amber", rejected: "red", archived: "slate",
  // task
  not_started: "slate", blocked: "red",
  // approvals
  executed: "green", expired: "slate", superseded: "slate",
  // items
  accepted: "green", edited: "violet",
  // priority / severity
  high: "red", medium: "amber", low: "slate", critical: "red",
};

export function StatusBadge({ status }: { status?: string | null }) {
  const { t } = useI18n();
  if (!status) return null;
  return <Badge tone={TONES[status] ?? "neutral"}>{t(status.replaceAll("_", " "))}</Badge>;
}

export const CATEGORY_TONE: Record<string, Tone> = {
  decision: "green", idea: "violet", action_item: "blue", commitment: "blue", risk: "red", question: "amber",
  insight: "slate", follow_up: "amber", topic: "neutral",
};

export function SimulatedBadge({ simulated = true }: { simulated?: boolean }) {
  const { t } = useI18n();
  return simulated ? <Badge tone="amber">{t("simulated")}</Badge> : <Badge tone="green">{t("live")}</Badge>;
}

export function AnalyzerBadge({ analyzer }: { analyzer?: string }) {
  const { t } = useI18n();
  if (!analyzer) return null;
  if (analyzer.startsWith("rule_based")) return <Badge tone="slate" title={t("Deterministic analyzer (no LLM). Not AI inference.")}>{t("deterministic analyzer (no LLM)")}</Badge>;
  return <Badge tone="violet">{t("local LLM")}: {analyzer.replace(/^ollama:/, "")}</Badge>;
}
