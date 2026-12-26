// End-to-end test of the PACKAGED app (not the dev servers). Plain Playwright, no test runner, so it can run from
// any folder with the repository hidden. Usage: node e2e-package.cjs <phase> <outdir>
//   phase "workflow": full user workflow on notes the analyzer has never seen; writes state.json
//   phase "invalid":  invalid input handling
//   phase "check":    verify meetings named in state.json exist / do not exist (persistence, restore)
//   phase "add":      create one more meeting (used to prove restore removes post-backup data)
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = process.env.M2E_URL || "http://127.0.0.1:47611";
const [, , phase, outDir = "."] = process.argv;
const statePath = path.join(outDir, "state.json");
const shots = path.join(outDir, "screens");
fs.mkdirSync(shots, { recursive: true });
const results = [];
const step = async (name, fn) => {
  const t0 = Date.now();
  try {
    await fn();
    results.push({ name, ok: true, ms: Date.now() - t0 });
    console.log(`  PASS  ${name}`);
  } catch (e) {
    results.push({ name, ok: false, error: String(e.message || e).split("\n")[0] });
    console.log(`  FAIL  ${name}: ${String(e.message || e).split("\n").slice(0, 3).join(" | ")}`);
    throw e;
  }
};
const expectVisible = async (loc, timeout = 15000) => loc.first().waitFor({ state: "visible", timeout });

const NOTES = `[00:00:10] Layla Mansour (Operations): Welcome everyone. Today we review the cold-chain delivery delays in the northern region.
[00:00:40] Omar Khalil (Operations): The temperature sensors lose their connection for about ten minutes every night.
[00:01:20] Layla Mansour (Operations): We decided to replace the sensor gateways in the Tripoli warehouse before the end of the month.
[00:01:55] Rana Saleh (Operations): I will prepare a customer notification template for delayed deliveries by next Thursday.
[00:02:30] Hiba Darwish (Technology): I will set up an alert dashboard for sensor outages within two weeks.
[00:03:05] Khaled Rahim (Finance): Maybe we could also test a second sensor vendor next quarter.
[00:03:40] Layla Mansour (Operations): We agreed that drivers must log every temperature exception in the app.
[00:04:10] Rana Saleh (Operations): Who will contact the insurance company about the spoiled shipments? That is still open.`;

const DOC = `Cold-chain incident note (fictional)
The Tripoli warehouse recorded 14 temperature excursions in November.
Sensor gateway model GX-2 is out of support since 2025 and should be replaced.
Customers in the northern region asked for proactive delay notifications.`;

async function login(browser, email, password = "demo1234") {
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(BASE + "/login");
  await page.fill("input[type=email]", email);
  await page.fill("input[type=password]", password);
  await page.click("button[type=submit]");
  await expectVisible(page.getByTestId("current-user"));
  return page;
}

