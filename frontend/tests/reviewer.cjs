// Run only against the disposable Compose stack documented in docs/qa.md.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const url = "http://127.0.0.1:18301";
const workspace = "qa-" + Date.now();

async function run(browser) {
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
  page.setDefaultTimeout(30000);
  // A scenario may be started while sandbox data is still being cloned.
  const headers = { "X-Workspace-Id": workspace + "-race" };
  const responses = await Promise.all([
    ...["holidays", "absences", "rosters"].map(path => page.request.get(url + "/api/" + path, {headers})),
    page.request.post(url + "/api/demo/scenarios/single_resource_leave", {headers}),
  ]);
  assert.ok(responses.every(r => r.ok()));
  const initialized = await page.request.get(url + "/api/rosters", {headers});
  const created = await initialized.json();
  assert.equal(created.length, 1);
  assert.ok(created[0].summary_metrics.error_count > 0);
  console.log("Concurrent startup and scenario passed");
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(id => { if (!localStorage.getItem("rosterflow_workspace_id")) localStorage.setItem("rosterflow_workspace_id", id); }, workspace);
  const see = text => page.getByText(text).first().waitFor();
  const shot = name => process.env.QA_SHOTS && page.screenshot({path: process.env.QA_SHOTS + "/" + name + ".png"});
  const button = name => page.getByRole("button", { name, exact: true });
  const get = async path => {
    const r = await page.request.get(url + "/api/rosters" + path, {headers: {"X-Workspace-Id": workspace}});
    assert.equal(r.status(), 200);
    return r.json();
  };
  await page.goto(url);
  await see(/Process-days:/);
  const [roster] = await get("?month=2027-01");
  const base = "/" + roster.id;
  const {metrics, rows} = await get(base + "/coverage-analysis");
  const cells = rows.flatMap(row => row.daily).filter(c => c.required > 0);
  assert.equal(cells.length, metrics.required_process_days);
  assert.equal(cells.filter(c => c.actual >= c.required).length, metrics.covered_process_days);
  assert.equal(cells.reduce((a,c) => a + Math.min(c.required,c.actual),0), metrics.covered_slots);
  assert.equal(metrics.missing_slots, 0);
  await see(metrics.covered_slots + " / " + metrics.total_required_slots + " staffing slots");
  console.log("Dashboard", metrics, roster.summary_metrics.warning_count);
  const entries = (await get(base)).entries;
  const backupCounts = entries.map(e => e.allocations.filter(a => a.allocation_source === "BACKUP").length);
  await see(backupCounts.filter(Boolean).length + " backup shifts across " +
    backupCounts.reduce((sum, count) => sum + count, 0) + " process assignments");
  await shot("dashboard");
  await page.goto(url + "/conflicts");
  await page.locator("select").filter({has:page.locator('option[value="ERROR"]')}).selectOption("ERROR");
  await see("No findings match these filters. Other findings remain open.");
  await page.locator("#global-month").fill("2027-02");
  await see("No roster generated for 2027-02 yet.");
  assert.equal(await page.getByText("Zero Open Conflicts").count(), 0);
  await page.locator('a[href="/"]').first().click();
  await see("No validation results available.");
  await page.locator('a[href="/coverage"]').first().click();
  await see("No roster generated for 2027-02 yet.");
  await page.goto(url + "/planner");
  await see("What-If Simulator");
  for (const view of ["Pod-Wise","Brand-Wise","Process-Wise","Employee-Wise","Company-Wide"]) {
    await page.getByText(view,{exact:true}).first().click();
    await page.locator(view === "Employee-Wise" ? "div.grid.grid-cols-2 > *" : "table tbody tr").first().waitFor();
  }
  await page.getByPlaceholder("Filter employee...").fill("Ananya");
  await see(/Ananya Sharma/);
  await button("What-If Simulator").click();
  const before = await get(base);
  const response = page.waitForResponse(r => r.url().endsWith("/simulate"));
  await button("Run Impact Simulation").click();
  const sim = await (await response).json();
  await see(/After repair vs original/);
  assert.deepEqual(await get(base), before);
  console.log("Simulation", sim.before.coverage_percentage, sim.after.coverage_percentage, sim.repaired_preview.coverage_percentage);
  await shot("simulation");
  await page.keyboard.press("Escape");
  await button("What-If Simulator").click();
  assert.equal(await page.getByText(/After repair vs original/).count(), 0);
  await page.goto(url);
  await see(/Process-days:/);
  await page.getByText(/2. Single-Resource Leave/).locator("../..").getByRole("button").click();
  await see(/Coverage gaps flagged/);
  await page.goto(url + "/conflicts");
  const filter = page.locator("select").filter({has: page.locator('option[value="ERROR"]')});
  await filter.selectOption("ERROR");
  const items = page.locator("div.cursor-pointer").filter({hasText: /COVERAGE_GAP|UNDERSTAFFED_PROCESS/});
  await items.first().click();
  await see(/Ranked Backup Candidates/);
  await button("Apply").first().waitFor();
  await filter.selectOption("WARNING");
  await see(/Select any conflict/);
  assert.equal(await button("Apply").count(),0);
  await shot("warnings");
  await filter.selectOption("ERROR");
  let release, started;
  const delay = new Promise(r => { release = r; });
  const pending = new Promise(r => { started = r; });
  let first = true;
  await page.route("**/explain", async route => {
    const old = first;
    first = false;
    if (old) { started(); await delay; }
    await route.fulfill({json:{source:"test",summary:old ? "obsolete result" : "latest result"}});
  });
  await items.first().click();
  await pending;
  await items.nth(1).click();
  await see("latest result");
  release();
  await page.waitForLoadState("networkidle");
  assert.equal(await page.getByText("obsolete result").count(),0);
  await see("latest result");
  const applied = page.waitForResponse(r => r.url().endsWith("/backups/apply"));
  await button("Apply").first().click();
  assert.equal((await applied).status(),200);
  await see(/Select any conflict/);
  await see(/Backup assigned and roster revalidated successfully/);
  await page.goto(url + "/coverage");
  await page.getByText("Show gaps only").click();
  await page.locator("table tbody tr").first().waitFor();
  await shot("gaps");
  const pods = page.locator("select").filter({has: page.locator('option[value="ALL"]')});
  await pods.first().selectOption({index:1});
  await pods.first().selectOption({index:0});
  await page.goto(url + "/planner");
  await button("Publish").waitFor();
  assert.ok(await button("Publish").isDisabled());
  const download = page.waitForEvent("download");
  await button("CSV").click();
  assert.match((await download).suggestedFilename(), /csv$/);
  await page.goto(url + "/conflicts");
  await button("Auto-Repair Open Gaps").click();
  await see(/Partial repair adjusted/);
  // A manual backup locks the full shift. Depending on the seed, that
  // employee may also be the only candidate for the other two processes.
  let remaining = (await get(base)).summary_metrics.error_count;
  while (remaining) {
    await items.first().click();
    await button("Apply").first().click();
    await see(/Backup assigned and roster revalidated successfully/);
    await page.waitForLoadState("networkidle");
    const count = (await get(base)).summary_metrics.error_count;
    assert.ok(count < remaining, "Manual resolution must reduce the open error count");
    remaining = count;
  }
  await page.goto(url + "/planner");
  await button("Validate").click();
  await see(/Validation complete/);
  await button("Publish").click();
  await button("Create Draft Revision").click();
  await see(/Created editable draft/);
  await page.locator("#global-month").fill("2027-02");
  await see(/No roster generated/);
  await page.reload();
  await see(/Ananya Sharma/);
  const selector = page.locator("select").filter({has:page.locator('option[value="sandbox"]')});
  await selector.selectOption("default");
  await page.waitForFunction(() => localStorage.getItem("rosterflow_workspace_id") === "default");
  await page.waitForLoadState("networkidle");
  await selector.selectOption("sandbox");
  await page.waitForFunction(id => localStorage.getItem("rosterflow_workspace_id") === id, workspace);
  await page.waitForLoadState("networkidle");
  for (const route of ["employees","brands","pods","leaves","history"]) {
    await page.goto(url + "/" + route);
    await page.locator("h1").first().waitFor();
    await page.waitForLoadState("networkidle");
    console.log(route, await page.locator("h1").first().innerText());
  }
  await page.setViewportSize({width:390,height:844});
  for (const route of ["","planner","coverage","conflicts","employees","brands","pods","leaves","history"]) {
    await page.goto(url + "/" + route);
    await page.locator("h1").first().waitFor();
    await page.waitForLoadState("networkidle");
    const width = await page.locator("body").evaluate(body => body.scrollWidth);
    assert.ok(width <= 390, route + " overflows to " + width);
  }
  console.log("Mobile width passed on all nine routes");
  assert.deepEqual(errors, []);
  console.log("PASS",workspace);
}
(async () => {
  const browser = await chromium.launch({channel:"chrome"});
  try { await run(browser); } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode=1;});
