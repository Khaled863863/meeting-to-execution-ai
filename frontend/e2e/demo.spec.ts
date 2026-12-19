import { expect, test, type Browser, type Page } from "@playwright/test";

async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.fill("input[type=email]", email);
  await page.fill("input[type=password]", "demo1234");
  await page.click("button[type=submit]");
  await expect(page.getByTestId("current-user")).toBeVisible();
  return page;
}

test("hackathon demo: meeting → analysis → approval → simulated Jira/Slack → progress → Q&A", async ({ browser }) => {
  const title = `CX Steering e2e ${Date.now()}`;
  // 1. organizer creates a meeting, loads the demo transcript and processes it
  const org = await login(browser, "organizer@nahda.example");
  await org.goto("/meetings");
  await org.getByTestId("new-meeting").click();
  await org.fill("input[name=title]", title);
  await org.selectOption("select[name=department]", { label: "Operations" });
  await org.getByRole("button", { name: "Create meeting" }).click();
  await org.getByTestId("load-demo").click();
  await org.getByTestId("process-meeting").click();
  await expect(org.getByText("paused for human approval")).toBeVisible({ timeout: 30_000 });
  // ideas are separated from decisions, and the analyzer is honestly labelled
  await expect(org.getByTestId("group-decisions")).toContainText("knowledge center");
  await expect(org.getByTestId("group-ideas")).toContainText("video tutorials");
  await expect(org.getByText("deterministic analyzer (no LLM)").first()).toBeVisible();
  await org.getByRole("tab", { name: /Knowledge/ }).click();
  await expect(org.getByTestId("related-project").filter({ hasText: "HCR" })).toBeVisible();
  await expect(org.getByTestId("conflict").first()).toBeVisible();

  // 2. an employee cannot approve anything
  const sara = await login(browser, "sara@nahda.example");
  await sara.goto("/approvals");
  await expect(sara.getByRole("link", { name: "Approvals" })).toHaveCount(0);

  // 3. the Operations manager approves the project, then publication
  const mgr = await login(browser, "layla@nahda.example");
  await mgr.goto("/approvals");
  await mgr.getByTestId("approval-item").filter({ hasText: "approve project" }).first().click();
  await mgr.getByTestId("approve").click();
  await expect(mgr.getByTestId("approval-item").filter({ hasText: "approve project" })).toHaveCount(0);
  await mgr.getByTestId("approval-item").filter({ hasText: "publish tasks" }).first().click();
  await mgr.getByTestId("approve").click();
  await expect(mgr.getByText("Approved and executed.")).toBeVisible({ timeout: 20_000 });

  // 4. simulated Jira issues and Slack messages exist and are labelled simulated
  await mgr.goto("/integrations");
  await mgr.getByRole("tab", { name: "Jira issues" }).click();
  await expect(mgr.getByTestId("jira-issue").filter({ hasText: "knowledge base articles" }).first()).toBeVisible();
  await mgr.getByRole("tab", { name: "Slack messages" }).click();
  await expect(mgr.getByTestId("slack-message").first()).toContainText("simulated");

  // 5. the assignee updates progress; status syncs to the simulated Jira issue
  await sara.goto("/tasks");
  const row = sara.getByTestId("task-row").filter({ hasText: "knowledge base articles" }).first();
  await row.locator("select").selectOption("in_progress");
  await row.getByRole("button", { name: "Save" }).click();
  await expect(row.getByText(/Jira issue .* status synchronized \(simulated\)/)).toBeVisible();

  // 6. grounded Q&A with citations
  await sara.goto("/knowledge");
  await sara.getByTestId("ask-input").fill("Was the help center idea discussed before?");
  await sara.locator("button[type=submit]").click();
  await expect(sara.getByTestId("answer")).toBeVisible();
  await expect(sara.getByTestId("citation").first()).toBeVisible();
});

test("security: admin cannot open a restricted meeting; Arabic switches to RTL", async ({ browser }) => {
  const admin = await login(browser, "admin@nahda.example");
  await admin.goto("/meetings");
  await expect(admin.getByText("Confidential")).toHaveCount(0);
  await admin.getByRole("button", { name: "Language" }).click();
  await expect(admin.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(admin.getByRole("heading", { name: "الاجتماعات" })).toBeVisible();
});