async function workflow(browser) {
  const title = `Cold-chain review ${Date.now()}`;
  let org, mgr, assignee, meetingUrl, projectUrl;

  await step("first launch: sign-in page loads", async () => {
    const p = await (await browser.newContext()).newPage();
    await p.goto(BASE + "/login");
    await expectVisible(p.locator("input[type=email]"));
    await p.screenshot({ path: path.join(shots, "01-login.png") });
  });
  await step("sign in as meeting organizer", async () => { org = await login(browser, "organizer@nahda.example"); });
  await step("create a meeting", async () => {
    await org.goto(BASE + "/meetings");
    await org.getByTestId("new-meeting").click();
    await org.fill("input[name=title]", title);
    await org.selectOption("select[name=department]", { label: "Operations" });
    await org.getByRole("button", { name: "Create meeting" }).click();
    await org.waitForURL(/\/meetings\/\d+/);
    await expectVisible(org.getByRole("tab", { name: /Paste transcript/ }));
    meetingUrl = org.url();
  });
  await step("paste meeting notes (never seen by the analyzer)", async () => {
    await org.getByRole("tab", { name: /Paste transcript/ }).click();
    await org.locator("textarea").first().fill(NOTES);
    await org.getByRole("button", { name: "Save transcript" }).click();
    await expectVisible(org.getByText(/Saved transcript with \d+ segments/));
  });
  await step("upload a document (.txt)", async () => {
    const f = path.join(outDir, "incident-note.txt");
    fs.writeFileSync(f, DOC);
    await org.getByRole("tab", { name: /Upload file/ }).click();
    await org.getByTestId("file-input").setInputFiles(f);
    await org.getByRole("button", { name: "Upload" }).click();
    await expectVisible(org.getByText(/Uploaded: \d+ segments extracted/));
  });
  await step("analyze: summary, decisions, actions, ideas, open questions", async () => {
    await org.getByTestId("process-meeting").click();
    await expectVisible(org.getByText("paused for human approval"), 60000);
    await expectVisible(org.getByTestId("summary"));
    const dec = await org.getByTestId("group-decisions").innerText();
    if (!/sensor gateways|temperature exception/i.test(dec)) throw new Error("decisions missing expected text: " + dec.slice(0, 200));
    const body = await org.locator("main").innerText();
    for (const s of ["customer notification template", "alert dashboard", "second sensor vendor", "insurance company"]) {
      if (!body.toLowerCase().includes(s)) throw new Error(`outcome not found: ${s}`);
    }
    await expectVisible(org.getByText("deterministic analyzer (no LLM)"));
    await org.screenshot({ path: path.join(shots, "02-analysis.png"), fullPage: true });
  });
  await step("review: edit and accept an extracted item", async () => {
    const row = org.getByTestId("group-decisions").locator("div.rounded-md").filter({ hasText: "drivers must log" }).first();
    await row.getByTitle("Edit").click();
    await row.locator("textarea").fill("Drivers must log every temperature exception in the app, the same day.");
    await row.getByRole("button", { name: "Save" }).click();
    await expectVisible(org.getByText("the same day."));
    const row2 = org.getByTestId("group-decisions").locator("div.rounded-md").filter({ hasText: "the same day." }).first();
    await row2.getByRole("button", { name: "Accept" }).click();
    await expectVisible(row2.getByText(/accepted/i));
  });
  await step("project and tasks generated from the meeting", async () => {
    await org.getByRole("button", { name: /Open project/ }).click();
    await org.waitForURL(/\/projects\/\d+/);
    projectUrl = org.url();
    await expectVisible(org.getByTestId("column-not_started"));
    const n = await org.getByTestId("column-not_started").locator("button").count();
    if (n < 2) throw new Error(`expected >=2 tasks, got ${n}`);
    await org.screenshot({ path: path.join(shots, "03-project.png"), fullPage: true });
  });
  await step("edit a draft task (title + priority)", async () => {
    await org.getByTestId("column-not_started").locator("button").filter({ hasText: /alert dashboard/i }).first().click();
    await org.getByTestId("edit-title").fill("Set up an alert dashboard for sensor outages (night shift)");
    await org.getByTestId("edit-priority").selectOption("high");
    await org.getByTestId("save-draft").click();
    await expectVisible(org.getByText("Draft updated; a new approval request was created."));
    await org.keyboard.press("Escape");
  });

  await step("manager approves the project", async () => {
    mgr = await login(browser, "layla@nahda.example");
    await mgr.goto(BASE + "/approvals");
    await mgr.getByTestId("approval-item").filter({ hasText: /approve project/i }).first().click();
    await mgr.getByTestId("approve").click();
    await mgr.waitForTimeout(1000);
  });
  await step("manager edits an assignment, then approves publication", async () => {
    await mgr.goto(BASE + "/approvals");
    await mgr.getByTestId("approval-item").filter({ hasText: /publish tasks/i }).first().click();
    const sel = mgr.locator("tr").filter({ hasText: /night shift/i }).locator("select[aria-label=Assignee]");
    await sel.waitFor();
    const sara = await sel.locator("option", { hasText: "Sara Haddad" }).getAttribute("value");
    await sel.selectOption(sara);
    await expectVisible(mgr.getByText(/assignment changed — new approval required/));
    await mgr.goto(BASE + "/approvals");
    await mgr.getByTestId("approval-item").filter({ hasText: /publish tasks/i }).first().click();
    const v = await mgr.locator("tr").filter({ hasText: /night shift/i }).locator("select[aria-label=Assignee]").inputValue();
    if (v !== sara) throw new Error("new assignee not kept in the superseding approval");
    await mgr.getByTestId("approve").click();
    await expectVisible(mgr.getByText("Approved and executed."), 30000);
  });
  await step("simulated Jira issues and Slack messages created, labelled simulated", async () => {
    await mgr.goto(BASE + "/integrations");
    await mgr.getByRole("tab", { name: "Jira issues" }).click();
    await expectVisible(mgr.getByTestId("jira-issue").filter({ hasText: /night shift/i }));
    await mgr.getByRole("tab", { name: "Slack messages" }).click();
    const m = await mgr.getByTestId("slack-message").first().innerText();
    if (!/simulated/i.test(m)) throw new Error("slack message not labelled simulated");
    await mgr.screenshot({ path: path.join(shots, "04-integrations.png"), fullPage: true });
  });
  await step("simulated HR directory (team) loads", async () => {
    await mgr.goto(BASE + "/team");
    await expectVisible(mgr.getByTestId("employee-card"));
  });
  await step("assignee updates task status (synced to simulated Jira)", async () => {
    assignee = await login(browser, "sara@nahda.example");
    await assignee.goto(BASE + "/tasks");
    const row = assignee.getByTestId("task-row").filter({ hasText: /night shift/i }).first();
    await row.locator("select").selectOption("in_progress");
    await row.getByRole("button", { name: "Save" }).click();
    await expectVisible(row.getByText(/Jira issue .* status synchronized \(simulated\)/));
  });
  await step("manager requests a reassignment of an approved task", async () => {
    await mgr.goto(projectUrl);
    await mgr.getByRole("tab", { name: "Table" }).click().catch(() => {});
    await mgr.getByText(/night shift/i).first().click();
    const sel = mgr.getByTestId("reassign-select");
    await sel.waitFor();
    const v = await sel.locator("option", { hasText: "Omar Khalil" }).getAttribute("value");
    await sel.selectOption(v);
    await mgr.getByTestId("reassign-request").click();
    await expectVisible(mgr.getByText("Change request submitted for approval."));
    await mgr.keyboard.press("Escape");
  });
  await step("the responsible department head approves the reassignment", async () => {
    // the task belongs to the Technology department, so its head decides (department scope, enforced by the backend)
    const tech = await login(browser, "yousef@nahda.example");
    await tech.goto(BASE + "/approvals");
    await tech.getByTestId("approval-item").filter({ hasText: /Assign .* Omar Khalil/ }).first().click();
    await tech.getByTestId("approve").click();
    await expectVisible(tech.getByText("Approved and executed."), 30000);
    const omar = await login(browser, "omar@nahda.example");
    await omar.goto(BASE + "/tasks");
    await expectVisible(omar.getByTestId("task-row").filter({ hasText: /night shift/i }));
  });
  await step("follow-ups scheduled and a progress report generated", async () => {
    await mgr.goto(projectUrl);
    await mgr.getByRole("tab", { name: /Reports & follow-ups/ }).click();
    await expectVisible(mgr.getByText(/next /).first());
    await mgr.getByRole("button", { name: /Generate report/ }).click();
    await mgr.waitForTimeout(1500);
    await mgr.screenshot({ path: path.join(shots, "05-followups.png"), fullPage: true });
  });
  await step("search previous meetings", async () => {
    await org.goto(BASE + "/meetings");
    await org.getByPlaceholder("Search meetings").fill("Cold-chain");
    await expectVisible(org.getByText(title));
  });
  await step("knowledge retrieval answers with citations", async () => {
    await assignee.goto(BASE + "/knowledge");
    await assignee.getByTestId("ask-input").fill("What did we decide about the sensor gateways?");
    await assignee.locator("button[type=submit]").click();
    await expectVisible(assignee.getByTestId("answer"), 30000);
    await expectVisible(assignee.getByTestId("citation"));
    await assignee.screenshot({ path: path.join(shots, "06-knowledge.png"), fullPage: true });
  });
  await step("Arabic interface switches to right-to-left", async () => {
    await mgr.goto(BASE + "/meetings");
    await mgr.getByRole("button", { name: "Language" }).click();
    await mgr.waitForFunction(() => document.documentElement.dir === "rtl");
    await mgr.getByRole("button", { name: /Language|اللغة/ }).click();
  });
  fs.writeFileSync(statePath, JSON.stringify({ title, meetingUrl, projectUrl }, null, 2));
}

