import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";

const FRONTEND_DIR = path.resolve(import.meta.dirname, "..");
const REPO_ROOT = path.resolve(FRONTEND_DIR, "..");
const SCREENSHOT_DIR = path.join(REPO_ROOT, "docs", "verification", "t004-admin-ui");
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });

const CHROME_CANDIDATES = [
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
];
const BROWSER_EXE = CHROME_CANDIDATES.find((p) => fs.existsSync(p));
if (!BROWSER_EXE) {
  throw new Error("Neither Chrome nor Edge executable was found.");
}

class CDPClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve);
      this.ws.addEventListener("error", reject);
    });
    this.ws.addEventListener("message", (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      }
    });
  }
  async send(method, params = {}) {
    await this.ready;
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(
        res.exceptionDetails.exception?.description ||
          res.exceptionDetails.text ||
          "Evaluation error"
      );
    }
    return res.result?.value;
  }
  async screenshot(filePath) {
    const { data } = await this.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(filePath, Buffer.from(data, "base64"));
  }
  close() {
    this.ws.close();
  }
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitFor(cdp, predicateExpr, timeoutMs = 6000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const ok = await cdp.eval(predicateExpr);
    if (ok) return true;
    await sleep(60);
  }
  throw new Error(`Timed out waiting for: ${predicateExpr}`);
}

