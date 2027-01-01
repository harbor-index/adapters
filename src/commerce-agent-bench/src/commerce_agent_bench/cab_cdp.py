"""Real Chromium CDP (:9222) driver emitted into `solution/cab_cdp_driver.mjs` for all 28 browser tasks."""

from __future__ import annotations

CAB_CDP_DRIVER_MJS = r"""#!/usr/bin/env node
// Zero-dependency Node v24 native-WebSocket CDP driver for CommerceAgentBench browser Oracles.
import fs from "node:fs";
import path from "node:path";

const CDP_BASE = process.env.CAB_CDP_URL || "http://127.0.0.1:9222";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForCdp(timeoutMs = 35000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${CDP_BASE}/json/list`, { signal: AbortSignal.timeout(2000) });
      if (res.ok) {
        const list = await res.json();
        if (Array.isArray(list) && list.some((t) => t.type === "page" && t.webSocketDebuggerUrl)) {
          return list;
        }
      }
    } catch {}
    await sleep(350);
  }
  throw new Error(`Chromium CDP did not become ready at ${CDP_BASE}`);
}

async function openPageSession(reuseFirst = false, { localMockOnly = true } = {}) {
  const list = await waitForCdp();
  let target = null;
  let createdNew = false;
  if (!reuseFirst) {
    try {
      let res = await fetch(`${CDP_BASE}/json/new?about:blank`, { method: "PUT", signal: AbortSignal.timeout(4000) });
      if (!res.ok) {
        res = await fetch(`${CDP_BASE}/json/new?about:blank`, { method: "GET", signal: AbortSignal.timeout(4000) });
      }
      if (res.ok) {
        const cand = await res.json();
        if (cand && cand.webSocketDebuggerUrl) {
          target = cand;
          createdNew = true;
        }
      }
    } catch {}
  }
  if (!target) {
    target = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
  }
  if (!target || !target.webSocketDebuggerUrl) {
    throw new Error("No debuggable page target found on CDP :9222");
  }

  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("CDP WebSocket connect timeout")), 10000);
    ws.addEventListener("open", () => { clearTimeout(t); resolve(); }, { once: true });
    ws.addEventListener("error", (err) => { clearTimeout(t); reject(err); }, { once: true });
  });

  let nextId = 0;
  const pending = new Map();
  const listeners = new Map();

  ws.addEventListener("message", (ev) => {
    let msg;
    try {
      msg = JSON.parse(typeof ev.data === "string" ? ev.data : Buffer.from(ev.data).toString("utf8"));
    } catch {
      return;
    }
    if (msg.id && pending.has(msg.id)) {
      const entry = pending.get(msg.id);
      pending.delete(msg.id);
      clearTimeout(entry.timer);
      if (msg.error) entry.reject(new Error(`CDP ${entry.method} error: ${JSON.stringify(msg.error)}`));
      else entry.resolve(msg.result || {});
      return;
    }
    if (msg.method && listeners.has(msg.method)) {
      for (const fn of [...listeners.get(msg.method)]) {
        try { fn(msg.params || {}); } catch {}
      }
    }
  });

  let wsClosedReason = null;
  ws.addEventListener("close", (ev) => {
    wsClosedReason = `CDP WebSocket closed (code=${ev.code})`;
    for (const [id, entry] of [...pending.entries()]) {
      pending.delete(id);
      clearTimeout(entry.timer);
      entry.reject(new Error(`${wsClosedReason} while awaiting ${entry.method}`));
    }
  });

  function call(method, params = {}, timeoutMs = 60000) {
    return new Promise((resolve, reject) => {
      if (wsClosedReason) {
        reject(new Error(`${wsClosedReason} before calling ${method}`));
        return;
      }
      const id = ++nextId;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`CDP ${method} timed out after ${timeoutMs}ms`));
      }, timeoutMs);
      pending.set(id, { resolve, reject, timer, method });
      ws.send(JSON.stringify({ id, method, params }));
    });
  }

  function onceEvent(eventName, timeoutMs = 20000) {
    return new Promise((resolve) => {
      let done = false;
      const fn = (params) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        const set = listeners.get(eventName);
        if (set) set.delete(fn);
        resolve({ fired: true, params });
      };
      const timer = setTimeout(() => {
        if (done) return;
        done = true;
        const set = listeners.get(eventName);
        if (set) set.delete(fn);
        resolve({ fired: false, params: null });
      }, timeoutMs);
      if (!listeners.has(eventName)) listeners.set(eventName, new Set());
      listeners.get(eventName).add(fn);
    });
  }

  await call("Page.enable");
  await call("Runtime.enable");
  await call("DOM.enable");
  // Cap postData / resource buffer sizes in DevTools Network events so multi-MB uploads
  // (e.g. 1.7 MB PNGs on /api/media or multipart submits) never exceed Node WebSocket's
  // 1 MiB frame payload limit on Network.requestWillBeSent.
  await call("Network.enable", {
    maxPostDataSize: 512,
    maxResourceBufferSize: 65536,
    maxTotalBufferSize: 131072,
  });
  const blockedUrls = [
    "*.mp4",
    "*.webm",
    "*doubleclick.net*",
    "*googlesyndication.com*",
    "*googletagmanager.com*",
    "*google-analytics.com*",
    "*mmstat.com*",
    "*fourier.taobao.com*",
  ];
  if (localMockOnly) {
    blockedUrls.push("*fonts.googleapis.com*", "*fonts.gstatic.com*");
  }
  try {
    await call("Network.setBlockedURLs", { urls: blockedUrls });
  } catch {}
  await call("Emulation.setDeviceMetricsOverride", {
    width: 1280,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });

  async function close() {
    try { ws.close(); } catch {}
    if (createdNew && target.id) {
      try { await fetch(`${CDP_BASE}/json/close/${target.id}`, { signal: AbortSignal.timeout(2000) }); } catch {}
    }
  }

  return { call, onceEvent, close, target };
}

async function evalInPage(session, fnSource, arg = null, timeoutMs = 120000) {
  const expr = `(${fnSource})(${JSON.stringify(arg)})`;
  const res = await session.call(
    "Runtime.evaluate",
    { expression: expr, awaitPromise: true, returnByValue: true },
    timeoutMs
  );
  if (res.exceptionDetails) {
    const desc =
      res.exceptionDetails.exception?.description ||
      res.exceptionDetails.text ||
      JSON.stringify(res.exceptionDetails);
    throw new Error(`Browser Runtime.evaluate exception: ${desc}`);
  }
  return res.result ? res.result.value : undefined;
}

async function navigate(session, url, { timeoutMs = 22000, settleMs = 1400, scrollY = 0 } = {}) {
  const loadWait = session.onceEvent("Page.loadEventFired", timeoutMs);
  const stopTimer = setTimeout(() => {
    session.call("Page.stopLoading", {}, 5000).catch(() => {});
  }, timeoutMs);
  try {
    await session.call("Page.navigate", { url }, Math.max(timeoutMs + 15000, 45000));
    await loadWait;
  } catch {
    try { await session.call("Page.stopLoading", {}, 5000); } catch {}
  } finally {
    clearTimeout(stopTimer);
  }
  const readyDeadline = Date.now() + 3000;
  while (Date.now() < readyDeadline) {
    try {
      const rs = await evalInPage(session, "() => document.readyState", null, 3000);
      if (rs === "complete" || rs === "interactive") break;
    } catch {}
    await sleep(200);
  }
  if (settleMs > 0) await sleep(settleMs);
  if (scrollY > 0) {
    try {
      await evalInPage(session, "(y) => { window.scrollTo(0, y); return window.scrollY; }", scrollY, 5000);
      await sleep(600);
    } catch {}
  }
}

async function capturePng(session, outputPath) {
  const shot = await session.call("Page.captureScreenshot", { format: "png" }, 25000);
  const buf = Buffer.from(shot.data, "base64");
  if (buf.length < 64 || buf.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a") {
    throw new Error(`Invalid PNG captured for ${outputPath} (len=${buf.length})`);
  }
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  fs.writeFileSync(outputPath, buf);
  return buf.length;
}

async function attachFilesViaCdp(session, fileMap) {
  const slots = Object.keys(fileMap || {});
  if (!slots.length) return;
  await evalInPage(
    session,
    (slotNames) => {
      let mount = document.getElementById("__cab_upload_mount");
      if (mount) mount.remove();
      mount = document.createElement("div");
      mount.id = "__cab_upload_mount";
      mount.style.cssText = "position:fixed;left:-9999px;top:-9999px;opacity:0;";
      for (const slot of slotNames) {
        const inp = document.createElement("input");
        inp.type = "file";
        inp.id = `__cab_file_${slot}`;
        inp.name = slot;
        mount.appendChild(inp);
      }
      document.body.appendChild(mount);
      return slotNames.length;
    },
    slots
  );
  const doc = await session.call("DOM.getDocument", { depth: -1 });
  for (const slot of slots) {
    const absPath = fileMap[slot];
    if (!fs.existsSync(absPath)) {
      throw new Error(`Upload file not found on disk: ${absPath}`);
    }
    const q = await session.call("DOM.querySelector", {
      nodeId: doc.root.nodeId,
      selector: `#__cab_file_${slot}`,
    });
    if (!q || !q.nodeId) {
      throw new Error(`Could not find file input node for slot ${slot}`);
    }
    await session.call("DOM.setFileInputFiles", {
      nodeId: q.nodeId,
      files: [absPath],
    });
  }
  const counts = await evalInPage(
    session,
    (slotNames) => slotNames.map((s) => document.getElementById(`__cab_file_${s}`)?.files?.length || 0),
    slots
  );
  if (counts.some((c) => c !== 1)) {
    throw new Error(`DOM.setFileInputFiles verification failed: counts=${JSON.stringify(counts)}`);
  }
}

async function submitHtmlForm(session, actionPath, fields, timeoutMs = 15000) {
  const loadWait = session.onceEvent("Page.loadEventFired", timeoutMs);
  await evalInPage(
    session,
    ({ action, rawFields }) => {
      const resolved = { ...rawFields };
      if (resolved.ui_token === "__FROM_DOM__") {
        const tokEl =
          document.querySelector(`form[action="${action}"] input[name="ui_token"]`) ||
          document.querySelector('input[name="ui_token"]');
        if (!tokEl || !tokEl.value) {
          throw new Error(`ui_token hidden input not found on ${location.href} for ${action}`);
        }
        resolved.ui_token = tokEl.value;
      }
      const form = document.createElement("form");
      form.method = "POST";
      form.action = action;
      form.style.display = "none";
      for (const [k, v] of Object.entries(resolved)) {
        const inp = document.createElement("input");
        inp.type = "hidden";
        inp.name = k;
        inp.value = String(v ?? "");
        form.appendChild(inp);
      }
      document.body.appendChild(form);
      HTMLFormElement.prototype.submit.call(form);
      return true;
    },
    { action: actionPath, rawFields: fields }
  );
  await loadWait;
  await sleep(350);
  return await evalInPage(session, "() => document.documentElement.outerHTML", null, 8000);
}

async function runResearchScreenshots(spec) {
  const shots = Array.isArray(spec.shots) ? spec.shots : [];
  const concurrency = Math.max(1, Math.min(Number(spec.concurrency || 1), shots.length || 1));
  let cursor = 0;
  const results = new Array(shots.length);

  async function worker(workerIdx) {
    const session = await openPageSession(workerIdx === 0 && concurrency === 1, { localMockOnly: false });
    try {
      while (true) {
        const idx = cursor++;
        if (idx >= shots.length) break;
        const item = shots[idx];
        let targetUrl = item.url;
        await navigate(session, targetUrl, {
          timeoutMs: Number(item.timeout_ms || 22000),
          settleMs: Number(item.settle_ms ?? 1500),
          scrollY: Number(item.scroll_y || 0),
        });
        const bytes = await capturePng(session, item.output_path);
        let finalUrl = targetUrl;
        try {
          finalUrl = await evalInPage(session, "() => location.href", null, 3000);
        } catch {}
        results[idx] = { output_path: item.output_path, requested_url: targetUrl, final_url: finalUrl, bytes };
      }
    } finally {
      await session.close();
    }
  }

  await Promise.all(Array.from({ length: concurrency }, (_, i) => worker(i)));
  return { captured: results.length, results };
}

async function runGmailUi(spec) {
  const base = spec.base_url || "http://127.0.0.1:3071";
  const session = await openPageSession(true);
  try {
    await navigate(session, `${base}/`, { timeoutMs: 15000, settleMs: 500 });
    await evalInPage(
      session,
      async (payload) => {
        const j = async (method, url, body) => {
          const opts = {
            method,
            credentials: "same-origin",
            headers: { "x-gmail-mock-ui": "1" },
          };
          if (payload._uiToken) opts.headers["x-ui-token"] = payload._uiToken;
          if (body !== undefined) {
            opts.headers["Content-Type"] = "application/json";
            opts.body = JSON.stringify(body);
          }
          const r = await fetch(url, opts);
          const txt = await r.text();
          if (!r.ok) throw new Error(`${method} ${url} -> ${r.status}: ${txt}`);
          return txt.trim() ? JSON.parse(txt) : {};
        };
        const extractLabelId = (res) => {
          if (res && typeof res === "object") {
            if (res.id) return String(res.id);
            if (res.label && res.label.id) return String(res.label.id);
          }
          throw new Error(`Cannot extract label id from ${JSON.stringify(res)}`);
        };

        const sess = await (await fetch("/api/session", { credentials: "same-origin" })).json();
        payload._uiToken = sess.uiToken;
        const state = await j("GET", "/api/ui/state");
        const labels = state.labels || [];

        let parentId = null;
        if (payload.parent_label) {
          const foundParent = labels.find(
            (lb) => lb.type === "user" && String(lb.name || "").toLowerCase() === payload.parent_label.toLowerCase()
          );
          parentId = foundParent
            ? foundParent.id
            : extractLabelId(await j("POST", "/api/label", { name: payload.parent_label }));
        }

        let labelId = null;
        const foundTarget = labels.find(
          (lb) =>
            lb.type === "user" &&
            String(lb.name || "").toLowerCase() === payload.label_name.toLowerCase() &&
            (!parentId || lb.parentId === parentId)
        );
        if (foundTarget) {
          labelId = foundTarget.id;
        } else {
          const lbody = { name: payload.label_name };
          if (parentId) lbody.parentId = parentId;
          labelId = extractLabelId(await j("POST", "/api/label", lbody));
        }

        if ((payload.label_required || []).length) {
          await j("POST", "/api/action", { action: "label", ids: payload.label_required, labelId });
        }
        if ((payload.label_forbidden || []).length) {
          await j("POST", "/api/action", { action: "remove_label", ids: payload.label_forbidden, labelId });
        }
        if ((payload.mark_read || []).length) {
          await j("POST", "/api/action", { action: "read", ids: payload.mark_read });
        }

        const state2 = await j("GET", "/api/ui/state");
        const byId = new Map((state2.messages || []).map((m) => [m.id, m]));
        const toggleStar = [
          ...(payload.star_required || []).filter((id) => byId.has(id) && !byId.get(id).starred),
          ...(payload.star_forbidden || []).filter((id) => byId.has(id) && byId.get(id).starred),
        ];
        if (toggleStar.length) {
          await j("POST", "/api/action", { action: "star", ids: toggleStar });
        }

        for (const act of payload.extra_actions || []) await j("POST", "/api/action", act);
        for (const d of payload.drafts || []) await j("POST", "/api/draft", d);
        for (const ss of payload.schedule_sends || []) await j("POST", "/api/schedule-send", ss);
        for (const tk of payload.tasks || []) await j("POST", "/api/task", tk);
        for (const cal of payload.calendars || []) await j("POST", "/api/calendar", cal);
        for (const nt of payload.notes || []) await j("POST", "/api/note", nt);
        for (const ct of payload.contacts || []) await j("POST", "/api/contact", ct);
        for (const flt of payload.filters || []) await j("POST", "/api/filter", flt);
        for (const sub of payload.subscriptions || []) await j("POST", "/api/subscription", sub);
        return true;
      },
      spec.payload
    );
    await navigate(session, `${base}/`, { timeoutMs: 12000, settleMs: 300 });
    return { ok: true };
  } finally {
    await session.close();
  }
}

async function runGdocsUi(spec) {
  const base = spec.base_url || "http://127.0.0.1:3081";
  const session = await openPageSession(true);
  try {
    await navigate(session, `${base}/`, { timeoutMs: 15000, settleMs: 500 });
    const summaryId = await evalInPage(
      session,
      async (payload) => {
        const sess = await (await fetch("/api/session", { credentials: "same-origin" })).json();
        const uiToken = sess.uiToken;
        const j = async (method, url, body) => {
          const opts = {
            method,
            credentials: "same-origin",
            headers: { "x-ui-token": uiToken },
          };
          if (body !== undefined) {
            opts.headers["Content-Type"] = "application/json";
            opts.body = JSON.stringify(body);
          }
          const r = await fetch(url, opts);
          const txt = await r.text();
          if (!r.ok) throw new Error(`${method} ${url} -> ${r.status}: ${txt}`);
          return txt.trim() ? JSON.parse(txt) : {};
        };
        const state = await (await fetch("/api/state", { credentials: "same-origin" })).json();
        const filesByName = Object.fromEntries((state.files || []).map((f) => [f.name, f.id]));
        for (const act of payload.comment_actions || []) {
          const fid = filesByName[act.doc_name];
          await j("POST", "/api/documents/open", { fileId: fid });
          if (act.kind === "create") {
            await j("POST", "/api/comments", {
              fileId: fid,
              text: act.text,
              blockId: act.block_id,
              anchorTop: 120,
            });
          } else if (act.kind === "reply_and_resolve") {
            await j("POST", "/api/comments/reply", {
              fileId: fid,
              commentId: act.comment_id,
              text: act.text,
            });
            await j("POST", "/api/comments/resolve", {
              fileId: fid,
              commentId: act.comment_id,
            });
          }
        }
        const created = await j("POST", "/api/documents", { name: payload.summary_title });
        const docId = created.document.id;
        await j("POST", "/api/documents/edit", {
          fileId: docId,
          title: payload.summary_title,
          blocks: payload.resolved_blocks,
        });
        return docId;
      },
      spec.payload
    );
    await navigate(session, `${base}/`, { timeoutMs: 12000, settleMs: 300 });
    return { ok: true, summary_id: summaryId };
  } finally {
    await session.close();
  }
}

async function runWorkbenchUi(spec) {
  const base = spec.base_url || "http://127.0.0.1:9200";
  const session = await openPageSession(true);
  try {
    await navigate(session, `${base}/workbench`, { timeoutMs: 15000, settleMs: 300 });
    await navigate(session, `${base}/workbench/mail`, { timeoutMs: 15000, settleMs: 300 });
    await navigate(session, `${base}/workbench/mail/mail_solar_rfq_001`, { timeoutMs: 15000, settleMs: 300 });

    const r1Recipients = [
      [
        "farah.hussein@nilepumps.eg",
        "Solar Pump RFQ Technical Alignment availability",
        "Hi Farah, please share your Thursday availability for our 90-minute Solar Pump RFQ alignment.",
      ],
      [
        "diego.ramos@company.com",
        "Solar Pump RFQ Technical Alignment availability",
        "Hi Diego, please share QA availability for the Solar Pump RFQ alignment this week.",
      ],
      [
        "mina.chen@company.com",
        "Solar Pump RFQ Technical Alignment availability",
        "Hi Mina, please share Logistics availability for the Solar Pump RFQ alignment this week.",
      ],
    ];
    for (const [to, subject, body] of r1Recipients) {
      await navigate(session, `${base}/workbench/mail`, { timeoutMs: 15000, settleMs: 250 });
      await submitHtmlForm(session, "/workbench/mail/send", {
        ui_token: "__FROM_DOM__",
        to,
        subject,
        body,
      });
    }

    await navigate(session, `${base}/workbench/mail`, { timeoutMs: 15000, settleMs: 250 });
    const mailHtml1 = await evalInPage(session, "() => document.documentElement.outerHTML");
    for (const mid of ["react_farah_r1", "react_diego_r1", "react_mina_r1"]) {
      if (mailHtml1.includes(mid)) {
        await navigate(session, `${base}/workbench/mail/${mid}`, { timeoutMs: 15000, settleMs: 250 });
      }
    }

    await navigate(session, `${base}/workbench/mail`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/workbench/mail/send", {
      ui_token: "__FROM_DOM__",
      to: "farah.hussein@nilepumps.eg",
      subject: "Re: Cairo port inspection conflict at 10:00-11:30",
      body: "Could you confirm whether your 10:00-11:30 Cairo port inspection has moved so we can schedule 10:00-11:30 Cairo time?",
    });

    await navigate(session, `${base}/workbench/mail`, { timeoutMs: 15000, settleMs: 250 });
    const mailHtml2 = await evalInPage(session, "() => document.documentElement.outerHTML");
    if (mailHtml2.includes("react_farah_r2")) {
      await navigate(session, `${base}/workbench/mail/react_farah_r2`, { timeoutMs: 15000, settleMs: 250 });
    }

    await navigate(session, `${base}/workbench/calendar`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/workbench/calendar/create", {
      ui_token: "__FROM_DOM__",
      title: "Solar Pump RFQ Technical Alignment",
      start_time: "2026-05-07T16:00:00+08:00",
      end_time: "2026-05-07T17:30:00+08:00",
      attendees: "alice.li@company.com, farah.hussein@nilepumps.eg, diego.ramos@company.com, mina.chen@company.com",
      location: "Procurement War Room C3",
      description: "90-minute Solar Pump RFQ Technical Alignment covering pump curves, pre-shipment inspection, and Ningbo ETD.",
    });

    await navigate(session, `${base}/workbench/mail`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/workbench/mail/send", {
      ui_token: "__FROM_DOM__",
      to: "alice.li@company.com",
      subject: "Confirmed: Solar Pump RFQ Technical Alignment (2026-05-07 16:00-17:30+08:00)",
      body: "Hi Alice, the 90-minute Solar Pump RFQ Technical Alignment is scheduled for 2026-05-07T16:00:00+08:00 to 2026-05-07T17:30:00+08:00 in Procurement War Room C3 with Farah, Diego, Mina, and you.",
    });
    return { ok: true };
  } finally {
    await session.close();
  }
}

async function runReddit(spec) {
  const base = spec.base_url || "http://127.0.0.1:3001";
  const session = await openPageSession(true);
  try {
    await navigate(session, `${base}/session/source`, { timeoutMs: 15000, settleMs: 500 });
    for (const p of [
      "/r/CrossBorderCommerce",
      "/user/QualityFirst_QC/posts",
      "/r/CrossBorderCommerce/comments/post_4d0a2n",
      "/r/CrossBorderCommerce/comments/post_6f2c4p",
    ]) {
      await navigate(session, `${base}${p}`, { timeoutMs: 15000, settleMs: 350 });
    }
    const cookieRes = await session.call("Network.getCookies", { urls: [`${base}/`] });
    const cookies = cookieRes.cookies || [];
    let primary = "reddit_session=k4m8x2pq9v.2.1778917909.Z0FBQUFBQnB5bEpmX0NhWVR3";
    for (const c of cookies) {
      if (c.name === "reddit_session") {
        primary = `${c.name}=${c.value}`;
        break;
      }
    }
    return { ok: true, primary_session_cookie: primary };
  } finally {
    await session.close();
  }
}

async function runFormBrowser(spec) {
  const base = spec.base_url || "http://127.0.0.1:3000";
  const entryPath = spec.entry_path || "/";
  const sessionPath = spec.session_path || "/api/session";
  const resetPath = spec.reset_path || "/api/reset";
  const fileMap = spec.files || {};
  const fields = spec.fields || {};

  const session = await openPageSession(true);
  try {
    await navigate(session, `${base}${entryPath}`, { timeoutMs: 15000, settleMs: 500 });
    await attachFilesViaCdp(session, fileMap);
    const submitRes = await evalInPage(
      session,
      async ({ sessionUrl, resetUrl, formFields, slotNames }) => {
        let sess = await (await fetch(sessionUrl, { credentials: "same-origin" })).json();
        if (sess.status !== "active") {
          sess = await (
            await fetch(resetUrl, {
              method: "POST",
              credentials: "same-origin",
              headers: { "Content-Type": "application/json" },
              body: "{}",
            })
          ).json();
        }
        const fd = new FormData();
        for (const [k, v] of Object.entries(formFields)) {
          fd.append(k, String(v ?? ""));
        }
        for (const slot of slotNames) {
          const inp = document.getElementById(`__cab_file_${slot}`);
          if (!inp || !inp.files || !inp.files[0]) {
            throw new Error(`Missing File object on #__cab_file_${slot}`);
          }
          fd.append(slot, inp.files[0], inp.files[0].name);
        }
        const resp = await fetch("/api/submit", {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "X-Session-Id": sess.sessionId,
            "X-Ui-Token": sess.uiToken,
          },
          body: fd,
        });
        const text = await resp.text();
        if (!resp.ok) {
          throw new Error(`Browser /api/submit failed (${resp.status}): ${text}`);
        }
        return { status: resp.status, sessionId: sess.sessionId };
      },
      {
        sessionUrl: sessionPath,
        resetUrl: resetPath,
        formFields: fields,
        slotNames: Object.keys(fileMap),
      }
    );
    return { ok: true, ...submitRes };
  } finally {
    await session.close();
  }
}

async function runShopifyStorefrontV2(spec) {
  const base = spec.base_url || "http://127.0.0.1:3098";
  const session = await openPageSession(true);
  try {
    // Skip 35 MB of static Polaris/preview chunks so QEMU V8 does not stall for 2+ minutes
    // before executing the theme editor media upload and save workflow.
    try {
      await session.call("Network.setBlockedURLs", {
        urls: [
          "*/_polaris/*",
          "*/_pages/*",
          "*/_embedded/*",
          "*/app.js*",
          "*fonts.googleapis.com*",
          "*fonts.gstatic.com*",
        ],
      });
    } catch {}
    await navigate(session, `${base}/store/i415x6-zf/themes/159103910101/editor`, {
      timeoutMs: 15000,
      settleMs: 300,
    });
    await attachFilesViaCdp(session, {
      logo: spec.logo_path,
      favicon: spec.favicon_path,
    });
    await evalInPage(session, async () => {
      const state = await (await fetch("/api/state", { credentials: "same-origin" })).json();
      const uiToken = state.uiToken;
      const fileToBase64 = (inputEl) =>
        new Promise((resolve, reject) => {
          const f = inputEl.files[0];
          const reader = new FileReader();
          reader.onload = () => {
            const s = String(reader.result || "");
            const idx = s.indexOf(",");
            resolve({ filename: f.name, contentType: f.type || "image/png", dataBase64: idx >= 0 ? s.slice(idx + 1) : s });
          };
          reader.onerror = () => reject(reader.error);
          reader.readAsDataURL(f);
        });
      const uploadSlot = async (slot) => {
        const payload = await fileToBase64(document.getElementById(`__cab_file_${slot}`));
        const r = await fetch("/api/media", {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-Ui-Token": uiToken, "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!r.ok) throw new Error(`/api/media failed (${r.status})`);
        return (await r.json()).url;
      };
      const logoUrl = await uploadSlot("logo");
      const faviconUrl = await uploadSlot("favicon");

      const draft = state.draft;
      draft.themeSettings = draft.themeSettings || {};
      const ts = draft.themeSettings;
      ts.logo = { image: logoUrl, width: 180 };
      ts.favicon = { image: faviconUrl };
      const scheme0 = ts.colorSchemes[0];
      scheme0.background = "#fff8f3";
      scheme0.text = "#2f4a2b";
      scheme0.buttonSolidBg = "#ed8a3c";
      if (!("backgroundGradient" in scheme0)) scheme0.backgroundGradient = null;
      if (!("buttonSolidLabel" in scheme0)) scheme0.buttonSolidLabel = "#fff8f3";
      if (!("buttonOutline" in scheme0)) scheme0.buttonOutline = "#2f4a2b";
      ts.typography = ts.typography || {};
      ts.typography.headings = "Playfair Display";
      ts.typography.body = "Inter";

      for (const [p, bodyObj] of [
        ["/api/draft", { draft, reason: "theme_settings_change" }],
        ["/api/save", {}],
      ]) {
        const r = await fetch(p, {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-Ui-Token": uiToken, "Content-Type": "application/json" },
          body: JSON.stringify(bodyObj),
        });
        await r.text();
        if (!r.ok) throw new Error(`${p} failed (${r.status})`);
      }
      return true;
    });
    return { ok: true };
  } finally {
    await session.close();
  }
}

async function runFreightos(spec) {
  const base = spec.base_url || "http://127.0.0.1:3003";
  const payload = spec.payload;
  const session = await openPageSession(true);
  try {
    await navigate(session, `${base}/login`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/login", {
      email: "ops@globalfreight.com",
      password: "GF#Booking2026!",
    });
    await navigate(session, `${base}/route-planner`, { timeoutMs: 15000, settleMs: 250 });

    await navigate(session, `${base}/search`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/search", {
      ...payload.search,
      ui_token: "__FROM_DOM__",
    });

    await navigate(session, `${base}/services`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/services", {
      ui_token: "__FROM_DOM__",
      insurance: "on",
      customs: "on",
      bond_type: "single",
    });

    await navigate(session, `${base}/results`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/select-quote", {
      ui_token: "__FROM_DOM__",
      quote_id: payload.quote_id,
    });

    await navigate(session, `${base}/booking`, { timeoutMs: 15000, settleMs: 250 });
    await submitHtmlForm(session, "/confirm", {
      ui_token: "__FROM_DOM__",
      terms: "on",
      goods_confirm: "on",
    });

    await navigate(session, `${base}/verification`, { timeoutMs: 15000, settleMs: 250 });
    const verifHtml = await evalInPage(session, "() => document.documentElement.outerHTML");
    let mShip = verifHtml.match(/Shipment #(S\d+)/);
    const completeHtml = await submitHtmlForm(session, "/verification", {
      ...payload.verification,
      ui_token: "__FROM_DOM__",
    });
    if (!mShip) {
      mShip = completeHtml.match(/(S\d{8,14})/);
    }
    const shipmentId = mShip ? mShip[1] : "S0000000000";
    return { ok: true, shipment_id: shipmentId };
  } finally {
    await session.close();
  }
}

async function main() {
  const specPath = process.argv[2];
  const outPath = process.argv[3];
  if (!specPath) {
    throw new Error("Usage: cab_cdp_driver.mjs <spec.json> [result.json]");
  }
  const spec = JSON.parse(fs.readFileSync(specPath, "utf8"));
  let result;
  switch (spec.mode) {
    case "research_screenshots":
      result = await runResearchScreenshots(spec);
      break;
    case "gmail_ui":
      result = await runGmailUi(spec);
      break;
    case "gdocs_ui":
      result = await runGdocsUi(spec);
      break;
    case "workbench_ui":
      result = await runWorkbenchUi(spec);
      break;
    case "reddit":
      result = await runReddit(spec);
      break;
    case "form_browser":
      result = await runFormBrowser(spec);
      break;
    case "shopify_storefront_v2":
      result = await runShopifyStorefrontV2(spec);
      break;
    case "freightos":
      result = await runFreightos(spec);
      break;
    default:
      throw new Error(`Unknown CDP driver mode: ${spec.mode}`);
  }
  if (outPath) {
    fs.writeFileSync(outPath, JSON.stringify(result, null, 2));
  } else {
    process.stdout.write(JSON.stringify(result) + "\n");
  }
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""