async function invalid(browser) {
  await step("wrong password is rejected", async () => {
    const p = await (await browser.newContext()).newPage();
    await p.goto(BASE + "/login");
    await p.fill("input[type=email]", "organizer@nahda.example");
    await p.fill("input[type=password]", "wrong-password");
    await p.click("button[type=submit]");
    await expectVisible(p.getByText(/invalid|incorrect|failed/i));
  });
  const org = await login(browser, "organizer@nahda.example");
  await step("empty / too-short notes cannot be saved", async () => {
    await org.goto(BASE + "/meetings");
    await org.getByTestId("new-meeting").click();
    await org.fill("input[name=title]", `Invalid input check ${Date.now()}`);
    await org.getByRole("button", { name: "Create meeting" }).click();
    await org.waitForURL(/\/meetings\/\d+/);
    await org.getByRole("tab", { name: /Paste transcript/ }).click();
    await org.locator("textarea").first().fill("hi");
    if (await org.getByRole("button", { name: "Save transcript" }).isEnabled()) throw new Error("save enabled for 2 characters");
  });
  await step("an executable disguised as a document is rejected", async () => {
    const f = path.join(outDir, "notes.pdf");
    fs.writeFileSync(f, Buffer.concat([Buffer.from("MZ\x90\x00\x03\x00\x00\x00"), Buffer.alloc(200)]));
    await org.getByRole("tab", { name: /Upload file/ }).click();
    await org.getByTestId("file-input").setInputFiles(f);
    await org.getByRole("button", { name: "Upload" }).click();
    await expectVisible(org.locator("[role=alert], .text-danger").filter({ hasText: /./ }));
    const txt = await org.locator("main").innerText();
    if (/Uploaded: \d+ segments/.test(txt)) throw new Error("fake PDF was accepted");
  });
  await step("a meeting with no content cannot be analyzed (no Process button)", async () => {
    if (await org.getByTestId("process-meeting").count()) throw new Error("process button shown for an empty meeting");
  });
  await step("an employee cannot see the approvals area", async () => {
    const sara = await login(browser, "sara@nahda.example");
    await sara.goto(BASE + "/approvals");
    if (await sara.getByRole("link", { name: "Approvals" }).count()) throw new Error("approvals link visible to employee");
  });
}