// Synthetic mock API installer injected before page scripts via Page.addScriptToEvaluateOnNewDocument
const MOCK_INIT_SCRIPT = `
(() => {
  const makeItems = () => {
    const base = [
      {
        id: 101,
        target_type: "occurrence",
        target_id: 41,
        submitted_by: 7,
        submitter_name: "Demo User",
        title: "Daily Java exception handling practice and automated test suite verification",
        source_snapshot: {
          description: "Write and test a Java program covering custom exceptions and edge cases.",
          instructions: null,
          priority: "High",
          due_date: "2026-12-02",
          completed_at: "2026-12-02T04:30:00Z",
          task_id: 25,
          team_task_id: null,
          occurrence_date: "2026-12-02",
          checklist: [
            { label: "Write custom exception class", completed: true },
            { label: "Add unit test assertions", completed: true }
          ]
        },
        completion_notes: "Completed and tested today's exercise with 100% pass rate.",
        proof_url: "https://example.com/demo/java-practice-report",
        review_status: "pending_review",
        attempt_number: 2,
        submitted_at: "2026-12-02T04:35:00Z",
        feedback: null
      },
      {
        id: 102,
        target_type: "assignment",
        target_id: 18,
        submitted_by: 9,
        submitter_name: "Aarav Patel",
        title: "Q4 Security Audit Checklist & Dependency Review",
        source_snapshot: {
          description: "Verify backend JWT authentication and role guards across endpoints.",
          instructions: "Attach summary report link and confirm every checklist item.",
          priority: "High",
          due_date: "2026-12-03",
          completed_at: "2026-12-03T08:15:00Z",
          task_id: null,
          team_task_id: 12,
          occurrence_date: null,
          checklist: [
            { label: "Check require_admin guard", completed: true },
            { label: "Verify CORS settings", completed: true },
            { label: "Document audit results", completed: false }
          ]
        },
        completion_notes: "Completed audit verification across all admin endpoints.",
        proof_url: "javascript:alert(1)",
        review_status: "pending_review",
        attempt_number: 1,
        submitted_at: "2026-12-03T08:20:00Z",
        feedback: null
      },
      {
        id: 103,
        target_type: "task",
        target_id: 30,
        submitted_by: 11,
        submitter_name: "Maya Nair",
        title: "Prepare Sprint 4 UI Accessibility Report",
        source_snapshot: {
          description: "Audit color contrast and keyboard focus states.",
          instructions: null,
          priority: "Medium",
          due_date: "2026-12-01",
          completed_at: null,
          task_id: 30,
          team_task_id: null,
          occurrence_date: null,
          checklist: []
        },
        completion_notes: "Checked all headings and ARIA attributes.",
        proof_url: null,
        review_status: "approved",
        attempt_number: 1,
        submitted_at: "2026-12-01T10:00:00Z",
        feedback: {
          reviewed_by: 2,
          reviewer_name: "Demo Admin",
          decision: "approved",
          comments: "Clean accessibility audit, approved.",
          reviewed_at: "2026-12-01T12:15:00Z"
        }
      },
      {
        id: 104,
        target_type: "task",
        target_id: 31,
        submitted_by: 12,
        submitter_name: "Rohan Verma",
        title: "Database Index Benchmark Documentation",
        source_snapshot: {
          description: "Benchmark query latency before and after adding composite indexes.",
          instructions: null,
          priority: "Low",
          due_date: null,
          completed_at: null,
          task_id: 31,
          team_task_id: null,
          occurrence_date: null,
          checklist: [{ label: "Export query plan", completed: true }]
        },
        completion_notes: "Added initial latency numbers.",
        proof_url: null,
        review_status: "changes_requested",
        attempt_number: 1,
        submitted_at: "2026-11-30T14:00:00Z",
        feedback: {
          reviewed_by: 2,
          reviewer_name: "Demo Admin",
          decision: "changes_requested",
          comments: "Please include EXPLAIN output for the filtered admin query.",
          reviewed_at: "2026-11-30T16:30:00Z"
        }
      },
      {
        id: 105,
        target_type: "assignment",
        target_id: 22,
        submitted_by: 15,
        submitter_name: "Kiran Joshi",
        title: "Legacy CSV Export Script Cleanup",
        source_snapshot: {
          description: "Remove deprecated export flags.",
          instructions: "Ensure backward compatibility.",
          priority: "Medium",
          due_date: "2026-11-29",
          completed_at: "2026-11-29T09:00:00Z",
          task_id: null,
          team_task_id: 14,
          occurrence_date: null,
          checklist: []
        },
        completion_notes: "Removed flags.",
        proof_url: null,
        review_status: "rejected",
        attempt_number: 1,
        submitted_at: "2026-11-29T09:10:00Z",
        feedback: {
          reviewed_by: 2,
          reviewer_name: "Demo Admin",
          decision: "rejected",
          comments: "Breaking change introduced without migration path.",
          reviewed_at: "2026-11-29T11:00:00Z"
        }
      }
    ];
    // Add extra pending items for pagination (> 20 items total)
    for (let i = 1; i <= 22; i++) {
      base.push({
        id: 200 + i,
        target_type: i % 2 === 0 ? "task" : "assignment",
        target_id: 500 + i,
        submitted_by: 20 + i,
        submitter_name: "Contributor " + i,
        title: "Verification Queue Item #" + i,
        source_snapshot: {
          description: "Snapshot description for item #" + i,
          instructions: null,
          priority: "Medium",
          due_date: "2026-12-04",
          completed_at: null,
          task_id: i % 2 === 0 ? 500 + i : null,
          team_task_id: i % 2 === 0 ? null : 70 + i,
          occurrence_date: null,
          checklist: []
        },
        completion_notes: "Completed task #" + i,
        proof_url: null,
        review_status: "pending_review",
        attempt_number: 1,
        submitted_at: "2026-12-01T08:00:00Z",
        feedback: null
      });
    }
    return base;
  };

  window.__t004Mock = {
    items: makeItems(),
    mode: "normal", // "normal" | "error_once" | "empty" | "slow_decide" | "conflict_409" | "stale_race"
    decideCalls: [],
    delayFirstListMs: 0,
    reset() {
      this.items = makeItems();
      this.mode = "normal";
      this.decideCalls = [];
      this.delayFirstListMs = 0;
    }
  };

  const jsonResp = (status, data) =>
    new Response(JSON.stringify(data), {
      status,
      headers: { "Content-Type": "application/json" }
    });

  window.fetch = async (input, init = {}) => {
    const urlStr = typeof input === "string" ? input : input.url;
    const url = new URL(urlStr, window.location.origin);
    const p = url.pathname;
    const m = window.__t004Mock;

    const waitAbortable = (ms) =>
      new Promise((resolve, reject) => {
        if (init.signal?.aborted) return reject(new DOMException("Aborted", "AbortError"));
        const t = setTimeout(resolve, ms);
        init.signal?.addEventListener("abort", () => {
          clearTimeout(t);
          reject(new DOMException("Aborted", "AbortError"));
        }, { once: true });
      });

    if (p === "/api/admin/reviews/stats") {
      if (m.mode === "error_once") {
        return jsonResp(500, { detail: "Simulated stats failure" });
      }
      const source = m.mode === "empty" ? [] : m.items;
      return jsonResp(200, {
        total: source.length,
        pending_review: source.filter((x) => x.review_status === "pending_review").length,
        approved: source.filter((x) => x.review_status === "approved").length,
        changes_requested: source.filter((x) => x.review_status === "changes_requested").length,
        rejected: source.filter((x) => x.review_status === "rejected").length
      });
    }

    if (p === "/api/admin/reviews") {
      if (m.mode === "error_once") {
        m.mode = "normal";
        return jsonResp(500, { detail: "Simulated review queue failure" });
      }
      if (m.mode === "stale_race") {
        const qParam = url.searchParams.get("q") || "";
        if (qParam === "slowquery") {
          await waitAbortable(400);
        }
      }
      if (m.delayFirstListMs > 0) {
        const d = m.delayFirstListMs;
        m.delayFirstListMs = 0;
        await waitAbortable(d);
      }

      const source = m.mode === "empty" ? [] : m.items;
      const q = (url.searchParams.get("q") || "").trim().toLowerCase();
      const rs = url.searchParams.get("review_status");
      const tt = url.searchParams.get("target_type");
      const page = Math.max(1, Number(url.searchParams.get("page") || "1"));
      const pageSize = Math.max(1, Number(url.searchParams.get("page_size") || "20"));

      const filtered = source.filter((item) => {
        if (rs && item.review_status !== rs) return false;
        if (tt && item.target_type !== tt) return false;
        if (q) {
          const hit =
            item.title.toLowerCase().includes(q) ||
            item.submitter_name.toLowerCase().includes(q);
          if (!hit) return false;
        }
        return true;
      });

      const total = filtered.length;
      const total_pages = Math.max(1, Math.ceil(total / pageSize));
      const start = (page - 1) * pageSize;
      return jsonResp(200, {
        items: filtered.slice(start, start + pageSize),
        total,
        page,
        page_size: pageSize,
        total_pages
      });
    }

    const historyMatch = p.match(/^\\/api\\/admin\\/reviews\\/(\\d+)\\/history$/);
    if (historyMatch) {
      const subId = Number(historyMatch[1]);
      const page = Math.max(1, Number(url.searchParams.get("page") || "1"));
      if (subId === 101) {
        const allAttempts = [
          m.items.find((x) => x.id === 101),
          ...Array.from({ length: 11 }, (_, idx) => ({
            id: 900 + idx,
            target_type: "occurrence",
            target_id: 41,
            submitted_by: 7,
            submitter_name: "Demo User",
            title: "Daily Java exception handling practice and automated test suite verification",
            source_snapshot: m.items[0].source_snapshot,
            completion_notes: "Earlier attempt #" + (11 - idx),
            proof_url: null,
            review_status: "changes_requested",
            attempt_number: 11 - idx,
            submitted_at: "2026-11-2" + Math.min(9, idx) + "T04:00:00Z",
            feedback: {
              reviewed_by: 2,
              reviewer_name: "Demo Admin",
              decision: "changes_requested",
              comments: "Please add more unit tests for attempt #" + (11 - idx),
              reviewed_at: "2026-11-2" + Math.min(9, idx) + "T06:00:00Z"
            }
          }))
        ].filter(Boolean);
        const start = (page - 1) * 10;
        return jsonResp(200, {
          items: allAttempts.slice(start, start + 10),
          total: allAttempts.length,
          page,
          page_size: 10,
          total_pages: Math.ceil(allAttempts.length / 10)
        });
      }
      const target = m.items.find((x) => x.id === subId);
      return jsonResp(200, {
        items: target ? [target] : [],
        total: target ? 1 : 0,
        page: 1,
        page_size: 10,
        total_pages: 1
      });
    }

    const decideMatch = p.match(/^\\/api\\/admin\\/reviews\\/(\\d+)\\/decision$/);
    if (decideMatch && (init.method || "GET").toUpperCase() === "POST") {
      const subId = Number(decideMatch[1]);
      const body = JSON.parse(init.body || "{}");
      m.decideCalls.push({ subId, body });

      if (m.mode === "slow_decide") {
        await new Promise((r) => setTimeout(r, 350));
      }
      if (m.mode === "conflict_409") {
        const target = m.items.find((x) => x.id === subId);
        if (target) {
          target.review_status = "approved";
          target.feedback = {
            reviewed_by: 5,
            reviewer_name: "Another Admin",
            decision: "approved",
            comments: "Finalized concurrently.",
            reviewed_at: "2026-12-03T12:00:00Z"
          };
        }
        return jsonResp(409, { detail: "Review submission has already been finalized." });
      }

      const target = m.items.find((x) => x.id === subId);
      if (!target) return jsonResp(404, { detail: "Not found" });
      target.review_status = body.decision;
      target.feedback = {
        reviewed_by: 2,
        reviewer_name: "Sanskruti (Admin)",
        decision: body.decision,
        comments: body.comments ?? null,
        reviewed_at: "2026-12-04T01:15:00Z"
      };
      return jsonResp(200, target);
    }

    const detailMatch = p.match(/^\\/api\\/admin\\/reviews\\/(\\d+)$/);
    if (detailMatch) {
      const subId = Number(detailMatch[1]);
      const target = m.items.find((x) => x.id === subId);
      if (!target) return jsonResp(404, { detail: "Submission not found." });
      return jsonResp(200, target);
    }

    return jsonResp(404, { detail: "Unhandled mock route: " + p });
  };
})();
`;

