"use strict";

(() => {
  const el = {
    pillRun: document.getElementById("pill-run"),
    pillPid: document.getElementById("pill-pid"),
    pillMemory: document.getElementById("pill-memory"),
    statusBanner: document.getElementById("status-banner"),
    btnRestart: document.getElementById("btn-restart"),
    btnCutoff: document.getElementById("btn-cutoff"),
    btnBuild: document.getElementById("btn-build"),
    btnBuy: document.getElementById("btn-buy"),
    btnDownload: document.getElementById("btn-download"),
    btnFeedback: document.getElementById("btn-feedback"),
    feedbackForm: document.getElementById("feedback-form"),
    capInput: document.getElementById("cap-input"),
    jobRuleChip: document.getElementById("job-rule-chip"),
    jobTitle: document.getElementById("job-title"),
    jobDetails: document.getElementById("job-details"),
    sellerList: document.getElementById("seller-list"),
    timelineList: document.getElementById("timeline-list"),
    timelineElapsed: document.getElementById("timeline-elapsed"),
    orderBadges: document.getElementById("order-badges"),
    badgeTls: document.getElementById("badge-tls"),
    badgeTlsSub: document.getElementById("badge-tls-sub"),
    badgeSealed: document.getElementById("badge-sealed"),
    badgeSealedSub: document.getElementById("badge-sealed-sub"),
    vttPreviewBox: document.getElementById("vtt-preview-box"),
    cueList: document.getElementById("cue-list"),
    graphStatusChip: document.getElementById("graph-status-chip"),
    sourceList: document.getElementById("source-list"),
    excerptList: document.getElementById("excerpt-list"),
    graphLinks: document.getElementById("graph-links"),
    graphDetail: document.getElementById("graph-detail"),
    buildPanel: document.getElementById("build-panel"),
    buildCheckpointId: document.getElementById("build-checkpoint-id"),
    buildQuestion: document.getElementById("build-question"),
    buildAnswer: document.getElementById("build-answer"),
    buildMeta: document.getElementById("build-meta"),
  };

  let memoryConnected = true;
  let lastVtt = null;
  let lastOrderFilename = "harbor-captions.vtt";
  let busy = false;

  function setBusy(state, message) {
    busy = state;
    el.btnRestart.disabled = state;
    el.btnCutoff.disabled = state;
    el.btnBuild.disabled = state;
    el.btnFeedback.disabled = state;
    el.btnBuy.disabled = state;
    if (message) {
      setStatus(message, "info");
    }
  }

  function setStatus(message, kind) {
    el.statusBanner.textContent = message;
    el.statusBanner.classList.remove("is-ok", "is-error");
    if (kind === "ok") {
      el.statusBanner.classList.add("is-ok");
    } else if (kind === "error") {
      el.statusBanner.classList.add("is-error");
    }
  }

  function updateMemoryPill(connected) {
    memoryConnected = connected;
    if (connected) {
      el.pillMemory.textContent = "Memory: Connected";
      el.pillMemory.className = "pill pill-ok";
      el.btnCutoff.textContent = "Cut Cognee";
    } else {
      el.pillMemory.textContent = "Memory: Disconnected";
      el.pillMemory.className = "pill pill-err";
      el.btnCutoff.textContent = "Restore Cognee";
    }
  }

  function clearOrderOutput() {
    lastVtt = null;
    el.orderBadges.classList.add("hidden");
    el.vttPreviewBox.classList.add("hidden");
    el.btnDownload.classList.add("hidden");
    el.cueList.replaceChildren();
  }

  function clearEvidenceAndDecision(message) {
    clearOrderOutput();
    el.sellerList.replaceChildren();
    const emptySellers = document.createElement("p");
    emptySellers.className = "muted";
    emptySellers.textContent = message;
    el.sellerList.appendChild(emptySellers);

    el.timelineList.replaceChildren();
    const li = document.createElement("li");
    li.className = "timeline-item is-refused";
    li.textContent = message;
    el.timelineList.appendChild(li);

    el.sourceList.replaceChildren();
    el.excerptList.replaceChildren();
    el.graphLinks.replaceChildren();
    el.graphDetail.classList.add("hidden");
    el.jobRuleChip.textContent = "Memory required";
    el.timelineElapsed.textContent = "—";
  }

  function syncMemoryFromError(data) {
    if (data && data.reason_code === "memory_disconnected") {
      updateMemoryPill(false);
    }
  }

  async function loadState() {
    try {
      const resp = await fetch("/api/state", {
        method: "GET",
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
      });
      const data = await resp.json();
      if (resp.ok && typeof data.memory_connected === "boolean") {
        if (data.run) {
          el.pillRun.textContent = `Run: ${data.run}`;
        }
        if (data.pid != null) {
          el.pillPid.textContent = `Buyer process: PID ${data.pid}`;
        }
        updateMemoryPill(data.memory_connected);
      }
    } catch (_err) {
      // Fall through: the first recall reports memory_disconnected and syncs the pill.
    }
    if (!memoryConnected) {
      clearEvidenceAndDecision("Memory disconnected");
      setStatus("Memory is disconnected. Use Restore Cognee to reconnect.", "error");
      el.btnBuy.disabled = false;
      return;
    }
    await runAsk();
  }

  async function apiPost(path, payload) {
    const resp = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Caption-Desk": "1",
      },
      body: JSON.stringify(payload || {}),
      credentials: "same-origin",
      redirect: "error",
    });
    const data = await resp.json().catch(() => ({
      status: "error",
      reason_code: "bad_response",
      message: "Unexpected response from server.",
    }));
    return { ok: resp.ok, status: resp.status, data };
  }

  function renderDecisionView(data) {
    if (data.run) {
      el.pillRun.textContent = `Run: ${data.run}`;
    }
    if (data.pid) {
      el.pillPid.textContent = `Buyer process: PID ${data.pid}`;
    }

    const job = data.job || {};
    el.jobTitle.textContent = job.title || "Harbor Workshop Captions";
    el.jobRuleChip.textContent = job.required_label || "Checked rules";
    el.jobDetails.textContent = `${job.cue_count || 2} timed cues · Budget up to ${job.budget_cap} credits`;

    // Render seller cards
    el.sellerList.replaceChildren();
    const offers = (data.decision && data.decision.offers) || [];
    for (const offer of offers) {
      const card = document.createElement("div");
      card.className = "seller-card " + (offer.selected ? "is-selected" : (offer.eligible ? "" : "is-excluded"));

      const top = document.createElement("div");
      top.className = "seller-top";
      const name = document.createElement("span");
      name.textContent = `${offer.seller_name} · ${offer.credits} credits`;
      const badge = document.createElement("span");
      badge.className = "seller-status " + (offer.eligible ? "ok" : "bad");
      badge.textContent = offer.selected ? "Selected" : offer.status_label;
      top.append(name, badge);

      const cap = document.createElement("div");
      cap.className = "muted";
      cap.textContent = offer.mode === "speakers" ? "Includes speaker names (WebVTT)" : "Basic captions only (no speaker names)";

      card.append(top, cap);
      if (offer.exclusion_reason) {
        const reason = document.createElement("div");
        reason.className = "muted";
        reason.textContent = offer.exclusion_reason;
        card.appendChild(reason);
      }
      el.sellerList.appendChild(card);
    }

    // Buy button text
    const selected = data.decision && data.decision.selected;
    if (selected) {
      el.btnBuy.textContent = `Buy captions (${selected.seller_name} · ${selected.credits} credits)`;
      el.btnBuy.disabled = false;
    } else {
      el.btnBuy.textContent = "Buy captions (No eligible seller)";
      el.btnBuy.disabled = false;
    }

    // Render decision timeline
    el.timelineList.replaceChildren();
    for (const item of data.timeline || []) {
      const li = document.createElement("li");
      li.className = "timeline-item" + (item.status === "refused" ? " is-refused" : "");
      const head = document.createElement("div");
      head.className = "timeline-head";
      const stepName = document.createElement("span");
      stepName.textContent = item.step;
      const elapsed = document.createElement("span");
      elapsed.className = "muted";
      elapsed.textContent = `${item.elapsed_ms} ms`;
      head.append(stepName, elapsed);

      const detail = document.createElement("div");
      detail.className = "muted";
      detail.textContent = item.detail;
      li.append(head, detail);
      el.timelineList.appendChild(li);
    }
    const recallMs = data.timing_ms && data.timing_ms.recall_ms;
    el.timelineElapsed.textContent = recallMs != null ? `Recall: ${recallMs} ms` : "—";

    // Render order badges & VTT preview if present
    if (data.order) {
      const ord = data.order;
      const conn = ord.badges.connection;
      const sealed = ord.badges.sealed_message;
      el.badgeTls.textContent = conn.label;
      el.badgeTlsSub.textContent = `This order: Hop 1 ${conn.hop1_tls} · Hop 2 ${conn.hop2_tls}. Key-exchange group from a same-context handshake probe: ${conn.hop1_group} / ${conn.hop2_group}`;
      el.badgeSealed.textContent = `${sealed.order_prefix_b64} (${sealed.order_ciphertext_bytes} B)`;
      el.badgeSealedSub.textContent = `AES-256-GCM sealed order & receipt (${sealed.receipt_ciphertext_bytes} B); relay holds no message keys`;
      el.orderBadges.classList.remove("hidden");

      el.cueList.replaceChildren();
      for (const cue of ord.cue_previews || []) {
        const box = document.createElement("div");
        box.className = "cue-item";
        const ts = document.createElement("div");
        ts.className = "mono muted";
        ts.textContent = cue.timing;
        const txt = document.createElement("div");
        txt.textContent = cue.text;
        box.append(ts, txt);
        el.cueList.appendChild(box);
      }
      el.vttPreviewBox.classList.remove("hidden");
      lastVtt = ord.vtt;
      lastOrderFilename = `harbor-${ord.seller_id}-${ord.mode}.vtt`;
      el.btnDownload.classList.remove("hidden");
    } else {
      clearOrderOutput();
    }

    // Render Memory column
    const ev = data.evidence || {};
    el.graphStatusChip.textContent = ev.graph_status === "no_graph_edges"
      ? "Chunks verified"
      : "Graph verified";

    el.sourceList.replaceChildren();
    for (const src of ev.sources || []) {
      const li = document.createElement("li");
      li.className = "source-item";
      li.textContent = `${src.label} (${src.dataset_name})`;
      el.sourceList.appendChild(li);
    }

    el.excerptList.replaceChildren();
    for (const ex of ev.excerpts || []) {
      const box = document.createElement("div");
      box.className = "excerpt-item";
      const lbl = document.createElement("div");
      lbl.className = "excerpt-source";
      lbl.textContent = `${ex.source_label} · ${ex.record_id}`;
      const txt = document.createElement("div");
      txt.textContent = ex.text;
      box.append(lbl, txt);
      el.excerptList.appendChild(box);
    }

    el.graphLinks.replaceChildren();
    el.graphDetail.classList.add("hidden");
    const links = ev.graph_links || [];
    if (!links.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "No graph relationship edges returned for this query.";
      el.graphLinks.appendChild(empty);
    } else {
      links.forEach((link) => {
        const shortNode = (val) => {
          const s = String(val || "");
          return s.length > 18 ? `${s.slice(0, 8)}…` : s;
        };
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "graph-chip";
        btn.textContent = `${link.relationship}: ${shortNode(link.source)} → ${shortNode(link.target)}`;
        btn.addEventListener("click", () => {
          el.graphLinks.querySelectorAll(".graph-chip").forEach((c) => c.classList.remove("is-active"));
          btn.classList.add("is-active");
          el.graphDetail.replaceChildren();
          const title = document.createElement("div");
          title.className = "excerpt-source";
          title.textContent = `Relationship: ${link.relationship}`;
          const line = document.createElement("div");
          line.textContent = `${link.source} — ${link.relationship} → ${link.target}`;
          const meta = document.createElement("div");
          meta.className = "muted";
          meta.textContent = `Source dataset: ${link.dataset_name || "graph"} · Link ID: ${link.id}`;
          el.graphDetail.append(title, line, meta);
          el.graphDetail.classList.remove("hidden");
        });
        el.graphLinks.appendChild(btn);
      });
    }
  }

  async function runAsk(statusPrefix) {
    setBusy(true, statusPrefix || "Checking Cognee memory…");
    try {
      const res = await apiPost("/api/ask", {});
      if (!res.ok) {
        syncMemoryFromError(res.data);
        clearEvidenceAndDecision(res.data.message || "Memory unavailable.");
        setStatus(res.data.message || "Could not recall memory.", "error");
        el.btnBuy.disabled = false;
        return;
      }
      renderDecisionView(res.data);
      const summary = res.data.decision ? res.data.decision.summary : "Checked memory.";
      setStatus(summary, res.data.status === "selected" ? "ok" : "error");
    } catch (_err) {
      clearEvidenceAndDecision("Unable to reach the buyer service.");
      setStatus("Unable to reach the buyer service.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function runBuy() {
    setBusy(true, "Checking memory and placing sealed caption order…");
    try {
      const res = await apiPost("/api/buy", {});
      if (res.status === 409 && res.data && res.data.decision) {
        renderDecisionView(res.data);
        setStatus(res.data.decision.summary || "No hire: no seller meets your rules.", "error");
        return;
      }
      if (!res.ok) {
        clearOrderOutput();
        syncMemoryFromError(res.data);
        if (res.data.reason_code === "memory_disconnected") {
          clearEvidenceAndDecision("Memory disconnected — order refused with zero seller contact.");
        }
        setStatus(res.data.message || "Order refused.", "error");
        el.btnBuy.disabled = false;
        return;
      }
      renderDecisionView(res.data);
      const ord = res.data.order;
      setStatus(
        `Hired ${ord.seller_name} for ${ord.credits} credits. Verified captions ready to download.`,
        "ok"
      );
    } catch (_err) {
      clearOrderOutput();
      setStatus("Purchase request failed.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function runFeedback(event) {
    event.preventDefault();
    const cap = Number.parseInt(el.capInput.value, 10);
    if (!Number.isInteger(cap) || cap < 1 || cap > 99) {
      setStatus("Enter a whole-number budget cap between 1 and 99.", "error");
      return;
    }
    setBusy(true, "Saving speaker-name rule to Cognee memory…");
    try {
      const res = await apiPost("/api/feedback", { mode: "speakers", cap });
      if (!res.ok) {
        syncMemoryFromError(res.data);
        clearOrderOutput();
        setStatus(res.data.message || "Could not save correction.", "error");
        el.btnBuy.disabled = false;
        return;
      }
      renderDecisionView(res.data);
      const verb = res.data.mutated ? "Saved speaker-name rule to Cognee." : "Rule already stored in Cognee.";
      setStatus(`${verb} ${res.data.decision.summary}`, res.data.status === "selected" ? "ok" : "error");
    } catch (_err) {
      setStatus("Could not reach the buyer to save the correction.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function runRestartBuyer() {
    setBusy(true, "Restarting buyer process on the same memory store…");
    clearOrderOutput();
    el.buildPanel.classList.add("hidden");
    try {
      const res = await apiPost("/api/restart-buyer", {});
      if (!res.ok) {
        setStatus(res.data.message || "Could not restart buyer.", "error");
        el.btnBuy.disabled = false;
        return;
      }
      const oldPid = res.data.old_pid;
      const newPid = res.data.new_pid;
      el.pillPid.textContent = `Buyer process: PID ${oldPid} → ${newPid}`;
      if (res.data.cutoff) {
        updateMemoryPill(false);
        clearEvidenceAndDecision("Memory disconnected (persists across buyer restart).");
        setStatus(`Buyer restarted (PID ${oldPid} → ${newPid}). Memory remains disconnected.`, "error");
        el.btnBuy.disabled = false;
        return;
      }
      if (res.data.recalled) {
        renderDecisionView(res.data.recalled);
        el.pillPid.textContent = `Buyer process: PID ${oldPid} → ${newPid}`;
        setStatus(
          `Buyer restarted cleanly (PID ${oldPid} → ${newPid}) and recalled memory fresh. No automatic purchase.`,
          "ok"
        );
      } else {
        const msg = (res.data.recall_error && res.data.recall_error.message) || "Memory not ready.";
        clearEvidenceAndDecision(msg);
        setStatus(`Buyer restarted (PID ${oldPid} → ${newPid}): ${msg}`, "error");
        el.btnBuy.disabled = false;
      }
    } catch (_err) {
      setStatus("Restart buyer request failed.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function runToggleCognee() {
    const nextConnected = !memoryConnected;
    setBusy(true, nextConnected ? "Restoring Cognee access…" : "Disconnecting Cognee memory…");
    try {
      const res = await apiPost("/api/cognee-access", { connected: nextConnected });
      if (!res.ok) {
        setStatus(res.data.message || "Could not change memory connection.", "error");
        return;
      }
      updateMemoryPill(res.data.connected);
      if (!res.data.connected) {
        el.buildPanel.classList.add("hidden");
        clearEvidenceAndDecision("Memory disconnected");
        el.btnBuy.textContent = "Buy captions";
        el.btnBuy.disabled = false;
        setStatus("Memory disconnected. Try Buy captions to verify refusal with zero seller requests.", "error");
      } else {
        setBusy(false);
        await runAsk("Restored Cognee access. Recalling memory fresh…");
        return;
      }
    } catch (_err) {
      setStatus("Could not toggle memory connection.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function runBuildAnswer() {
    setBusy(true, "Asking Cognee about our recorded build decision…");
    try {
      const res = await apiPost("/api/build-answer", {});
      if (!res.ok) {
        syncMemoryFromError(res.data);
        el.buildPanel.classList.add("hidden");
        setStatus(res.data.message || "Build memory unavailable.", "error");
        el.btnBuy.disabled = false;
        return;
      }
      el.buildCheckpointId.textContent = `Checkpoint: ${res.data.checkpoint_id}`;
      el.buildQuestion.textContent = res.data.question;
      el.buildAnswer.textContent = res.data.answer;
      el.buildMeta.textContent = `Dataset: ${res.data.dataset_name} · Fresh recall: ${res.data.timing_ms} ms · Buyer PID ${res.data.pid}`;
      el.buildPanel.classList.remove("hidden");
      setStatus(`Recalled build decision from Entire checkpoint ${res.data.checkpoint_id}.`, "ok");
    } catch (_err) {
      el.buildPanel.classList.add("hidden");
      setStatus("Could not fetch build decision answer.", "error");
    } finally {
      setBusy(false);
    }
  }

  function downloadVtt() {
    if (!lastVtt) {
      return;
    }
    const blob = new Blob([lastVtt], { type: "text/vtt;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = lastOrderFilename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  el.btnBuy.addEventListener("click", () => { if (!busy) runBuy(); });
  el.btnRestart.addEventListener("click", () => { if (!busy) runRestartBuyer(); });
  el.btnCutoff.addEventListener("click", () => { if (!busy) runToggleCognee(); });
  el.btnBuild.addEventListener("click", () => { if (!busy) runBuildAnswer(); });
  el.btnDownload.addEventListener("click", downloadVtt);
  el.feedbackForm.addEventListener("submit", (e) => { if (!busy) runFeedback(e); });

  loadState();
})();