async function check(browser, mode) {
  const st = JSON.parse(fs.readFileSync(statePath, "utf8"));
  const org = await login(browser, "organizer@nahda.example");
  await org.goto(BASE + "/meetings");
  await org.waitForTimeout(1500);
  const body = await org.locator("main").innerText();
  const want = { [st.title]: true };
  if (st.extraTitle) want[st.extraTitle] = mode !== "restored";
  for (const [t, present] of Object.entries(want)) {
    await step(`${mode}: meeting "${t}" ${present ? "present" : "absent"}`, async () => {
      if (body.includes(t) !== present) throw new Error(`expected ${present ? "present" : "absent"}`);
    });
  }
  if (mode !== "restored") {
    await step(`${mode}: task status kept`, async () => {
      const omar = await login(browser, "omar@nahda.example");
      await omar.goto(BASE + "/tasks");
      const row = omar.getByTestId("task-row").filter({ hasText: /night shift/i }).first();
      const v = await row.locator("select").inputValue();
      if (v !== "in_progress") throw new Error(`status is ${v}`);
    });
  }
}

async function add(browser) {
  const st = JSON.parse(fs.readFileSync(statePath, "utf8"));
  const org = await login(browser, "organizer@nahda.example");
  st.extraTitle = `After-backup meeting ${Date.now()}`;
  await step("create a meeting after the backup", async () => {
    await org.goto(BASE + "/meetings");
    await org.getByTestId("new-meeting").click();
    await org.fill("input[name=title]", st.extraTitle);
    await org.getByRole("button", { name: "Create meeting" }).click();
    await org.waitForURL(/\/meetings\/\d+/);
    await expectVisible(org.getByRole("tab", { name: /Paste transcript/ }));
  });
  fs.writeFileSync(statePath, JSON.stringify(st, null, 2));
}

(async () => {
  const browser = await chromium.launch(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {});
  let code = 0;
  try {
    if (phase === "workflow") await workflow(browser);
    else if (phase === "invalid") await invalid(browser);
    else if (phase === "add") await add(browser);
    else if (phase.startsWith("check")) await check(browser, phase.split(":")[1] || "persisted");
    else throw new Error("unknown phase " + phase);
  } catch {
    code = 1;
  } finally {
    await browser.close();
    fs.appendFileSync(path.join(outDir, "results.jsonl"), results.map((r) => JSON.stringify({ phase, ...r })).join("\n") + "\n");
  }
  process.exit(code);
})();
