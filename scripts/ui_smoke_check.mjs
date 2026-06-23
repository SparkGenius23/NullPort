import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const baseUrl = process.env.AAP_UI_SMOKE_URL || "http://127.0.0.1:5173";
const chromiumPath = process.env.AAP_UI_SMOKE_CHROMIUM || "chromium";
const debugPort = await resolveDebugPort();
const screenshotDir = process.env.AAP_UI_SMOKE_SCREENSHOT_DIR || "/tmp";
const manifestPath = process.env.AAP_UI_SMOKE_MANIFEST || path.join(screenshotDir, "aap-ui-smoke-manifest.json");
const minimumScreenshotBytes = 1024;
const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), "aap-ui-smoke-"));
const debugUrl = `http://127.0.0.1:${debugPort}/json`;
const serviceNowQueueFilterKey = "aap.dashboard.serviceNow.queueFilter";
const serviceNowTerminalStatuses = new Set([
  "closed",
  "completed",
  "escalated",
  "parse_failed",
  "cancelled",
  "canceled",
  "duplicate",
  "ignored",
]);

const browser = spawn(
  chromiumPath,
  [
    "--headless=new",
    `--remote-debugging-port=${debugPort}`,
    "--no-sandbox",
    "--disable-gpu",
    `--user-data-dir=${profileDir}`,
    baseUrl,
  ],
  { stdio: ["ignore", "pipe", "pipe"] },
);

let browserOutput = "";
browser.stdout.on("data", (chunk) => {
  browserOutput += chunk.toString();
});
browser.stderr.on("data", (chunk) => {
  browserOutput += chunk.toString();
});

try {
  await waitForDebugPort();
  const result = await runChecks();
  const manifest = writeManifest(result);
  console.log(JSON.stringify({ ...result, manifest: manifest.path }, null, 2));
} finally {
  browser.kill("SIGTERM");
  fs.rmSync(profileDir, { recursive: true, force: true });
}

async function waitForDebugPort() {
  const started = Date.now();
  let lastError = "";
  while (Date.now() - started < 15_000) {
    if (browser.exitCode !== null) {
      throw new Error(`Chromium exited early with code ${browser.exitCode}.\n${browserOutput}`);
    }
    try {
      const response = await fetch(debugUrl);
      if (response.ok) return;
      lastError = `HTTP ${response.status}`;
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
    }
    await sleep(100);
  }
  throw new Error(`Chromium DevTools did not start on ${debugUrl}: ${lastError}\n${browserOutput}`);
}

