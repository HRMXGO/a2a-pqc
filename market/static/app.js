"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  const query = byId("query");
  const budget = byId("cap-input");
  const captionStyle = byId("feedback-form").elements.namedItem("captionStyle");
  const reviewDepth = byId("feedback-form").elements.namedItem("reviewDepth");
  const DEPTH_HINTS = {
    scan: "Harbor already accepts a quick risk scan. Choose a full clause review to change its rule.",
    full: "Uncapped liability is a deal-breaker, so Harbor needs the full clause review: every check plus a sign-or-negotiate verdict.",
  };
  const build = byId("btn-build");
  const catalog = byId("catalog");
  const credits = (amount) => `${amount} credit${amount === 1 ? "" : "s"}`;
  const defaultHeadline = byId("headline").textContent;
  const defaultDescription = byId("description").textContent;
  let product = null;
  let connected = null;
  let busy = false;
  let selected = null;
  let searched = "";
  let lastOrder = null;
  let downloadNotice;
  let canChange = false;
  let currentCaptionStyle = "basic";
  let currentReviewDepth = "scan";
  let namedPrice = null;

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function showText(id, text) {
    const node = byId(id);
    node.hidden = !text;
    node.textContent = text || "";
  }

  function memoryStatus(text, state = "") {
    byId("memory-status").textContent = text;
    byId("memory-status").dataset.state = state;
  }

  function outcome(title, description) {
    byId("guide").hidden = true;
    byId("outcome").hidden = false;
    showText("duration", "");
    showText("task-title", title);
    showText("explanation", description);
  }

  function showProduct(kind) {
    product = kind;
    byId("sidebar").hidden = !kind;
    byId("rules").hidden = byId("btn-change").hidden = byId("feedback-form").hidden = true;
    byId("testing").hidden = true;
    showText("source", "");
    const contract = kind === "contract_review";
    byId("style-label").textContent = contract ? "Review depth" : "Caption style";
    byId("caption-style").hidden = byId("style-hint").hidden = contract;
    byId("review-depth").hidden = byId("depth-hint").hidden = !contract;
    if (contract) {
      showText("headline", "Get a contract review for the sample NDA.");
      showText("description", "You’ll receive a findings table with risks, the clauses involved and suggested fixes.");
    } else if (kind === "captions") {
      showText("headline", "Buy captions for your workshop recording.");
      showText("description", "You’ll get a WebVTT subtitle file with timed captions, with or without speaker names.");
    } else {
      showText("headline", defaultHeadline);
      showText("description", defaultDescription);
    }
  }

  function showLanding() {
    clearDecision();
    byId("outcome").hidden = true;
    byId("guide").hidden = false;
  }

  function clearOffers() {
    catalog.replaceChildren();
    catalog.hidden = true;
    byId("choice").hidden = true;
    selected = null;
    searched = "";
    namedPrice = null;
  }

  function choose(tier) {
    selected = tier;
    byId("choice").hidden = !byId("feedback-form").hidden;
    showText("choice-title", tier.selected ? "Harbor’s pick" : "Your selection");
    showText("choice-info", `${tier.company} · ${tier.label} · ${credits(tier.credits)}`);
    byId("btn-buy").textContent = tier.deliverable_kind === "contract_review"
      ? "Ask Harbor to buy a review" : "Ask Harbor to buy captions";
  }

  function disclosure(title, panel) {
    const button = element("button", title);
    button.type = "button";
    button.setAttribute("aria-controls", panel.id);
    button.setAttribute("aria-expanded", "false");
    panel.hidden = true;
    button.addEventListener("click", () => {
      panel.hidden = !panel.hidden;
      button.setAttribute("aria-expanded", String(!panel.hidden));
    });
    return button;
  }

  function tierRow(tier) {
    const row = element("div", "");
    row.className = "tier";
    const label = document.createElement("label");
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "tier";
    radio.value = tier.record_id;
    radio.checked = Boolean(tier.selected);
    radio.disabled = !tier.eligible;
    radio.setAttribute("aria-label", `${tier.company}, ${tier.label}, ${credits(tier.credits)}`);
    radio.addEventListener("change", () => choose(tier));
    label.append(radio, element("span", tier.label), element("strong", credits(tier.credits)));
    row.append(label);
    if (!tier.breakdown) {
      row.classList.add("unscored");
      row.append(element("span", "Not scored"));
      return row;
    }

    const points = tier.breakdown;
    const fit = tier.deliverable_kind === "contract_review" ? "Any tier accepted" : "Style";
    const detail = element("p", `${fit} ${points.style}/40 · Within budget ${points.budget}/40 · Price ${points.price}/20. The lowest price earns 20 points. Each extra credit costs 2 points.`);
    detail.id = `score-${tier.record_id}`;
    const toggle = disclosure(`${tier.score}% match`, detail);
    toggle.setAttribute("aria-label", `${tier.score}% match · Score breakdown for ${tier.company}, ${tier.label}`);
    row.append(toggle);
    if (!tier.eligible) {
      row.classList.add("rejected");
      const reason = element("p", `Rejected · ${tier.status_label}`);
      reason.className = "reason";
      row.append(reason);
    }
    row.append(detail);
    return row;
  }

  function companyCard(tiers) {
    const first = tiers[0];
    const card = document.createElement("section");
    card.className = "company card";
    const header = document.createElement("div");
    header.className = "company-head";
    const initial = element("span", first.company.slice(0, 1));
    initial.dataset.tone = String(first.company.codePointAt(0) % 4);
    initial.setAttribute("aria-hidden", "true");
    const profile = document.createElement("div");
    profile.className = "agent-card";
    profile.id = `agent-${first.seller_id}`;
    const toggle = disclosure("Agent Card", profile);
    toggle.className = "link";
    toggle.setAttribute("aria-label", `Agent Card for ${first.company}`);
    header.append(initial, element("h3", first.company), toggle);
    profile.append(element("strong", `${first.service} · ${first.deliverable_kind} · A2A Agent Card`));
    for (const tier of tiers) {
      profile.append(element("p", `${tier.record_id} · ${tier.description} (${tier.tags.join(", ")})`));
    }
    profile.append(
      element("p", "Harbor checks this card through the broker before it sends a sealed order."),
      element("code", first.card_path),
      element("p", "HTTPS JSON-RPC · TLS 1.3 · End-to-end encryption required")
    );
    card.append(header, profile, ...tiers.map(tierRow));
    return card;
  }

  function showCatalog(offers) {
    // Preserve the server ranking. Each company appears at its highest scoring tier.
    const companies = new Map();
    for (const tier of offers) {
      if (!companies.has(tier.seller_id)) companies.set(tier.seller_id, []);
      companies.get(tier.seller_id).push(tier);
    }
    catalog.replaceChildren(...Array.from(companies.values(), companyCard));
    catalog.hidden = false;
    return companies.size;
  }

  function rules(rule, source) {
    byId("rule").hidden = true;
    byId("rules").hidden = false;
    showText("style", {
      speakers: "Speaker names required",
      basic: "Basic captions",
      full: "Full clause review",
      scan: "Quick risk scan",
    }[rule.mode]);
    showText("budget", `Up to ${credits(rule.cap)}`);
    showText("source", source);
  }

  function recall(data) {
    const decision = data.decision;
    showProduct(decision.product ?? "captions");
    memoryStatus("Memory connected", "ready");
    showProof(data);
    const contract = product === "contract_review";
    const brief = decision.rules.find((record) => record.kind === "brief");
    const correction = decision.rules.find((record) => record.kind === "feedback");
    const rule = decision.effective_rule;
    canChange = !correction;
    if (contract) currentReviewDepth = rule.mode;
    else currentCaptionStyle = rule.mode;
    budget.max = budget.value = String(brief.cap);
    const upgrade = contract ? "full" : "speakers";
    const prices = decision.offers.filter((tier) => tier.mode === upgrade).map((tier) => tier.credits);
    namedPrice = prices.length ? Math.min(...prices) : null;
    let source = contract
      ? "From your contract brief (B2) in Cognee. You can change the review depth and budget once."
      : "From your workshop brief (B1) in Cognee. You can change the style and budget once.";
    if (correction && contract) {
      source = rule.cap === brief.cap
        ? "Your correction (F2) requires a full clause review and kept the budget from your contract brief (B2)."
        : `Your correction (F2) requires a full clause review and lowered the ${brief.cap}-credit limit in your contract brief (B2).`;
    } else if (correction) {
      source = rule.cap === brief.cap
        ? "Your correction (F1) added speaker names and kept the budget from the original brief (B1)."
        : `Your correction (F1) added names and lowered the ${brief.cap}-credit limit in your brief (B1).`;
    }
    rules(rule, source);
    byId("btn-change").hidden = !canChange;
    byId("testing").hidden = false;
  }

  function showOrder(order, example = false) {
    clearTimeout(downloadNotice);
    byId("captions").hidden = !order && !example;
    byId("receipt").hidden = !order;
    showText("caption-heading", order ? "Delivered captions" : "Sample captions");
    lastOrder = order;
    const cues = byId("cues");
    cues.replaceChildren();
    cues.hidden = !order || Boolean(order.review);
    byId("review").hidden = true;
    showText("download-label", order?.review ? "Download review" : "Download .vtt");
    byId("btn-download").hidden = !order;
    byId("sample").hidden = !example;
    byId("order-proof").hidden = !order;
    byId("no-order").hidden = Boolean(order);

    if (!order) {
      showText("caption-info", "A WebVTT file pairs each line with its start and end time.");
      return;
    }
    showText("protection", `Only Harbor and ${order.seller_name} can read the order and receipt. The broker forwards them without the keys.`);
    showText("caption-info", `Delivered by ${order.seller_name} · ${credits(order.credits)}`);
    if (order.review) showReview(order);
    for (const cue of order.cue_previews ?? []) {
      const row = document.createElement("li");
      const timing = element("time", cue.timing.split(" --> ").map((stamp) => stamp.slice(3, 8)).join(" – "));
      timing.dateTime = cue.timing.split(" ")[0];
      timing.title = cue.timing;
      const line = document.createElement("span");
      const colon = cue.text.indexOf(":");
      if (order.mode === "speakers" && colon !== -1) {
        line.append(element("strong", cue.text.slice(0, colon + 1)), cue.text.slice(colon + 1));
      } else {
        line.textContent = cue.text;
      }
      row.append(timing, line);
      cues.append(row);
    }

    const { connection, sealed_message: sealed } = order.badges;
    showText("tls", `Buyer to broker ${connection.hop1_tls} · Broker to seller ${connection.hop2_tls}`);
    showText("probe", `A separate handshake probe with the same settings reported groups ${connection.hop1_group} / ${connection.hop2_group}.`);
    showText("sealed", `AES-256-GCM seals the order and receipt end to end. The broker has no message keys. Relay time ${sealed.relay_elapsed_ms} ms.`);
    showText("ciphertext", `Ciphertext prefix ${sealed.order_prefix_b64} · Order ${sealed.order_ciphertext_bytes} bytes · Receipt ${sealed.receipt_ciphertext_bytes} bytes`);
  }

  function showReview(order) {
    const review = order.review;
    const counts = review.counts;
    showText("caption-heading", `${review.tier_name} delivered`);
    showText("caption-info", `${review.contract} (sample data, not legal advice) · Delivered by ${order.seller_name} · ${credits(order.credits)}`);
    showText("review-summary", review.summary
      ?? `${review.findings.length} risky clauses: ${counts.high} high, ${counts.medium} medium, ${counts.low} low.`);
    showText("findings-caption", `${review.findings.length} findings from ${review.checks_run} checks`);
    byId("findings-body").replaceChildren(...review.findings.map((finding) => {
      const row = document.createElement("tr");
      const risk = element("td", finding.risk);
      risk.className = `risk risk-${finding.risk}`;
      const clause = document.createElement("td");
      clause.append(element("strong", finding.clause), element("q", finding.quote));
      row.append(risk, clause, element("td", finding.why), element("td", finding.fix));
      return row;
    }));
    byId("review").hidden = false;
  }

  function showProof(data) {
    // Each product's evidence comes from its own Cognee datasets.
    const evidence = data?.evidence;
    byId("no-evidence").textContent = "No records to display.";
    byId("no-evidence").hidden = Boolean(evidence);
    const timing = data?.timing_ms;
    showText("elapsed", timing
      ? `Recall ${timing.recall_ms} ms · Decision including recall ${timing.total_ms} ms`
      : "No decision to show.");
    byId("timeline").replaceChildren(...(data?.timeline || []).map((item) => {
      const row = element("li", `${item.step} · ${item.elapsed_ms} ms`);
      row.append(element("p", item.detail));
      return row;
    }));
    byId("sources").replaceChildren(...(evidence?.sources || []).map((item) =>
      element("li", `${item.label} · ${item.dataset_name}`)));
    byId("excerpts").replaceChildren(...(evidence?.excerpts || []).map((item) => {
      const row = element("li", `${item.source_label} · ${item.record_id}`);
      row.append(element("p", item.text));
      return row;
    }));
    const graph = byId("graph");
    graph.replaceChildren();
    if (!evidence?.graph_links?.length) {
      graph.textContent = evidence ? "No graph links returned for this lookup." : "No links to display.";
      return;
    }
    for (const link of evidence.graph_links) {
      const detail = document.createElement("details");
      detail.append(
        element("summary", `${link.relationship} · ${link.dataset_name}`),
        element("p", `${link.source} → ${link.target} · Link ID ${link.id}`)
      );
      graph.append(detail);
    }
  }

  function clearDecision() {
    clearOffers();
    showProduct(null);
    canChange = false;
    byId("responses").hidden = true;
    showText("rule", "");
    showText("build-answer", "");
    showOrder(null);
    showProof(null);
  }

  function disconnected(refused = false) {
    const tested = product;
    connected = false;
    clearDecision();
    memoryStatus("Memory disconnected", "off");
    byId("responses").hidden = byId("btn-restore").hidden = false;
    byId("btn-retry").hidden = true;
    byId("btn-test").hidden = refused || !tested;
    if (tested) {
      byId("btn-test").textContent = tested === "contract_review"
        ? "Ask Harbor to buy a review" : "Ask Harbor to buy captions";
    }
    if (refused) {
      outcome("Harbor refused to buy", "Without your rules in Cognee, Harbor stopped before contacting a seller. It spent 0 credits.");
    } else {
      outcome("Harbor’s memory is disconnected", tested
        ? "Harbor can’t check your rules. Try a purchase to see what happens."
        : "Reconnect memory to search for sellers and compare offers.");
    }
  }

  async function readResponse(response) {
    const data = await response.json();
    if (data.run) showText("runtime", `Run ${data.run} · Harbor PID ${data.pid ?? data.new_pid ?? "unavailable"}`);
    if (!response.ok && !(response.status === 409 && data.decision)) {
      throw new Error(data.message, { cause: data });
    }
    return data;
  }

  async function apiPost(path, payload = {}) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Caption-Desk": "1" },
      body: JSON.stringify(payload),
      credentials: "same-origin",
      redirect: "error",
    });
    return readResponse(response);
  }

  // GET only synchronizes the persisted cutoff. The producer starts each search.
  async function loadState() {
    const state = await readResponse(await fetch("/api/state", {
      credentials: "same-origin", redirect: "error", cache: "no-store",
    }));
    if (typeof state.memory_connected !== "boolean") throw new Error("Unknown memory state");
    connected = state.memory_connected;
    if (!connected) return disconnected();
    showLanding();
    memoryStatus("Memory enabled", "ready");
  }

  async function search() {
    clearDecision();
    outcome("Finding available sellers…", "Harbor is checking the live directory for matching services.");
    const data = await apiPost("/api/ask", { query: query.value.trim() });
    searched = data.query;
    if (data.status === "empty") {
      outcome(`No selling agents are available for "${searched}" in this marketplace right now.`,
        "Try another service or a different search term.");
      return;
    }
    const tiers = data.decision?.offers ?? data.offers;
    const count = showCatalog(tiers);
    const sellers = `${count} demo seller${count === 1 ? "" : "s"}`;
    if (data.status === "unscored") {
      memoryStatus("Waiting for setup", "off");
      if (tiers.every((tier) => tier.deliverable_kind === "contract_review")) {
        showProduct("contract_review");
        showText("rule", "The contract brief and seller bulletin haven’t been loaded into Cognee. Harbor needs both to score offers and buy.");
      } else {
        showProduct("captions");
        showText("rule", "The workshop brief and seller bulletin haven’t been loaded into Cognee. Harbor needs both to score offers and buy.");
      }
      outcome(`${sellers} online`, "These sellers published their prices on their Agent Cards. Set up memory to compare matches and order.");
      return;
    }

    recall(data);
    const pick = data.decision.selected;
    if (!pick) {
      outcome("No tier meets your preferences", "Harbor ruled out every offer. See the reasons below each tier.");
      return;
    }
    choose(pick);
    outcome(`Harbor recommends ${pick.company}`,
      `${sellers} online · ${tiers.length} tier${tiers.length === 1 ? "" : "s"}. Harbor picked the lowest price that fits your rules.`);
  }

  async function buy() {
    if (!selected?.eligible || !connected || query.value.trim() !== searched) return;
    const data = await apiPost("/api/buy", { query: searched, offer_id: selected.record_id });
    clearOffers();
    recall(data);
    const order = data.order;
    if (!order) {
      outcome("Harbor refused the order", "Your tier is no longer available or doesn’t meet the saved rules. Search again to see current offers.");
      return;
    }
    showOrder(order);
    const cheapest = data.decision.offers.find((offer) => offer.eligible);
    const reason = cheapest?.record_id === order.offer_id
      ? "This was the lowest price that met your rules."
      : "You chose this tier over a cheaper match.";
    outcome(`Harbor hired ${order.seller_name} for ${credits(order.credits)}`,
      `${reason} ${order.review
        ? `${order.review.findings.length} findings, ${order.review.counts.high} high risk. Harbor checked every finding against its own run of the same rules.`
        : order.mode === "speakers" ? "The file includes speaker names." : "The basic captions don’t identify speakers."}`);
  }

  function editPreferences(open) {
    byId("feedback-form").hidden = !open;
    byId("btn-change").hidden = open || !canChange;
    byId("choice").hidden = open || !selected;
    if (open) {
      const contract = product === "contract_review";
      captionStyle.value = currentCaptionStyle;
      reviewDepth.value = currentReviewDepth;
      budget.value = budget.max;
      updatePreferences();
      byId(contract ? "review-depth" : "caption-style").querySelector(":checked").focus();
    }
  }

  // The one correction each product allows: speaker names for captions, a full review for contracts.
  function upgradeChosen() {
    return product === "contract_review" ? reviewDepth.value === "full" : captionStyle.value === "speakers";
  }

  function canSavePreferences() {
    return !busy && connected && canChange && !byId("feedback-form").hidden && upgradeChosen();
  }

  function updatePreferences() {
    const contract = product === "contract_review";
    byId("btn-feedback").disabled = !canSavePreferences();
    byId("style-hint").hidden = contract || captionStyle.value === "speakers";
    if (contract) showText("depth-hint", DEPTH_HINTS[reviewDepth.value]);
    byId("cap-hint").hidden = !upgradeChosen();
    if (byId("cap-hint").hidden) return;
    const tooLow = namedPrice !== null && budget.valueAsNumber < namedPrice;
    byId("cap-hint").classList.toggle("warning", tooLow);
    showText("cap-hint", tooLow
      ? `The lowest ${contract ? "full clause review" : "offer with names"} is ${credits(namedPrice)}. You can change the brief only once.`
      : "This one-time change replaces your brief. Harbor will remember it after a restart.");
  }

  async function feedback() {
    const contract = product === "contract_review";
    const data = await apiPost("/api/feedback", contract
      ? { product: "contract_review", mode: "full", cap: budget.valueAsNumber }
      : { mode: "speakers", cap: budget.valueAsNumber });
    clearDecision();
    recall(data);
    const cap = credits(data.decision.effective_rule.cap);
    outcome(data.mutated ? "Harbor saved your preferences in Cognee" : "Harbor already remembers these preferences",
      `${contract ? "A full clause review is" : "Speaker names are"} required within ${cap}. Restart Harbor to test its memory, or search again.`);
  }

  async function restart() {
    const contract = product === "contract_review";
    const lastQuery = searched || "contract review";
    const data = await apiPost("/api/restart-buyer");
    clearDecision();
    showText("process-change", `Restart · PID ${data.old_pid} → ${data.new_pid}`);
    if (data.cutoff) return disconnected();
    if (!data.recalled) throw new Error("Recall failed", { cause: data.recall_error });
    // The restart recall covers captions. For contracts, the new buyer recalls its contract memory too.
    const recalled = contract ? await apiPost("/api/ask", { query: lastQuery }) : data.recalled;
    if (contract && !recalled.decision) throw new Error("Recall failed", { cause: recalled });
    recall(recalled);
    const rule = recalled.decision.effective_rule;
    const source = canChange ? (contract ? "your contract brief" : "the workshop brief") : "your correction";
    const need = {
      speakers: "speaker names", basic: "basic captions", full: "a full clause review", scan: "a quick risk scan",
    }[rule.mode];
    outcome("Harbor remembered your preferences",
      `After restarting, Harbor found ${source} in Cognee. It will look for ${need} within ${credits(rule.cap)}. Search again to see the matches.`);
  }

  async function changeAccess(enable) {
    const data = await apiPost("/api/cognee-access", { connected: enable });
    if (!data.connected) return disconnected();
    connected = true;
    clearDecision();
    memoryStatus("Memory connected", "ready");
    outcome("Memory reconnected", "Harbor can check seller offers against your rules again.");
  }

  async function askBuild() {
    const data = await apiPost("/api/build-answer");
    const answer = byId("build-answer");
    answer.hidden = false;
    answer.replaceChildren(
      element("strong", data.question),
      element("p", data.answer),
      element("p", `Entire checkpoint ${data.checkpoint_id} · ${data.dataset_name} · ${data.timing_ms} ms · PID ${data.pid}`)
    );
  }

  function showFailure(action, error) {
    const data = error.cause;
    const code = data?.reason_code;
    showText("problem", code ? `${code} · ${data.message}` : "The server did not return a usable response.");
    if (code === "memory_disconnected") return disconnected(action === "buy" || action === "test");
    if (action === "build") {
      showText("build-answer", "The saved build decision is unavailable. Try again later.");
      return;
    }
    clearDecision();
    if (code === "conflicting_correction") {
      outcome("Harbor already has a correction", "You can change the brief once per demo. Search again to check your saved preferences.");
      return;
    }
    if (code === "not_loaded") {
      memoryStatus("Waiting for setup", "off");
      outcome("Memory isn’t ready", "The marketplace needs access to Cognee before Harbor can place an order.");
      return;
    }
    if (action === "state" || action === "cutoff" || action === "restore" || action === "test") {
      connected = null;
      byId("responses").hidden = byId("btn-retry").hidden = false;
      byId("btn-test").hidden = byId("btn-restore").hidden = true;
    }
    memoryStatus("Check connection", "off");
    const message = {
      buy: "Harbor couldn’t confirm the order. Check its status before ordering again.",
      feedback: "Harbor couldn’t confirm your correction. Search again to check your saved rules.",
      restart: "Harbor couldn’t confirm the rules after restarting. Search again to check memory.",
      search: "Harbor couldn’t check the directory and your rules. Try searching again.",
    };
    outcome(code === "memory_busy" ? "Harbor is busy" : "Harbor couldn’t finish",
      message[action] || "Check the connection to the server and try again.");
  }

  function controls() {
    for (const control of document.querySelectorAll("form input, button[id]")) control.disabled = busy;
    byId("btn-search").disabled = query.disabled = busy || !connected;
    byId("btn-buy").disabled = busy || !selected || !connected;
    byId("btn-feedback").disabled = !canSavePreferences();
    build.disabled = busy || !connected;
    for (const radio of catalog.querySelectorAll("input")) {
      radio.disabled = busy || Boolean(radio.closest(".rejected, .unscored"));
    }
  }

  // Measure what the buyer waited, including network time, without guessing
  // the server's progress. Only the final duration is announced to readers.
  function startMemoryTimer(action) {
    const start = performance.now();
    const tick = () => showText("progress-time", `${((performance.now() - start) / 1000).toFixed(1)} s elapsed`);
    tick();
    const timer = setInterval(tick, 100);
    return () => {
      clearInterval(timer);
      const ms = performance.now() - start;
      const elapsed = ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
      showText("progress-time", "");
      showText("duration", `${action === "restart" ? "Restart" : "Save"} · ${elapsed} elapsed`);
    };
  }

  async function run(action, operation) {
    if (busy) return;
    busy = true;
    controls();
    showText("problem", "");
    const button = byId(`btn-${action === "state" ? "retry" : action}`);
    button.setAttribute("aria-busy", "true");
    const timed = action === "feedback" || action === "restart";
    const label = button.textContent;
    let finishTimer;
    const pending = {
      buy: "Checking the selected tier and placing your order…",
      restart: "Restarting Harbor…",
      feedback: "Saving your preferences…",
      cutoff: "Disconnecting Harbor’s memory…",
      restore: "Reconnecting Harbor’s memory…",
      test: "Asking Harbor to buy without memory…",
    };
    if (pending[action]) {
      outcome(pending[action], "");
      if (timed) {
        const restarting = action === "restart";
        button.textContent = restarting ? "Restarting…" : "Saving…";
        showText("explanation", restarting
          ? "Starting a brand-new process and reloading Harbor’s Cognee memory…"
          : "Writing your rule into Cognee graph memory…");
        finishTimer = startMemoryTimer(action);
      }
      byId("outcome").scrollIntoView({ block: "nearest" });
    }
    if (action === "build") showText("build-answer", "Looking up the build decision…");
    try {
      await operation();
    } catch (error) {
      showFailure(action, error);
    } finally {
      finishTimer?.();
      if (timed) button.textContent = label;
      button.removeAttribute("aria-busy");
      busy = false;
      controls();
      if (action !== "state" && action !== "build") {
        if (document.activeElement === document.body) byId("task-title").focus({ preventScroll: true });
        byId("outcome").scrollIntoView({ block: "nearest" });
      } else if (action === "build" && !build.disabled) {
        build.focus({ preventScroll: true });
      }
    }
  }

  query.addEventListener("input", () => {
    query.setCustomValidity(query.value.trim() ? "" : "Enter a search term.");
    if ((searched || product) && query.value.trim() !== searched) {
      showLanding();
      controls();
    }
  });
  byId("search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run("search", search);
  });
  byId("btn-buy").addEventListener("click", () => run("buy", buy));
  byId("btn-change").addEventListener("click", () => editPreferences(true));
  byId("btn-cancel").addEventListener("click", () => {
    editPreferences(false);
    byId("btn-change").focus();
  });
  byId("caption-style").addEventListener("change", updatePreferences);
  byId("review-depth").addEventListener("change", updatePreferences);
  budget.addEventListener("input", updatePreferences);
  byId("feedback-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (canSavePreferences()) run("feedback", feedback);
  });
  byId("btn-restart").addEventListener("click", () => run("restart", restart));
  byId("btn-cutoff").addEventListener("click", () => run("cutoff", () => changeAccess(false)));
  byId("btn-restore").addEventListener("click", () => run("restore", () => changeAccess(true)));
  byId("btn-test").addEventListener("click", () => run("test", async () => {
    await apiPost("/api/buy", { test_cutoff: true });
    await loadState();
  }));
  byId("btn-retry").addEventListener("click", () => run("state", loadState));
  build.addEventListener("click", () => run("build", askBuild));
  byId("btn-download").addEventListener("click", () => {
    if (!lastOrder) return;
    const link = document.createElement("a");
    const review = Boolean(lastOrder.review_text);
    link.href = URL.createObjectURL(review
      ? new Blob([lastOrder.review_text], { type: "text/plain;charset=utf-8" })
      : new Blob([lastOrder.vtt], { type: "text/vtt;charset=utf-8" }));
    link.download = `harbor-${lastOrder.seller_id}-${lastOrder.mode}${review ? "-review.txt" : ".vtt"}`;
    link.click();
    URL.revokeObjectURL(link.href);
    showText("download-label", "Download requested");
    clearTimeout(downloadNotice);
    downloadNotice = setTimeout(() => {
      showText("download-label", review ? "Download review" : "Download .vtt");
    }, 1600);
  });

  run("state", loadState);
})();
