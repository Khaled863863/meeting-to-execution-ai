"use client";
import { useEffect, useRef, useState } from "react";
import { FileText, Mic, Square, Upload, Wand2 } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Tabs, Textarea } from "./ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Mode = "demo" | "paste" | "upload" | "record";
const CHUNK_MS = 30000;

export function InputPanel({ meetingId, transcription, hasTranscript, recordings, documents, onChange }: {
  meetingId: number; transcription: any; hasTranscript: boolean; recordings: any[]; documents: any[]; onChange: () => void;
}) {
  const { t } = useI18n();
  const [mode, setMode] = useState<Mode>("demo");
  const [msg, setMsg] = useState<{ tone: "green" | "red" | "amber" | "blue"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      onChange();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="mb-3">
      <CardHeader>
        <CardTitle>{hasTranscript ? t("Add more content") : t("Add meeting content")}</CardTitle>
        <CardDescription>{t("Record live (with consent), upload a recording, transcript or documents, or load the fictional demo transcript.")}</CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs<Mode> value={mode} onChange={setMode} tabs={[
          { value: "demo", label: <><Wand2 className="size-3.5" />{t("Demo transcript")}</> },
          { value: "paste", label: <><FileText className="size-3.5" />{t("Paste transcript")}</> },
          { value: "upload", label: <><Upload className="size-3.5" />{t("Upload file")}</> },
          { value: "record", label: <><Mic className="size-3.5" />{t("Record")}</> },
        ]} />
        <div className="mt-3">
          {mode === "demo" && (
            <div className="space-y-2">
              <p className="text-sm text-muted-foreground">{t("Loads a fictional, pre-written bilingual (English/Arabic) steering-meeting transcript. It is labelled as a fixture — not a live recording.")}</p>
              <Button data-testid="load-demo" loading={busy} onClick={() => run(async () => {
                const r = await api.post(`/meetings/${meetingId}/demo-transcript`);
                setMsg({ tone: "green", text: t("Loaded {n} transcript segments (fixture).", { n: r.segments }) });
              })}>{t("Load demo transcript")}</Button>
            </div>
          )}
          {mode === "paste" && <PasteTranscript meetingId={meetingId} busy={busy} run={run} setMsg={setMsg} />}
          {mode === "upload" && <UploadFile meetingId={meetingId} busy={busy} run={run} setMsg={setMsg} />}
          {mode === "record" && <Recorder meetingId={meetingId} transcription={transcription} onChange={onChange} />}
        </div>
        {msg && <Alert tone={msg.tone} className="mt-3">{msg.text}</Alert>}
        {(recordings.length > 0 || documents.length > 0) && (
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            {recordings.map((r) => <Badge key={r.id} tone={r.transcription_status === "transcribed" ? "green" : "amber"}>{t("audio chunk")} {r.chunk_index + 1}: {t(r.transcription_status.replaceAll("_", " "))}</Badge>)}
            {documents.map((d) => <Badge key={d.id} tone={d.injection_flags ? "red" : "slate"}>{d.filename}{d.injection_flags ? ` · ${d.injection_flags} ${t("flags")}` : ""}</Badge>)}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function PasteTranscript({ meetingId, busy, run, setMsg }: any) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  return (
    <div className="space-y-2">
      <Textarea rows={6} dir="auto" placeholder={"[00:00:05] Layla Mansour (Operations): We agreed to ...\nSara: I will draft ..."} value={text} onChange={(e) => setText(e.target.value)} />
      <p className="text-[11px] text-muted-foreground">{t("Supported formats: “[hh:mm:ss] Speaker (Department): text”, “Speaker: text”, WebVTT or SRT.")}</p>
      <Button loading={busy} disabled={text.trim().length < 10} onClick={() => run(async () => {
        const r = await api.post(`/meetings/${meetingId}/transcript`, { text });
        setMsg({ tone: "green", text: t("Saved transcript with {n} segments.", { n: r.segments }) });
      })}>{t("Save transcript")}</Button>
    </div>
  );
}

function UploadFile({ meetingId, busy, run, setMsg }: any) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const isAudio = !!file && /\.(webm|ogg|wav|mp3|m4a)$/i.test(file.name);
  return (
    <div className="space-y-2">
      <input type="file" data-testid="file-input" accept=".txt,.md,.vtt,.srt,.pdf,.docx,.pptx,.csv,.xlsx,.webm,.ogg,.wav,.mp3,.m4a" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="block text-sm file:me-3 file:rounded-md file:border-0 file:bg-muted file:px-3 file:py-1.5 file:text-sm" />
      <p className="text-[11px] text-muted-foreground">{t("Documents: TXT, MD, VTT, SRT, PDF, DOCX, PPTX, CSV, XLSX. Audio: WEBM, OGG, WAV, MP3, M4A. Files are validated by type and content; macros and executables are rejected.")}</p>
      {isAudio && <ConsentBox checked={consent} onChange={setConsent} />}
      <Button loading={busy} disabled={!file || (isAudio && !consent)} onClick={() => run(async () => {
        const fd = new FormData();
        fd.append("file", file!);
        fd.append("consent", String(consent));
        const r = await api.form(`/meetings/${meetingId}/upload`, fd);
        if (r.transcription_status) {
          setMsg(r.transcription_status === "transcribed"
            ? { tone: "green", text: t("Audio transcribed locally.") }
            : { tone: "amber", text: t("Recording stored, but transcription is unavailable in this environment ({reason}). Paste or upload a transcript instead.", { reason: r.transcription?.reason ?? r.transcription_status }) });
        } else {
          setMsg({ tone: r.injection_flags ? "amber" : "green", text: t("Uploaded: {n} segments extracted.", { n: r.segments }) + (r.injection_flags ? " " + t("{n} suspicious passage(s) flagged and quarantined.", { n: r.injection_flags }) : "") });
        }
      })}><Upload />{t("Upload")}</Button>
    </div>
  );
}

function ConsentBox({ checked, onChange }: { checked: boolean; onChange: (v: boolean) => void }) {
  const { t } = useI18n();
  return (
    <label className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-2 text-xs text-amber-950">
      <input type="checkbox" className="mt-0.5" checked={checked} onChange={(e) => onChange(e.target.checked)} data-testid="consent" />
      {t("I confirm all participants were informed and consented to this meeting being recorded and transcribed.")}
    </label>
  );
}

function Recorder({ meetingId, transcription, onChange }: { meetingId: number; transcription: any; onChange: () => void }) {
  const { t } = useI18n();
  const [consent, setConsent] = useState(false);
  const [state, setState] = useState<"idle" | "recording" | "stopping">("idle");
  const [elapsed, setElapsed] = useState(0);
  const [log, setLog] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const rec = useRef<MediaRecorder | null>(null);
  const chunk = useRef(0);
  const timer = useRef<number | null>(null);

  useEffect(() => () => {
    rec.current?.stream.getTracks().forEach((tr) => tr.stop());
    if (timer.current) window.clearInterval(timer.current);
  }, []);

  const start = async () => {
    setErr("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "" });
      mr.ondataavailable = async (ev) => {
        if (!ev.data.size) return;
        const idx = chunk.current++;
        const fd = new FormData();
        fd.append("file", new File([ev.data], `chunk-${idx}.webm`, { type: "audio/webm" }));
        fd.append("chunk_index", String(idx));
        fd.append("consent", "true");
        try {
          const r = await api.form(`/meetings/${meetingId}/recording-chunk`, fd);
          setLog((l) => [...l, `${t("chunk")} ${idx + 1}: ${t(r.transcription_status.replaceAll("_", " "))}${r.text ? ` — “${r.text.slice(0, 80)}”` : ""}`]);
          onChange();
        } catch (e) {
          setLog((l) => [...l, `${t("chunk")} ${idx + 1}: ${(e as Error).message}`]);
        }
      };
      mr.onstop = () => {
        stream.getTracks().forEach((tr) => tr.stop());
        setState("idle");
      };
      mr.start(CHUNK_MS);
      rec.current = mr;
      setElapsed(0);
      timer.current = window.setInterval(() => setElapsed((x) => x + 1), 1000);
      setState("recording");
    } catch (e) {
      setErr(t("Microphone unavailable or permission denied: {e}", { e: (e as Error).message }));
    }
  };
  const stop = () => {
    setState("stopping");
    if (timer.current) window.clearInterval(timer.current);
    rec.current?.stop();
  };
  return (
    <div className="space-y-2">
      {!transcription?.available && (
        <Alert tone="amber">{t("Local transcription (faster-whisper) is not installed in this environment, so audio is stored but not transcribed. Audio is never sent to an external service.")}</Alert>
      )}
      <ConsentBox checked={consent} onChange={setConsent} />
      <div className="flex items-center gap-3">
        {state === "idle" ? (
          <Button onClick={start} disabled={!consent}><Mic />{t("Start recording")}</Button>
        ) : (
          <Button variant="destructive" onClick={stop} loading={state === "stopping"}><Square />{t("Stop")}</Button>
        )}
        {state === "recording" && <span className="flex items-center gap-2 text-sm"><span className="size-2 animate-pulse rounded-full bg-danger" />{t("Recording")} {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}</span>}
      </div>
      <p className="text-[11px] text-muted-foreground">{t("Audio is uploaded in 30-second chunks and transcribed incrementally when a local model is available.")}</p>
      {err && <Alert tone="red">{err}</Alert>}
      {log.length > 0 && <ul className="space-y-0.5 text-xs text-muted-foreground">{log.map((l, i) => <li key={i}>{l}</li>)}</ul>}
    </div>
  );
}
