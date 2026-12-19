// Renders one transparent 1920x1080 caption overlay per app beat (step title + narration text + honesty tag).
const path = require("path"); const fs = require("fs");
const { chromium } = require(path.resolve(__dirname, "../../frontend/node_modules/playwright"));
const OUT = path.resolve(process.argv[2]); fs.mkdirSync(OUT, { recursive: true });
const NARR = Object.fromEntries(JSON.parse(fs.readFileSync(path.join(__dirname, "narration.json"))).map((b) => [b.id, b.text]));
// "final" mode: captions written for reading (captions.json: [id, title, text]) and a quieter honesty tag
const FINAL = process.argv[3] === "final";
if (FINAL) for (const [id, title, text] of JSON.parse(fs.readFileSync(path.join(__dirname, "captions.json")))) { NARR[id] = text; }
const FT = FINAL ? Object.fromEntries(JSON.parse(fs.readFileSync(path.join(__dirname, "captions.json"))).map((c) => [c[0], c[1]])) : null;
const TITLES = {
  a_login: "Secure sign-in", a_dash: "Executive dashboard", b_create: "Create a meeting", b_upload: "Upload the transcript",
  b_process: "14-stage analysis pipeline", b_outcomes: "Decisions · actions · ideas · risks", b_cite: "Every item is cited",
  b_knowledge: "Organizational memory (RAG)", b_project: "Project, tasks & recommended owners", c_approvals: "Human approval",
  c_approve: "Hash-bound approval", c_publish: "Execution through the tool gateway", c_jira: "Jira issues · simulated",
  c_slack: "Slack notifications · simulated", c_board: "Track execution", c_timeline: "Timeline & dependencies",
  c_followups: "Follow-ups & reports", d_task: "Progress update → Jira sync", d_ask: "Grounded Q&A with citations",
  d_inject: "Prompt injection detected", e_restricted: "Confidential meetings stay restricted", e_audit: "Audit log & security events",
  e_arabic: "Arabic · right-to-left",
};
const ORDER = Object.keys(TITLES);
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
(async () => {
  const b = await chromium.launch({ executablePath: process.env.PW_CHROMIUM_PATH || undefined });
  const p = await b.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1.5 });
  for (const [i, id] of ORDER.entries()) {
    await p.setContent(`<html><head><style>
      html,body{margin:0;background:transparent;width:1280px;height:720px;font-family:Inter,system-ui,sans-serif}
      .box{position:absolute;left:50%;bottom:26px;transform:translateX(-50%);width:1000px;background:rgba(11,18,32,.88);
        border:1px solid rgba(148,163,184,.28);border-radius:14px;padding:12px 20px 14px;box-shadow:0 12px 40px rgba(0,0,0,.35)}
      .top{display:flex;align-items:center;gap:10px;margin-bottom:5px}
      .n{font-size:12px;font-weight:700;color:#0b1220;background:#5eead4;border-radius:6px;padding:2px 7px}
      .t{font-size:16px;font-weight:700;color:#5eead4}
      .live{margin-left:auto;font-size:11px;font-weight:600;color:#94a3b8;letter-spacing:.02em;display:flex;align-items:center;gap:6px}
      .live i{width:7px;height:7px;border-radius:50%;background:#ef4444;display:inline-block}
      .x{font-size:18px;line-height:1.4;color:#e2e8f0}</style></head><body><div class="box">
      <div class="top"><span class="n">${String(i + 1).padStart(2, "0")}</span><span class="t">${esc(FT ? FT[id] : TITLES[id])}</span>
      <span class="live"><i></i>${FINAL ? "Live app recording · demo mode" : "LIVE APP RECORDING · DEMO MODE: NO LLM, SIMULATED INTEGRATIONS"}</span></div>
      <div class="x">${esc(NARR[id])}</div></div></body></html>`);
    await p.screenshot({ path: path.join(OUT, `${id}.png`), omitBackground: true });
  }
  await b.close(); console.log(`captions: ${ORDER.length}`);
})();