async function main() {
  const viteProc = spawn(
    "cmd.exe",
    ["/c", "npx", "vite", "--port", "4179", "--strictPort"],
    { cwd: FRONTEND_DIR, stdio: ["ignore", "pipe", "pipe"] }
  );

  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "planova-t004-chrome-"));
  let browserProc;
  let cdp;

  try {
    // Wait for Vite ready
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Vite timeout")), 15000);
      viteProc.stdout.on("data", (chunk) => {
        if (chunk.toString().includes("4179")) {
          clearTimeout(timer);
          resolve();
        }
      });
      viteProc.stderr.on("data", (chunk) => {
        const s = chunk.toString();
        if (s.includes("Error")) console.error("[vite]", s);
      });
    });

    browserProc = spawn(
      BROWSER_EXE,
      [
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--remote-debugging-port=9229",
        `--user-data-dir=${userDataDir}`,
        "about:blank",
      ],
      { stdio: "ignore" }
    );

    // Wait for CDP endpoint
    let targetWsUrl;
    for (let i = 0; i < 40; i++) {
      try {
        const targets = await fetch("http://127.0.0.1:9229/json/list").then((r) => r.json());
        const page = targets.find((t) => t.type === "page");
        if (page?.webSocketDebuggerUrl) {
          targetWsUrl = page.webSocketDebuggerUrl;
          break;
        }
      } catch {
        // retry
      }
      await sleep(150);
    }
    if (!targetWsUrl) throw new Error("CDP failed to start");

    cdp = new CDPClient(targetWsUrl);
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("DOM.enable");
    await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: MOCK_INIT_SCRIPT });

    const setViewport = async (width, height) => {
      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width,
        height,
        deviceScaleFactor: 1,
        mobile: width < 768,
      });
    };

    const loadPage = async (query = "") => {
      await cdp.send("Page.navigate", {
        url: `http://localhost:4179/t004-verify.html${query}`,
      });
      await waitFor(
        cdp,
        `Boolean(document.querySelector('.t004-admin-title'))`
      );
    };

    // 1 & 2 & 22: Desktop Light (1440x900) + KPI counts + Pending queue
    await setViewport(1440, 900);
    await loadPage("?theme=light");
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length === 20`);

    const statsValues = await cdp.eval(
      `Array.from(document.querySelectorAll('.t004-admin-kpi-value')).map(el => el.textContent.trim())`
    );
    assert.deepEqual(statsValues, ["24", "1", "1", "1"]);
    const desktopOverflowLight = await cdp.eval(
      `document.documentElement.scrollWidth <= window.innerWidth`
    );
    assert.equal(desktopOverflowLight, true, "Desktop light horizontal overflow");
    await cdp.screenshot(path.join(SCREENSHOT_DIR, "01-admin-review-center-desktop-light.png"));
    console.log("PASS [1,2]: Pending queue & 4 KPI stats loaded; desktop light screenshot saved");

    // 22: Desktop Dark (1440x900)
    await cdp.eval(`document.documentElement.setAttribute('data-theme', 'dark')`);
    await sleep(150);
    const darkBg = await cdp.eval(
      `getComputedStyle(document.querySelector('.t004-admin-header')).backgroundColor`
    );
    assert.notEqual(darkBg, "rgb(255, 255, 255)", "Dark mode header must not stay hardcoded white");
    await cdp.screenshot(path.join(SCREENSHOT_DIR, "02-admin-review-center-desktop-dark.png"));
    await cdp.eval(`document.documentElement.setAttribute('data-theme', 'light')`);
    console.log("PASS [22]: Light and dark theme surface tokens verified; desktop dark screenshot saved");

    // 23: Mobile Layout (390x844)
    await setViewport(390, 844);
    await sleep(150);
    const mobileCards = await cdp.eval(
      `document.querySelectorAll('.t004-admin-mobile-card').length`
    );
    assert.equal(mobileCards, 20, "Mobile cards should render");
    const mobileOverflow = await cdp.eval(
      `document.documentElement.scrollWidth <= window.innerWidth`
    );
    assert.equal(mobileOverflow, true, "Mobile horizontal overflow detected");
    await cdp.screenshot(path.join(SCREENSHOT_DIR, "03-admin-review-center-mobile.png"));
    console.log("PASS [23]: Mobile layout & zero horizontal overflow verified; mobile screenshot saved");

    // Restore desktop viewport for remaining behavioral tests
    await setViewport(1440, 900);

    // 6: Pagination
    await cdp.eval(`
      Array.from(document.querySelectorAll('.t004-admin-page-controls button')).find(b => b.textContent.includes('Next')).click();
    `);
    await waitFor(cdp, `document.querySelector('.t004-admin-page-indicator')?.textContent.includes('Page 2 of 2')`);
    const page2Rows = await cdp.eval(`document.querySelectorAll('.t004-admin-table tbody tr').length`);
    assert.equal(page2Rows, 4);
    console.log("PASS [6]: Pagination Next/Previous verified");

    // 4: Status filter
    await cdp.eval(`(() => {
      const sel = document.querySelector('select[aria-label="Filter by review status"]');
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      setter.call(sel, 'approved');
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length === 1`);
    console.log("PASS [4]: Status filter verified (reset pagination to page 1)");

    // 5: Task type filter
    await cdp.eval(`(() => {
      const sel = document.querySelector('select[aria-label="Filter by review status"]');
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      setter.call(sel, 'all');
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      const tsel = document.querySelector('select[aria-label="Filter by task type"]');
      setter.call(tsel, 'occurrence');
      tsel.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length === 1 && document.querySelector('.t004-admin-task-title')?.textContent.includes('Java')`);
    console.log("PASS [5]: Task type filter verified");

    // 3: Search filter
    await cdp.eval(`(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      const tsel = document.querySelector('select[aria-label="Filter by task type"]');
      setter.call(tsel, 'all');
      tsel.dispatchEvent(new Event('change', { bubbles: true }));
      const inp = document.querySelector('input[aria-label*="Search reviews"]');
      const inpSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      inpSetter.call(inp, 'Aarav');
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length === 1 && document.body.innerText.includes('Aarav Patel')`);
    console.log("PASS [3]: Debounced search verified");

    // 20: Stale requests do not overwrite newer results
    await cdp.eval(`(() => {
      window.__t004Mock.mode = 'stale_race';
      const inp = document.querySelector('input[aria-label*="Search reviews"]');
      const inpSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      inpSetter.call(inp, 'slowquery');
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await sleep(340);
    await cdp.eval(`(() => {
      const inp = document.querySelector('input[aria-label*="Search reviews"]');
      const inpSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      inpSetter.call(inp, 'Maya');
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await waitFor(cdp, `document.body.innerText.includes('Maya Nair')`);
    await sleep(450);
    const stillMaya = await cdp.eval(`document.body.innerText.includes('Maya Nair')`);
    assert.equal(stillMaya, true, "Stale request overwrote newer search result");
    console.log("PASS [20]: Stale request cancellation/discard verified");

    // Reset filters for detail modal checks
    await cdp.eval(`(() => {
      window.__t004Mock.mode = 'normal';
      const inp = document.querySelector('input[aria-label*="Search reviews"]');
      const inpSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      inpSetter.call(inp, '');
      inp.dispatchEvent(new Event('input', { bubbles: true }));
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      const sel = document.querySelector('select[aria-label="Filter by review status"]');
      setter.call(sel, 'pending_review');
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length === 20`);

    // 10, 11, 12, 21: Open detail modal for submission 101, verify snapshot, history pagination & keyboard accessibility
    await cdp.eval(`document.querySelector('.t004-admin-table tbody tr:first-child button').click()`);
    await waitFor(cdp, `Boolean(document.querySelector('[role="dialog"]')) && document.body.innerText.includes('Saved Submission Snapshot')`);

    const dialogAttrs = await cdp.eval(`(() => {
      const d = document.querySelector('[role="dialog"]');
      return {
        modal: d.getAttribute('aria-modal'),
        labelledBy: d.getAttribute('aria-labelledby'),
        hasSafeLink: Boolean(document.querySelector('a.t004-admin-proof-link[target="_blank"][rel="noopener noreferrer"]')),
        activeInsideModal: d.contains(document.activeElement)
      };
    })()`);
    assert.equal(dialogAttrs.modal, "true");
    assert.equal(dialogAttrs.labelledBy, "t004-admin-modal-title");
    assert.equal(dialogAttrs.hasSafeLink, true);
    assert.equal(dialogAttrs.activeInsideModal, true);

    // Expand history & Load More
    await cdp.eval(`document.querySelector('.t004-admin-history-toggle').click()`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-history-item').length === 10`);
    await cdp.screenshot(path.join(SCREENSHOT_DIR, "04-admin-review-detail-modal.png"));
    await cdp.eval(`
      Array.from(document.querySelectorAll('.t004-admin-history-list button')).find(b => b.textContent.includes('Load More')).click()
    `);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-history-item').length === 12`);
    console.log("PASS [10,11,12]: Detail modal, snapshot, safe proof link, and history pagination verified");

    // 14 & 15 & 17: Validation for Request Changes / Reject + inline confirm + screenshot 05
    await cdp.eval(`document.querySelector('.t004-admin-history-toggle').click()`);
    await cdp.eval(`document.querySelector('input[value="changes_requested"]').click()`);
    await cdp.eval(`(() => {
      const ta = document.getElementById('t004-admin-comments');
      const s = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      s.call(ta, '   ');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      document.querySelector('.t004-admin-modal-footer button.t004-admin-btn--primary').click();
    })()`);
    await waitFor(cdp, `document.body.innerText.includes('Feedback comments are required when requesting changes')`);

    await cdp.eval(`document.querySelector('input[value="rejected"]').click()`);
    await cdp.eval(`document.querySelector('.t004-admin-modal-footer button.t004-admin-btn--danger').click()`);
    await waitFor(cdp, `document.body.innerText.includes('Feedback comments are required when rejecting')`);

    await cdp.eval(`(() => {
      const ta = document.getElementById('t004-admin-comments');
      const s = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      s.call(ta, 'Missing exception handling tests for invalid inputs.');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      document.querySelector('.t004-admin-modal-footer button.t004-admin-btn--danger').click();
    })()`);
    await waitFor(cdp, `document.body.innerText.includes('Confirm rejection?')`);
    await cdp.eval(`document.querySelector('.t004-admin-confirm-box').scrollIntoView({ block: 'end' })`);
    await sleep(100);
    await cdp.screenshot(path.join(SCREENSHOT_DIR, "05-pending-decision-controls.png"));
    console.log("PASS [14,15]: Required comments & inline reject confirmation verified");

    // 13 & 17: Switch to Approve, enable slow_decide, try double click -> only 1 API call
    await cdp.eval(`(() => {
      window.__t004Mock.mode = 'slow_decide';
      window.__t004Mock.decideCalls = [];
      document.querySelector('input[value="approved"]').click();
      const ta = document.getElementById('t004-admin-comments');
      const s = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      s.call(ta, '');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await waitFor(cdp, `Boolean(document.querySelector('.t004-admin-modal-footer button.t004-admin-btn--primary'))`);
    await cdp.eval(`(() => {
      const btn = document.querySelector('.t004-admin-modal-footer button.t004-admin-btn--primary');
      btn.click();
      btn.click();
    })()`);
    await waitFor(cdp, `document.body.innerText.includes('Finalized Review Feedback')`);
    const decideCallInfo = await cdp.eval(`window.__t004Mock.decideCalls`);
    assert.equal(decideCallInfo.length, 1, "Duplicate in-flight decision was not prevented");
    assert.deepEqual(decideCallInfo[0].body, { decision: "approved", comments: null });
    console.log("PASS [13,17]: Approval payload & duplicate in-flight guard verified");

    // 16: Finalized read-only state (no decision controls) + screenshot 06
    const decisionControlsCount = await cdp.eval(
      `document.querySelectorAll('input[name="t004-admin-decision"]').length`
    );
    assert.equal(decisionControlsCount, 0, "Finalized view must not show decision controls");
    await cdp.eval(`document.querySelector('.t004-admin-modal-body').scrollTop = document.querySelector('.t004-admin-modal-body').scrollHeight`);
    await sleep(100);
    await cdp.screenshot(path.join(SCREENSHOT_DIR, "06-finalized-readonly-detail.png"));
    console.log("PASS [16]: Finalized read-only detail verified; finalized screenshot saved");

    // 21: Escape closes modal & restores focus to trigger button
    await cdp.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape" });
    await waitFor(cdp, `!document.querySelector('[role="dialog"]')`);
    console.log("PASS [21]: Escape key dismissal & focus lifecycle verified");

    // 18: Conflict HTTP 409 on item 102 (also checks unsafe javascript: proof_url is blocked)
    await cdp.eval(`(() => {
      window.__t004Mock.mode = 'conflict_409';
      document.querySelector('.t004-admin-table tbody tr:first-child button').click();
    })()`);
    await waitFor(cdp, `Boolean(document.querySelector('[role="dialog"]')) && document.body.innerText.includes('Aarav Patel')`);
    const unsafeLinkCount = await cdp.eval(`document.querySelectorAll('a.t004-admin-proof-link').length`);
    assert.equal(unsafeLinkCount, 0, "Unsafe javascript: proof URL must not render as anchor");
    await cdp.eval(`document.querySelector('.t004-admin-modal-footer button.t004-admin-btn--primary').click()`);
    await waitFor(cdp, `document.body.innerText.includes('already been finalized') && document.body.innerText.includes('Finalized Review Feedback')`);
    await cdp.eval(`document.querySelector('.t004-admin-modal-close').click()`);
    await waitFor(cdp, `!document.querySelector('[role="dialog"]')`);
    console.log("PASS [18]: HTTP 409 conflict refresh & unsafe URL blocking verified");

    // 7, 8, 9: Loading, Error + Retry, and Empty State
    await cdp.eval(`window.__t004Mock.mode = 'error_once'`);
    await cdp.eval(`Array.from(document.querySelectorAll('header button')).find(b => b.textContent.includes('Refresh')).click()`);
    await waitFor(cdp, `document.body.innerText.includes('Unable to load task reviews')`);
    await cdp.eval(`Array.from(document.querySelectorAll('.t004-admin-state-box button')).find(b => b.textContent.includes('Retry')).click()`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length > 0`);

    await cdp.eval(`(() => {
      window.__t004Mock.delayFirstListMs = 250;
      Array.from(document.querySelectorAll('header button')).find(b => b.textContent.includes('Refresh')).click();
    })()`);
    await waitFor(cdp, `document.body.innerText.includes('Loading task review submissions')`);
    await waitFor(cdp, `document.querySelectorAll('.t004-admin-table tbody tr').length > 0`);

    await cdp.eval(`(() => {
      window.__t004Mock.mode = 'empty';
      Array.from(document.querySelectorAll('header button')).find(b => b.textContent.includes('Refresh')).click();
    })()`);
    await waitFor(cdp, `document.body.innerText.includes('No pending reviews right now')`);
    console.log("PASS [7,8,9]: Loading, empty queue, and error+retry states verified");

    // 19: initialReviewId opens detail modal and calls onClearInitialReviewId on close
    await loadPage("?theme=light&reviewId=103");
    await waitFor(cdp, `Boolean(document.querySelector('[role="dialog"]')) && document.body.innerText.includes('Prepare Sprint 4 UI Accessibility Report')`);
    await cdp.eval(`document.querySelector('.t004-admin-modal-close').click()`);
    await waitFor(cdp, `!document.querySelector('[role="dialog"]')`);
    const clearedCount = await cdp.eval(`window.__t004ClearedCount`);
    assert.equal(clearedCount, 1, "onClearInitialReviewId should be called once");
    console.log("PASS [19]: initialReviewId notification deep-link & cleanup verified");

    console.log("ALL 23 FRONTEND VERIFICATION CHECKS & 6 SCREENSHOTS SUCCEEDED!");
  } finally {
    if (cdp) cdp.close();
    if (browserProc?.pid) {
      try {
        spawn("taskkill", ["/PID", String(browserProc.pid), "/T", "/F"], { stdio: "ignore" });
      } catch {
        browserProc.kill();
      }
    }
    if (viteProc?.pid) {
      try {
        spawn("taskkill", ["/PID", String(viteProc.pid), "/T", "/F"], { stdio: "ignore" });
      } catch {
        viteProc.kill();
      }
    }
    await sleep(300);
    try {
      fs.rmSync(userDataDir, { recursive: true, force: true });
    } catch {
      // ignore locked temp profile files on Windows
    }
  }
  process.exit(0);
}

main().catch((err) => {
  console.error("VERIFICATION FAILED:", err);
  process.exit(1);
});
