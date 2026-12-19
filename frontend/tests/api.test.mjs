import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createServer } from "vite";

let api;
let server;
const storage = new Map();

before(async () => {
  server = await createServer({
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    envFile: false,
  });
  ({ api } = await server.ssrLoadModule("/src/services/api.ts"));
  globalThis.window = {
    localStorage: {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value),
    },
    setTimeout: fn => fn(),
  };
});

after(async () => {
  delete globalThis.window;
  delete globalThis.document;
  await server?.close();
});

test("CSV export uses the active workspace and never downloads an error response", async t => {
  storage.set("rosterflow_workspace_id", "reviewer-a");
  const downloads = [];
  globalThis.document = {
    body: { appendChild() {} },
    createElement: () => ({
      click() { downloads.push(this.download); },
      remove() {},
    }),
  };
  const fetch = t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.ok(url.endsWith("/rosters/42/export/csv"));
    assert.equal(options.headers.get("X-Workspace-Id"), "reviewer-a");
    return new Response("Employee Code", { headers: { "Content-Type": "text/csv; charset=utf-8" } });
  });
  await api.downloadCsv(42);
  fetch.mock.mockImplementation(async () => Response.json({ detail: "Missing roster" }, { status: 404 }));
  await assert.rejects(api.downloadCsv(42), /Missing roster/);
  fetch.mock.mockImplementation(async () => new Response("<html>"));
  await assert.rejects(api.downloadCsv(42), /CSV/);
  assert.deepEqual(downloads, ["roster-42.csv"]);
});

test("applying a simulation sends the preview version and surfaces stale changes", async t => {
  storage.set("rosterflow_workspace_id", "reviewer-b");
  const scenario = { scenario_type: "WEEKLY_OFF_CHANGE", params: { employee_id: 9, target_date: "2027-01-10" } };
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(options.headers.get("X-Workspace-Id"), "reviewer-b");
    assert.equal(options.method, "POST");
    if (url.endsWith("/rosters/3/simulate")) return Response.json({ version_id: 12 });
    assert.ok(url.endsWith("/rosters/3/simulate/apply"));
    assert.deepEqual(JSON.parse(options.body), { ...scenario, expected_version_id: 12 });
    return Response.json({ detail: "Roster changed" }, { status: 409 });
  });
  const preview = await api.simulateWhatIf(3, scenario);
  await assert.rejects(api.applyWhatIf(3, { ...scenario, expected_version_id: preview.version_id }), /Roster changed/);
});