async function runChecks() {
  const workerStatus = await fetchJson("/api/v1/servicenow/worker/status");
  const serviceNowTickets = await fetchJson("/api/v1/servicenow/tickets");
  const applications = await fetchJson("/api/v1/applications");
  const jobs = await fetchJson("/api/v1/jobs?limit=100");
  const latestTicket = [...serviceNowTickets].sort((a, b) => ticketSequence(b.number) - ticketSequence(a.number))[0] ?? null;
  const latestTrace = latestTicket ? await fetchJson(`/api/v1/flow-traces/by-ticket/${latestTicket.number}`) : null;
  const visibleApplicationIds = new Set(
    applications
      .filter((application) => application.enabled && application.app_key !== "legacy_desktop_app")
      .map((application) => application.id),
  );
  const expectedVisibleJobs = jobs.filter((job) => visibleApplicationIds.has(job.application_id)).length;
  const expectedQueuedJobs = workerStatus.bot_job_queue?.queued ?? 0;
  const expectedIncomingTickets = serviceNowTickets.filter((ticket) => !serviceNowTerminalStatuses.has(ticket.status)).length;
  const parseFailedTicket = serviceNowTickets.find((ticket) => ticket.status === "parse_failed");
  const parseFailedEvents = parseFailedTicket
    ? (await fetchJson(`/api/v1/servicenow/tickets/${parseFailedTicket.id}/events`)).filter((event) => event.event_type !== "synced")
    : [];
  const expectedRepeatedTimelineCount = maxConsecutiveDuplicateEvents(parseFailedEvents);
  const pages = await (await fetch(debugUrl)).json();
  const page = pages.find((item) => item.type === "page");
  if (!page) throw new Error("No Chrome page target found");

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  let nextId = 0;
  const pending = new Map();

  function send(method, params = {}) {
    const id = ++nextId;
    ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  }

  ws.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (!message.id || !pending.has(message.id)) return;
    const callbacks = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) callbacks.reject(new Error(message.error.message));
    else callbacks.resolve(message.result);
  });

  await new Promise((resolve) => ws.addEventListener("open", resolve, { once: true }));
  await send("Page.enable");
  await send("Runtime.enable");
  await setViewport({ width: 1440, height: 1000, mobile: false });

  async function setViewport({ width, height, mobile }) {
    await send("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile,
    });
  }

  async function evaluate(expression, awaitPromise = false) {
    const result = await send("Runtime.evaluate", {
      expression,
      awaitPromise,
      returnByValue: true,
    });
    if (result.exceptionDetails) {
      throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text || "Runtime evaluation failed");
    }
    return result.result.value;
  }

  async function waitForReady() {
    await evaluate(`
      new Promise((resolve, reject) => {
        const started = Date.now();
        const tick = () => {
          const text = document.body?.innerText || "";
          if (document.readyState === "complete" && text.includes("Access Automation Platform")) {
            resolve(true);
            return;
          }
          if (Date.now() - started > 15000) {
            reject(new Error("dashboard did not become ready"));
            return;
          }
          setTimeout(tick, 100);
        };
        tick();
      })
    `, true);
  }

  async function waitForText(text) {
    await evaluate(`
      new Promise((resolve, reject) => {
        const expected = ${JSON.stringify(text)};
        const started = Date.now();
        const tick = () => {
          if ((document.body?.innerText || "").includes(expected)) {
            resolve(true);
            return;
          }
          if (Date.now() - started > 15000) {
            reject(new Error("dashboard text did not appear: " + expected));
            return;
          }
          setTimeout(tick, 100);
        };
        tick();
      })
    `, true);
  }

  async function navigate() {
    await send("Page.navigate", { url: baseUrl });
    await waitForReady();
  }

  async function clickByText(text) {
    await evaluate(`
      new Promise((resolve, reject) => {
        const started = Date.now();
        const tick = () => {
          const elements = Array.from(document.querySelectorAll('button, [role="tab"]'));
          const element = elements.find((item) => (item.textContent || "").trim() === ${JSON.stringify(text)});
          if (element) {
            element.click();
            setTimeout(() => resolve(true), 500);
            return;
          }
          if (Date.now() - started > 8000) {
            reject(new Error("button not found: ${text}"));
            return;
          }
          setTimeout(tick, 100);
        };
        tick();
      })
    `, true);
  }

  async function clickByTextIncludes(text) {
    await evaluate(`
      new Promise((resolve, reject) => {
        const started = Date.now();
        const expected = ${JSON.stringify(text)};
        const tick = () => {
          const elements = Array.from(document.querySelectorAll('button, [role="tab"]'));
          const element = elements.find((item) => (item.textContent || "").includes(expected));
          if (element) {
            element.click();
            setTimeout(() => resolve(true), 500);
            return;
          }
          if (Date.now() - started > 8000) {
            reject(new Error("button containing text not found: " + expected));
            return;
          }
          setTimeout(tick, 100);
        };
        tick();
      })
    `, true);
  }

  async function screenshot(fileName) {
    const image = await send("Page.captureScreenshot", {
      format: "png",
      captureBeyondViewport: true,
    });
    const buffer = Buffer.from(image.data, "base64");
    const metadata = parsePngMetadata(buffer, fileName);
    assert(
      metadata.sizeBytes >= minimumScreenshotBytes,
      `${fileName} should not be an empty or trivial screenshot. Size: ${metadata.sizeBytes} bytes`,
    );
    const outputPath = path.join(screenshotDir, fileName);
    fs.writeFileSync(outputPath, buffer);
    return outputPath;
  }

  async function visibleScrollPanels() {
    return evaluate(`(() => Array.from(document.querySelectorAll('[data-scroll-panel="true"]'))
      .map((element, index) => {
        const style = getComputedStyle(element);
        const rect = element.getBoundingClientRect();
        return {
          label: element.getAttribute("data-testid") || element.closest("[data-slot='card']")?.querySelector("[data-slot='card-title']")?.textContent?.trim() || ("scroll-panel-" + index),
          visible: rect.width > 0 && rect.height > 0 && style.display !== "none" && style.visibility !== "hidden",
          overflowY: style.overflowY || "",
          maxHeight: style.maxHeight || "",
        };
      })
      .filter((panel) => panel.visible))()`);
  }

  await navigate();
  await evaluate("localStorage.clear()");
  await navigate();
  await waitForText(`${serviceNowTickets.length} ServiceNow total`);

  const activeServiceNow = await evaluate(`(() => {
    const scrollState = (selector) => {
      const element = document.querySelector(selector);
      const style = element ? getComputedStyle(element) : null;
      return {
        exists: Boolean(element),
        overflowY: style?.overflowY || "",
        maxHeight: style?.maxHeight || "",
        clientHeight: element?.clientHeight || 0,
        scrollHeight: element?.scrollHeight || 0,
      };
    };
    const rows = Array.from(document.querySelectorAll('[data-testid="servicenow-ticket-row"]')).map((row) => row.innerText);
    return {
      selectedTab: document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() || "",
      body: document.body.innerText,
      rows,
      incomingMetric: document.querySelector('[data-testid="metric-servicenow-incoming"]')?.innerText || "",
      intakeSummary: Array.from(document.querySelectorAll("h3"))
        .find((item) => (item.textContent || "").trim() === "service_now_intake")
        ?.parentElement?.innerText || "",
      queueSummary: document.querySelector('[data-testid="servicenow-queue-summary"]')?.innerText || "",
      statusFilterSummary: document.querySelector('[data-testid="servicenow-status-filters"]')?.innerText || "",
      queueScroll: scrollState('[data-testid="servicenow-queue-scroll"]'),
      queueFilter: JSON.parse(localStorage.getItem(${JSON.stringify(serviceNowQueueFilterKey)}) || "null"),
    };
  })()`);
  const activeServiceNowScreenshot = await screenshot("aap-ui-servicenow-incoming.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "ServiceNow");
  assert(activeServiceNow.selectedTab === "ServiceNow", "ServiceNow should be the default selected tab");
  assert(activeServiceNow.rows.length === expectedIncomingTickets, "Incoming ServiceNow table should render one row per incoming ticket");
  assert(!activeServiceNow.rows.some((row) => /\bclosed\b|\bescalated\b|\bparse_failed\b/.test(row)), "Incoming ServiceNow table should hide closed/escalated/parse_failed rows");
  assert(!activeServiceNow.queueFilter || activeServiceNow.queueFilter.mode === "incoming", "Incoming ServiceNow filter should be the default queue mode");
  assert(new RegExp(`Incoming Tickets\\s+${expectedIncomingTickets}\\b`).test(activeServiceNow.incomingMetric), "Top ServiceNow metric should show incoming ticket count");
  assert(activeServiceNow.incomingMetric.includes(`${serviceNowTickets.length} ServiceNow total`), "Top ServiceNow metric should preserve total ServiceNow context");
  assert(new RegExp(`Bot Queue\\s+${expectedQueuedJobs}\\b`).test(activeServiceNow.body), "Top Bot Queue metric should match backend worker queue status");
  assert(/\bincoming:\s*\d+/.test(activeServiceNow.intakeSummary), "ServiceNow intake summary should foreground incoming count");
  assert(!/\bclosed:\s*\d+/.test(activeServiceNow.intakeSummary), "ServiceNow intake summary should hide terminal closed buckets");
  assert(activeServiceNow.queueSummary.includes("Showing incoming work only."), "ServiceNow queue summary should explain incoming-only mode");
  assert(activeServiceNow.queueSummary.includes("Latest first by ServiceNow created time and incident number."), "ServiceNow queue summary should explain latest-first sorting");
  assert(!/\bclosed\b|\bescalated\b|\bparse_failed\b/.test(activeServiceNow.statusFilterSummary), "Incoming status filters should not list terminal statuses");
  assert(!/Run intake|Run writeback/i.test(activeServiceNow.body), "Dashboard should not expose broad manual intake/writeback controls");
  assert(activeServiceNow.queueScroll.exists, "ServiceNow queue should render in a bounded scroll panel");
  assert(activeServiceNow.queueScroll.overflowY === "auto", "ServiceNow queue scroll panel should own vertical overflow");
  assert(activeServiceNow.queueScroll.maxHeight !== "none", "ServiceNow queue scroll panel should have a maximum height");

  await clickByText("All");
  const allServiceNow = await evaluate(`(() => {
    const rows = Array.from(document.querySelectorAll('[data-testid="servicenow-ticket-row"]')).map((row) => row.innerText);
    const rawDetails = document.querySelector('[data-testid="raw-json-details"]');
    return {
      rows,
      statusFilterSummary: document.querySelector('[data-testid="servicenow-status-filters"]')?.innerText || "",
      queueFilter: JSON.parse(localStorage.getItem(${JSON.stringify(serviceNowQueueFilterKey)}) || "null"),
      rawDetailsExists: Boolean(rawDetails),
      rawDetailsOpen: rawDetails?.hasAttribute("open") || false,
      body: document.body.innerText,
    };
  })()`);
  const allServiceNowScreenshot = await screenshot("aap-ui-servicenow-all.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "ServiceNow All");
  assert(allServiceNow.queueFilter?.mode === "all", "All ServiceNow filter should persist all mode");
  assert(allServiceNow.rows.length === serviceNowTickets.length, "All ServiceNow table should render one row per synced ticket");
  assert(allServiceNow.rows.some((row) => /\bclosed\b|\bescalated\b|\bparse_failed\b/.test(row)), "All ServiceNow table should show terminal statuses");
  assert(/\bclosed\b|\bescalated\b|\bparse_failed\b/.test(allServiceNow.statusFilterSummary), "All status filters should expose terminal statuses");
  assert(allServiceNow.rawDetailsExists, "Ticket trace should keep raw parsed payload available as debug details");
  assert(!allServiceNow.rawDetailsOpen, "Raw parsed payload should be collapsed by default");
  assert(!allServiceNow.body.includes('"requests"'), "Collapsed raw parsed payload should not show JSON in the normal trace view");

  let parseFailedTimelineScreenshot = null;
  let parseFailedTimeline = null;
  if (parseFailedTicket && expectedRepeatedTimelineCount > 1) {
    await clickByTextIncludes("parse_failed");
    await evaluate(`
      new Promise((resolve, reject) => {
        const expected = ${JSON.stringify(parseFailedTicket.number)};
        const started = Date.now();
        const tick = () => {
          const text = document.body?.innerText || "";
          const hasTicket = text.includes(expected);
          const hasRepeat = Boolean(document.querySelector('[data-testid="timeline-repeat-count"]'));
          if (hasTicket && hasRepeat) {
            resolve(true);
            return;
          }
          if (Date.now() - started > 15000) {
            reject(new Error("parse-failed compact timeline did not render"));
            return;
          }
          setTimeout(tick, 100);
        };
        tick();
      })
    `, true);
    parseFailedTimeline = await evaluate(`(() => ({
      rows: Array.from(document.querySelectorAll('[data-testid="timeline-row"]')).map((row) => row.innerText),
      repeatCounts: Array.from(document.querySelectorAll('[data-testid="timeline-repeat-count"]')).map((item) => item.textContent || ""),
    }))()`);
    parseFailedTimelineScreenshot = await screenshot("aap-ui-servicenow-parse-failed-timeline.png");
    assertAllScrollPanelsBounded(await visibleScrollPanels(), "ServiceNow parse-failed trace");
    assert(parseFailedTimeline.rows.length < parseFailedEvents.length, "Repeated parse-failed timeline events should be compacted");
    assert(parseFailedTimeline.repeatCounts.includes(`x${expectedRepeatedTimelineCount}`), "Compacted timeline should expose repeated event count");
  }

  await clickByText("Incoming");
  const activeAgain = await evaluate(`JSON.parse(localStorage.getItem(${JSON.stringify(serviceNowQueueFilterKey)}) || "null")`);
  assert(activeAgain?.mode === "incoming", "Incoming ServiceNow filter should persist incoming mode");

  let flowTraceScreenshot = null;
  if (latestTicket && latestTrace) {
    await clickByText("Flow Trace");
    await waitForText("Request Journey");
    const flowTraceState = await evaluate(`(() => {
      const scrollState = (selector) => {
        const element = document.querySelector(selector);
        const style = element ? getComputedStyle(element) : null;
        return {
          exists: Boolean(element),
          overflowY: style?.overflowY || "",
          maxHeight: style?.maxHeight || "",
          clientHeight: element?.clientHeight || 0,
          scrollHeight: element?.scrollHeight || 0,
        };
      };
      return {
        selectedTab: document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() || "",
        body: document.body.innerText,
        timelineRows: document.querySelectorAll('[data-testid="flow-trace-timeline-row"]').length,
        requestJourneyScroll: scrollState('[data-testid="flow-trace-request-journey-scroll"]'),
        evidenceSummary: document.querySelector('[data-testid="flow-trace-evidence-count"]')?.textContent || "",
        activeLookup: document.querySelector('[data-testid="flow-trace-active-lookup"]')?.textContent || "",
      };
    })()`);
    flowTraceScreenshot = await screenshot("aap-ui-flow-trace.png");
    assertAllScrollPanelsBounded(await visibleScrollPanels(), "Flow Trace");
    assert(flowTraceState.selectedTab === "Flow Trace", "Flow Trace tab should be selected");
    assert(flowTraceState.activeLookup.includes(latestTicket.number), "Flow Trace should default to the latest ticket");
    assert(flowTraceState.body.includes(latestTicket.number), "Flow Trace should render latest ticket number");
    assert(flowTraceState.timelineRows === latestTrace.timeline.length, "Flow Trace should render the backend-owned timeline");
    assert(flowTraceState.requestJourneyScroll.exists, "Flow Trace Request Journey should render in a bounded scroll panel");
    assert(flowTraceState.requestJourneyScroll.overflowY === "auto", "Flow Trace Request Journey should own vertical overflow");
    assert(flowTraceState.requestJourneyScroll.maxHeight !== "none", "Flow Trace Request Journey should have a maximum height");
    assert(flowTraceState.evidenceSummary.includes(`${latestTrace.evidence.length} artifacts`), "Flow Trace should render evidence artifact count");
    assert(flowTraceState.body.includes("Slack & Writeback"), "Flow Trace should render notification/writeback state");
  }

  await clickByText("Queues & Workers");
  const queuesWorkersState = await evaluate(`(() => {
    const scrollState = (selector) => {
      const element = document.querySelector(selector);
      const style = element ? getComputedStyle(element) : null;
      return {
        exists: Boolean(element),
        overflowY: style?.overflowY || "",
        maxHeight: style?.maxHeight || "",
      };
    };
    return {
      selectedTab: document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() || "",
      workerHealthScroll: scrollState('[data-testid="worker-health-scroll"]'),
    };
  })()`);
  const queuesWorkersScreenshot = await screenshot("aap-ui-queues-workers.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "Queues & Workers");
  assert(queuesWorkersState.selectedTab === "Queues & Workers", "Queues & Workers tab should be selected");
  assertBoundedScrollPanel(queuesWorkersState.workerHealthScroll, "Worker Health");

  await clickByText("Slack");
  await navigate();
  await waitForText("Slack Surface");
  const slackState = await evaluate(`(() => ({
    slackAccessRequestsScroll: (() => {
      const element = document.querySelector('[data-testid="slack-access-requests-scroll"]');
      const style = element ? getComputedStyle(element) : null;
      return { exists: Boolean(element), overflowY: style?.overflowY || "", maxHeight: style?.maxHeight || "" };
    })(),
    slackOutboxScroll: (() => {
      const element = document.querySelector('[data-testid="slack-outbox-scroll"]');
      const style = element ? getComputedStyle(element) : null;
      return { exists: Boolean(element), overflowY: style?.overflowY || "", maxHeight: style?.maxHeight || "" };
    })(),
    slackTicketThreadsScroll: (() => {
      const element = document.querySelector('[data-testid="slack-ticket-threads-scroll"]');
      const style = element ? getComputedStyle(element) : null;
      return { exists: Boolean(element), overflowY: style?.overflowY || "", maxHeight: style?.maxHeight || "" };
    })(),
    selectedTab: document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() || "",
    body: document.body.innerText,
    activeTabStorage: localStorage.getItem("aap.dashboard.activeTab"),
  }))()`);
  const slackScreenshot = await screenshot("aap-ui-slack-persisted.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "Slack");
  assert(slackState.selectedTab === "Slack", "Slack tab should persist after reload");
  assert(slackState.activeTabStorage === '"slack"', "Slack active tab should be stored in localStorage");
  assert(!/\bjob_queued\b/.test(slackState.body) || /\bcompleted\b/.test(slackState.body), "Slack requests should not be stuck only at job_queued");
  assertBoundedScrollPanel(slackState.slackAccessRequestsScroll, "Slack Access Requests");
  assertBoundedScrollPanel(slackState.slackOutboxScroll, "Slack Outbox");
  assertBoundedScrollPanel(slackState.slackTicketThreadsScroll, "Slack Ticket Threads");

  await clickByText("Applications");
  const applicationsState = await evaluate(`(() => {
    const element = document.querySelector('[data-testid="applications-scroll"]');
    const style = element ? getComputedStyle(element) : null;
    return {
      body: document.body.innerText,
      applicationsScroll: { exists: Boolean(element), overflowY: style?.overflowY || "", maxHeight: style?.maxHeight || "" },
    };
  })()`);
  const applicationsScreenshot = await screenshot("aap-ui-applications.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "Applications");
  assert(!applicationsState.body.includes("Legacy Desktop App"), "Legacy Desktop App should not appear in active applications");
  assert(applicationsState.body.includes("Payroll Management App"), "Payroll Management App should appear");
  assertBoundedScrollPanel(applicationsState.applicationsScroll, "Applications");

  await clickByText("Jobs");
  const jobsState = await evaluate(`(() => ({
    body: document.body.innerText,
    rows: Array.from(document.querySelectorAll('[data-testid="job-row"]')).map((row) => row.innerText),
    jobsScroll: (() => {
      const element = document.querySelector('[data-testid="jobs-scroll"]');
      const style = element ? getComputedStyle(element) : null;
      return { exists: Boolean(element), overflowY: style?.overflowY || "", maxHeight: style?.maxHeight || "" };
    })(),
  }))()`);
  const jobsScreenshot = await screenshot("aap-ui-jobs.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "Jobs");
  assert(jobsState.rows.length === expectedVisibleJobs, "Jobs table should hide disabled-app jobs");
  assert(!jobsState.body.includes("Finance Auditor"), "Jobs table should not show stale legacy desktop jobs");
  assertBoundedScrollPanel(jobsState.jobsScroll, "Jobs");

  await clickByText("Bots");
  const botsState = await evaluate(`(() => {
    const element = document.querySelector('[data-testid="bots-scroll"]');
    const style = element ? getComputedStyle(element) : null;
    return {
      body: document.body.innerText,
      botsScroll: { exists: Boolean(element), overflowY: style?.overflowY || "", maxHeight: style?.maxHeight || "" },
    };
  })()`);
  const botsScreenshot = await screenshot("aap-ui-bots.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "Bots");
  assert(!botsState.body.includes("mainframe-bot-smoke"), "stale mainframe smoke bots should not appear");
  assert(!botsState.body.includes("win11-qemu-desktop-01"), "old sidecar/agent row should not appear as a bot");
  assertBoundedScrollPanel(botsState.botsScroll, "Bots");

  await setViewport({ width: 390, height: 844, mobile: true });
  await navigate();
  await clickByText("ServiceNow");
  await waitForText("ServiceNow Queue");
  const mobileServiceNowState = await evaluate(`(() => {
    const scrollState = (selector) => {
      const element = document.querySelector(selector);
      const style = element ? getComputedStyle(element) : null;
      return {
        exists: Boolean(element),
        overflowY: style?.overflowY || "",
        maxHeight: style?.maxHeight || "",
      };
    };
    return {
      selectedTab: document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() || "",
      queueScroll: scrollState('[data-testid="servicenow-queue-scroll"]'),
      layout: {
        viewportWidth: window.innerWidth,
        documentWidth: document.documentElement.scrollWidth,
      },
    };
  })()`);
  const mobileServiceNowScreenshot = await screenshot("aap-ui-mobile-servicenow.png");
  assertAllScrollPanelsBounded(await visibleScrollPanels(), "Mobile ServiceNow");
  assert(mobileServiceNowState.selectedTab === "ServiceNow", "Mobile ServiceNow tab should be selected");
  assertBoundedScrollPanel(mobileServiceNowState.queueScroll, "Mobile ServiceNow Queue");
  assertNoDocumentHorizontalOverflow(mobileServiceNowState.layout, "Mobile ServiceNow");

  let mobileFlowTraceScreenshot = null;
  if (latestTicket && latestTrace) {
    await clickByText("Flow Trace");
    await waitForText("Request Journey");
    const mobileFlowTraceState = await evaluate(`(() => {
      const scrollState = (selector) => {
        const element = document.querySelector(selector);
        const style = element ? getComputedStyle(element) : null;
        return {
          exists: Boolean(element),
          overflowY: style?.overflowY || "",
          maxHeight: style?.maxHeight || "",
        };
      };
      return {
        selectedTab: document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() || "",
        timelineRows: document.querySelectorAll('[data-testid="flow-trace-timeline-row"]').length,
        requestJourneyScroll: scrollState('[data-testid="flow-trace-request-journey-scroll"]'),
        layout: {
          viewportWidth: window.innerWidth,
          documentWidth: document.documentElement.scrollWidth,
        },
      };
    })()`);
    mobileFlowTraceScreenshot = await screenshot("aap-ui-mobile-flow-trace.png");
    assertAllScrollPanelsBounded(await visibleScrollPanels(), "Mobile Flow Trace");
    assert(mobileFlowTraceState.selectedTab === "Flow Trace", "Mobile Flow Trace tab should be selected");
    assert(mobileFlowTraceState.timelineRows === latestTrace.timeline.length, "Mobile Flow Trace should render the backend-owned timeline");
    assertBoundedScrollPanel(mobileFlowTraceState.requestJourneyScroll, "Mobile Flow Trace Request Journey");
    assertNoDocumentHorizontalOverflow(mobileFlowTraceState.layout, "Mobile Flow Trace");
  }

  ws.close();
  return {
    ok: true,
    screenshots: {
      incomingServiceNow: activeServiceNowScreenshot,
      allServiceNow: allServiceNowScreenshot,
      parseFailedTimeline: parseFailedTimelineScreenshot,
      flowTrace: flowTraceScreenshot,
      queuesWorkers: queuesWorkersScreenshot,
      slackPersisted: slackScreenshot,
      applications: applicationsScreenshot,
      jobs: jobsScreenshot,
      bots: botsScreenshot,
      mobileServiceNow: mobileServiceNowScreenshot,
      mobileFlowTrace: mobileFlowTraceScreenshot,
    },
    checkedViewports: [
      { name: "desktop", width: 1440, height: 1000, mobile: false },
      { name: "mobile", width: 390, height: 844, mobile: true },
    ],
    checks: [
      "ServiceNow incoming queue filters hide terminal tickets",
      "ServiceNow all queue shows terminal tickets",
      "Repeated ServiceNow timeline events compact",
      "Flow Trace renders the backend-owned request journey",
      "Slack tab selection persists after reload",
      "Applications, jobs, and bots hide stale disabled rows",
      "Every visible scroll panel owns vertical overflow and has a max height",
      "Mobile ServiceNow and Flow Trace do not create document horizontal overflow",
      "Every captured screenshot is a valid PNG with non-zero dimensions",
    ],
    incomingRows: activeServiceNow.rows.length,
    allRows: allServiceNow.rows.length,
    parseFailedTimelineRows: parseFailedTimeline?.rows.length ?? null,
  };
}

function writeManifest(result) {
  const screenshots = Object.fromEntries(
    Object.entries(result.screenshots ?? {}).map(([name, filePath]) => {
      if (!filePath) return [name, null];
      const metadata = parsePngMetadata(fs.readFileSync(filePath), name);
      return [name, { path: filePath, ...metadata }];
    }),
  );
  const manifest = {
    generatedAt: new Date().toISOString(),
    baseUrl,
    ok: result.ok,
    runner: {
      chromiumPath,
      cdpPort: debugPort,
      cdpPortPinned: Boolean(process.env.AAP_UI_SMOKE_CDP_PORT),
    },
    git: gitMetadata(),
    checkedViewports: result.checkedViewports,
    checks: result.checks,
    screenshots,
    summary: {
      incomingRows: result.incomingRows,
      allRows: result.allRows,
      parseFailedTimelineRows: result.parseFailedTimelineRows,
    },
  };
  fs.writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
  return { path: manifestPath, manifest };
}

async function resolveDebugPort() {
  if (process.env.AAP_UI_SMOKE_CDP_PORT) {
    const port = Number(process.env.AAP_UI_SMOKE_CDP_PORT);
    assert(Number.isInteger(port) && port > 0 && port < 65536, "AAP_UI_SMOKE_CDP_PORT must be a valid TCP port");
    return port;
  }
  return findAvailablePort();
}

function findAvailablePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      server.close(() => {
        if (port > 0) resolve(port);
        else reject(new Error("Could not allocate a free Chrome DevTools port"));
      });
    });
  });
}

function gitMetadata() {
  const runGit = (...args) => {
    try {
      return execFileSync("git", args, {
        cwd: process.cwd(),
        encoding: "utf8",
        stdio: ["ignore", "pipe", "ignore"],
      }).trim();
    } catch {
      return "";
    }
  };
  const status = runGit("status", "--short");
  return {
    commit: runGit("rev-parse", "HEAD") || "unknown",
    shortCommit: runGit("rev-parse", "--short", "HEAD") || "unknown",
    branch: runGit("branch", "--show-current") || "unknown",
    dirty: Boolean(status),
  };
}

function parsePngMetadata(buffer, label) {
  const signature = "89504e470d0a1a0a";
  assert(buffer.length >= 24, `${label} is too small to be a PNG screenshot`);
  assert(buffer.subarray(0, 8).toString("hex") === signature, `${label} is not a PNG screenshot`);
  const width = buffer.readUInt32BE(16);
  const height = buffer.readUInt32BE(20);
  assert(width > 0 && height > 0, `${label} should have non-zero PNG dimensions`);
  return { sizeBytes: buffer.length, width, height };
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function assertBoundedScrollPanel(panel, label) {
  assert(panel?.exists, `${label} should render in a bounded scroll panel`);
  assert(panel.overflowY === "auto", `${label} scroll panel should own vertical overflow`);
  assert(panel.maxHeight && panel.maxHeight !== "none", `${label} scroll panel should have a maximum height`);
}

function assertAllScrollPanelsBounded(panels, pageLabel) {
  assert(Array.isArray(panels) && panels.length > 0, `${pageLabel} should render at least one visible scroll panel`);
  for (const panel of panels) {
    assert(
      panel.overflowY === "auto",
      `${pageLabel} scroll panel "${panel.label}" should own vertical overflow; saw ${panel.overflowY || "empty"}`,
    );
    assert(
      panel.maxHeight && panel.maxHeight !== "none",
      `${pageLabel} scroll panel "${panel.label}" should have a maximum height`,
    );
  }
}

function assertNoDocumentHorizontalOverflow(layout, label) {
  const overflow = Number(layout?.documentWidth ?? 0) - Number(layout?.viewportWidth ?? 0);
  assert(overflow <= 1, `${label} should not create document horizontal overflow. Overflow: ${overflow}px`);
}

async function fetchJson(pathName) {
  const response = await fetch(new URL(pathName, baseUrl));
  if (!response.ok) throw new Error(`GET ${pathName} failed with HTTP ${response.status}`);
  return response.json();
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function maxConsecutiveDuplicateEvents(events) {
  let max = 0;
  let current = 0;
  let previousKey = "";
  for (const event of events) {
    const key = `${event.event_type}\n${event.message || ""}`;
    if (key === previousKey) {
      current += 1;
    } else {
      current = 1;
      previousKey = key;
    }
    max = Math.max(max, current);
  }
  return max;
}

function ticketSequence(number) {
  const match = String(number || "").match(/(\d+)$/);
  return match ? Number(match[1]) : 0;
}
