"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  const query = byId("query");
  const chatInput = byId("chat-input");
  const RULE_LABELS = {
    speakers: "Speaker names required", basic: "Basic captions", full: "Full clause review", scan: "Quick risk scan",
    organic: "Organic produce required", any: "Conventional or organic produce",
  };
  const NEEDS = {
    speakers: "speaker names", basic: "basic captions", full: "a full clause review", scan: "a quick risk scan",
    organic: "organic produce", any: "conventional or organic produce",
  };
  const LOGOS = {
    corner: "/static/logos/corner.svg",
    greenleaf: "/static/logos/greenleaf.svg",
    harvest: "/static/logos/harvest.svg",
    valley: "/static/logos/valley.svg",
  };
  const build = byId("btn-build");
  const catalog = byId("catalog");
  const isGroceries = (kindOrProduct) => kindOrProduct === "groceries" || kindOrProduct === "grocery_basket";
  const credits = (amount) => `${amount} credit${amount === 1 ? "" : "s"}`;
  const money = (amount, kindOrProduct) => (isGroceries(kindOrProduct) ? `$${amount}` : credits(amount));
  const distance = (tenths) => `${(tenths / 10).toFixed(1)} mi`;
  const buyLabel = (kindOrProduct) => (isGroceries(kindOrProduct)
    ? "Ask 💡House to buy groceries"
    : kindOrProduct === "contract_review" ? "Ask 💡House to buy a review" : "Ask 💡House to buy captions");
  const briefLabel = (kind) => (kind === "groceries"
    ? "grocery brief"
    : kind === "contract_review" ? "contract brief" : "workshop brief");
  const defaultHeadline = byId("headline").textContent;
  const defaultDescription = byId("description").textContent;
  let product = null;
  let connected = null;
  let busy = false;
  let selected = null;
  let searched = "";
  let lastOrder = null;
  let downloadNotice;
  let namedPrice = null;
  // The budget the chat read for the offers on screen. Buy sends it back so the
  // server re-ranks with the same limit; it can only tighten the remembered cap.
  let searchedBudget = null;
  // Sellers the conversation excluded. Buy sends them back; they only narrow the choice.
  let searchedExclude = [];
  // Grocery list and organic filter from the chat; Buy and voice read-back send them back.
  let searchedItems = null;
  let searchedLine = null;
  // While 💡House waits for an answer to its clarifying question.
  let chatPending = null;
  // Talk to 💡House. The loop (voice.js) listens and speaks; this page decides what a turn means,
  // and the server enforces every guard on buying by voice.
  const Voice = globalThis.HarborVoice;
  let voice = null;
  let voiceOffer = false;      // 💡House asked “Should I buy it?” about the tier on screen
  let voiceChallenge = null;   // { id, asks } while 💡House waits for the spoken read-back
  let voiceProblem = "";       // what 💡House says when a voice turn failed
  const VOICE_STATES = {
    off: "Voice is off.",
    listening: "Listening… say “stop listening” to end.",
    thinking: "Thinking…",
    speaking: "💡House is speaking. Speak to interrupt.",
    muted: "💡House is reading back the purchase. The mic is muted.",
    unsupported: "This browser can’t recognize speech (Firefox, for example), so type to 💡House instead.",
  };
  const MAX_TURNS = 4;
  const MAX_CHAT_CHARS = 600;
  const SLOT_LABELS = {
    product: {
      captions: "Captions", contract_review: "Contract review", groceries: "Groceries",
      not_offered: "Not offered here", not_mentioned: "No product named",
    },
    caption_style: { basic: "Basic captions", speakers: "Speaker names", not_mentioned: "Style not mentioned" },
    contract_depth: { quick_scan: "Quick scan", full_review: "Full review", not_mentioned: "Depth not mentioned" },
    lasting: { lasting: "Lasting preference", just_this_time: "Just this order", not_stated: "Not said if lasting" },
  };
  const LAYERS = { session: "Session memory", note: "Note", long_term: "Long-term memory", pinned: "Pinned" };
  // Pinned notes: a fast copy of every permanent note. A new conversation starts from them.
  let pinnedView = null;
  let sessionNotes = [];
  let greeting = null;

  // The lighthouse avatar (lighthouse.js, a module) takes its pose from this page event:
  // idle, listening, thinking, telling, or speaking (💡House's voice).
  function avatar(state) {
    if (typeof CustomEvent !== "function" || !document.dispatchEvent) return;
    document.dispatchEvent(new CustomEvent("harbor-state", { detail: state }));
  }
  // The server issues the conversation id. It stays in this tab only (sessionStorage), so a
  // refresh or a 💡House restart recalls the conversation, and a new tab starts a new one.
  const CONVERSATION_KEY = "harbor-conversation";

  function conversationId() {
    try {
      return sessionStorage.getItem(CONVERSATION_KEY);
    } catch {
      return null;
    }
  }

  function keepConversation(id) {
    try {
      if (id) sessionStorage.setItem(CONVERSATION_KEY, id);
      else sessionStorage.removeItem(CONVERSATION_KEY);
    } catch {
      // Storage blocked: the conversation still works until the page reloads.
    }
    byId("btn-new-chat").hidden = !id;
  }

  // Format at the view boundary. Server messages and old Cognee records can
  // contain the original name. Never edit their text or the buyer's request.
  function displayText(text) {
    return String(text ?? "").replace(/\b(?:Harbor|[Ll]ight ?[Hh]ouse)\b/g, "💡House");
  }

  function visual(text) {
    const span = document.createElement("span");
    span.setAttribute("aria-hidden", "true");
    span.textContent = text;
    return span;
  }

  function setText(node, text) {
    const visible = displayText(text);
    const control = /^(BUTTON|H[1-6])$/.test(node.tagName);
    if (!visible.includes("💡House")) {
      node.textContent = visible;
      if (control) node.removeAttribute("aria-label");
    } else if (control) {
      node.setAttribute("aria-label", visible.replaceAll("💡House", "LightHouse"));
      node.replaceChildren(visual(visible));
    } else {
      const parts = visible.split("💡House");
      node.textContent = parts.shift();
      for (const rest of parts) {
        const name = document.createElement("span");
        name.setAttribute("role", "img");
        name.setAttribute("aria-label", "LightHouse");
        name.append(visual("💡House"));
        node.append(name, rest);
      }
    }
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    setText(node, text);
    return node;
  }

  function showText(id, text) {
    const node = byId(id);
    node.hidden = !text;
    setText(node, text);
  }

  function memoryStatus(text, state = "") {
    setText(byId("memory-status"), text);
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
    byId("rules").hidden = byId("rule-history").hidden = byId("testing").hidden = true;
    showText("source", "");
    const contract = kind === "contract_review";
    const grocery = kind === "groceries";
    byId("style-label").textContent = grocery ? "Produce" : contract ? "Review depth" : "Caption style";
    byId("budget-label").textContent = grocery ? "Budget per week" : "Budget per order";
    showMemoryPins();
    if (grocery) {
      showText("headline", "Get this week's groceries delivered.");
      showText("description", "Compare weekly store flyers, apply your produce rules and budget, and place a sealed delivery order.");
    } else if (contract) {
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
    searchedBudget = null;
    searchedExclude = [];
    searchedItems = null;
    searchedLine = null;
    namedPrice = null;
    voiceOffer = false;
    voiceChallenge = null;
  }

  function shownPrice(tier) {
    return isGroceries(tier?.deliverable_kind) && tier.quote
      ? { week: tier.quote.week, total: tier.quote.total }
      : {};
  }

  function choose(tier) {
    selected = tier;
    byId("choice").hidden = false;
    showText("choice-title", tier.selected ? "💡House’s pick" : "Your selection");
    const priceText = isGroceries(tier.deliverable_kind)
      ? `${money(tier.quote.total, tier.deliverable_kind)} delivered`
      : money(tier.credits, tier.deliverable_kind);
    showText("choice-info", `${tier.company} · ${tier.label} · ${priceText}`);
    setText(byId("btn-buy"), buyLabel(tier.deliverable_kind));
  }

  function storeLogo(sellerId) {
    const src = LOGOS[sellerId];
    if (!src) return null;
    const img = document.createElement("img");
    img.className = "logo";
    img.setAttribute("src", src);
    img.setAttribute("alt", "");
    return img;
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
    if (isGroceries(tier.deliverable_kind)) {
      const store = tier.store ?? {};
      const dist = distance(store.distance_tenths ?? 0);
      if (!tier.quote) {
        row.classList.add("unscored");
        radio.setAttribute("aria-label", `${tier.company}, ${tier.label}, ${dist}, $${store.delivery} delivery`);
        label.append(radio, element("span", `${tier.label} · ${dist}`), element("strong", `$${store.delivery} delivery`));
        row.append(label, element("span", "Not scored"));
        return row;
      }
      const q = tier.quote;
      const itemsCount = `${q.items.length}/${q.items.length + q.missing.length} items`;
      const summary = `${tier.label} · ${itemsCount} · $${q.subtotal} + $${q.delivery} delivery = $${q.total} · ${dist}`;
      radio.setAttribute("aria-label", `${tier.company}, ${summary}`);
      radio.addEventListener("change", () => choose(tier));
      label.append(radio, element("span", summary), element("strong", `$${q.total}`));
      row.append(label, element("span", tier.eligible ? tier.status_label : "Not eligible"));
      if (!tier.eligible) {
        row.classList.add("rejected");
        const reason = element("p", `Rejected · ${tier.status_label}`);
        reason.className = "reason";
        row.append(reason);
      } else if (tier.exclusion_reason) {
        row.append(element("p", tier.exclusion_reason));
      }
      return row;
    }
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
    const profile = document.createElement("div");
    profile.className = "agent-card";
    profile.id = `agent-${first.seller_id}`;
    const toggle = disclosure("Agent Card", profile);
    toggle.className = "link";
    toggle.setAttribute("aria-label", `Agent Card for ${first.company}`);
    const logo = storeLogo(first.seller_id);
    if (logo) {
      header.append(logo, element("h3", first.company), toggle);
    } else {
      const initial = element("span", first.company.slice(0, 1));
      initial.dataset.tone = String(first.company.codePointAt(0) % 4);
      initial.setAttribute("aria-hidden", "true");
      header.append(initial, element("h3", first.company), toggle);
    }
    const cardTitle = `${first.service} · ${first.deliverable_kind} · A2A Agent Card`;
    const cardLogo = storeLogo(first.seller_id);
    if (cardLogo) {
      const cardHead = document.createElement("div");
      cardHead.className = "agent-card-head";
      cardHead.append(cardLogo, element("strong", cardTitle));
      profile.append(cardHead);
    } else {
      profile.append(element("strong", cardTitle));
    }
    if (first.store) {
      profile.append(element("p", `${distance(first.store.distance_tenths)} away · $${first.store.delivery} delivery`));
    }
    for (const tier of tiers) {
      profile.append(element("p", `${tier.record_id} · ${tier.description} (${tier.tags.join(", ")})`));
    }
    profile.append(
      element("p", "💡House checks this card through the broker before it sends a sealed order."),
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

  // The buyer's own words, exactly as Cognee kept them with the note or the rule version.
  function saidText(said) {
    if (!said?.words) return "";
    const at = clock(said.at);
    return `“${said.words}” (your words${at ? `, ${at}` : ""})`;
  }

  function reasonOf(record) {
    return record?.reason ? saidText({ words: record.reason.words, at: record.reason.said_at }) : "";
  }

  // What 💡House remembers is read-only: the buyer teaches 💡House in the chat or by voice.
  function recall(data) {
    const decision = data.decision;
    showProduct(decision.product ?? "captions");
    memoryStatus("Memory connected", "ready");
    showProof(data);
    const brief = decision.rules.find((record) => record.kind === "brief");
    const history = decision.rules.filter((record) => record.kind === "feedback");
    const rule = decision.effective_rule;
    // Every saved rule is a new version in Cognee; 💡House follows the latest one.
    const latest = history.length ? history[history.length - 1] : brief;
    byId("rule").hidden = true;
    byId("rules").hidden = false;
    showText("style", RULE_LABELS[rule.mode]);
    showText("budget", product === "groceries"
      ? `$${rule.cap} a week, delivery included` : `Up to ${credits(rule.cap)}`);
    showText("rule-reason", reasonOf(latest));
    showText("source", ruleSource(brief, history, product));
    byId("rule-versions").replaceChildren(
      ...[brief, ...history].reverse().map((record) => versionRow(record, record === latest, product)));
    byId("rule-history").hidden = false;
    byId("testing").hidden = false;
    showMemoryPins();
  }

  function versionRow(record, current, kind) {
    const row = document.createElement("li");
    if (current) row.className = "current";
    const head = element("span", record.kind === "brief"
      ? `${record.record_id} · your ${briefLabel(kind)}`
      : `v${record.version}${record.saved_at ? ` · ${clock(record.saved_at)}` : ""}`);
    head.className = "version";
    const limit = kind === "groceries"
      ? `$${record.cap} a week, delivery included` : `up to ${credits(record.cap)}`;
    row.append(head, element("p", `${RULE_LABELS[record.mode]}, ${limit}`));
    const why = reasonOf(record);
    if (why) {
      const words = element("p", why);
      words.className = "reason";
      row.append(words);
    }
    if (current) {
      const follows = element("p", "💡House follows this one.");
      follows.className = "meta";
      row.append(follows);
    }
    return row;
  }

  // The pinned notes for this product, read-only here; Unpin lives under What 💡House noted.
  function showMemoryPins() {
    const pins = (pinnedView?.pins ?? []).filter((pin) => pin.product === product);
    byId("memory-pin-list").replaceChildren(...pins.map((pin) => {
      const row = document.createElement("li");
      row.append(element("p", pin.content));
      const why = saidText(pin.said);
      if (why) {
        const words = element("p", why);
        words.className = "reason";
        row.append(words);
      }
      return row;
    }));
    byId("memory-pins").hidden = !pins.length;
  }

  function clock(savedAt) {
    if (!savedAt) return "";
    const time = new Date(savedAt);
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(time.getHours())}:${pad(time.getMinutes())}`;
  }

  // "Your correction v2 (replaced v1 from 17:02). History in Cognee: B1 · v1 17:02 · v2 17:05."
  function ruleSource(brief, history, kind) {
    const briefName = briefLabel(kind);
    if (!history.length) {
      return `From your ${briefName} (${brief.record_id}) in Cognee. 💡House follows your latest rule and keeps the history.`;
    }
    const latest = history[history.length - 1];
    const previous = history[history.length - 2];
    const replaced = previous
      ? `replaced v${previous.version}${previous.saved_at ? ` from ${clock(previous.saved_at)}` : ""}`
      : `replaced your ${briefName} ${brief.record_id}`;
    const versions = history.map((record) => `v${record.version}${record.saved_at ? ` ${clock(record.saved_at)}` : ""}`);
    return `Your correction v${latest.version} (${replaced}). History in Cognee: ${[brief.record_id, ...versions].join(" · ")}.`;
  }

  function downloadLabel(order) {
    if (order?.receipt_text) return "Download receipt";
    if (order?.review) return "Download review";
    return "Download .vtt";
  }

  function showOrder(order, example = false) {
    clearTimeout(downloadNotice);
    byId("captions").hidden = !order && !example;
    byId("receipt").hidden = !order;
    const logoUrl = order ? LOGOS[order.seller_id] : null;
    const receiptLogo = byId("receipt-logo");
    byId("caption-icon").hidden = Boolean(logoUrl);
    receiptLogo.hidden = !logoUrl;
    if (logoUrl) {
      receiptLogo.setAttribute("src", logoUrl);
      receiptLogo.setAttribute("alt", "");
    } else {
      receiptLogo.removeAttribute("src");
    }
    showText("caption-heading", order ? "Delivered captions" : "Sample captions");
    lastOrder = order;
    const cues = byId("cues");
    cues.replaceChildren();
    cues.hidden = !order || Boolean(order.review) || Boolean(order.basket);
    byId("review").hidden = true;
    byId("basket").hidden = true;
    showText("download-label", downloadLabel(order));
    byId("btn-download").hidden = !order;
    byId("sample").hidden = !example;
    byId("order-proof").hidden = !order;
    byId("no-order").hidden = Boolean(order);

    if (!order) {
      showText("caption-info", "A WebVTT file pairs each line with its start and end time.");
      return;
    }
    const sellerLabel = order.company || order.seller_name;
    showText("protection", `Only 💡House and ${sellerLabel} can read the order and receipt. The broker forwards them without the keys.`);
    if (order.basket) {
      showBasket(order);
    } else if (order.review) {
      showText("caption-info", `Delivered by ${order.seller_name} · ${credits(order.credits)}`);
      showReview(order);
    } else {
      showText("caption-info", `Delivered by ${order.seller_name} · ${credits(order.credits)}`);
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
    }

    const { connection, sealed_message: sealed } = order.badges;
    showText("tls", `Buyer to broker ${connection.hop1_tls} · Broker to seller ${connection.hop2_tls}`);
    showText("probe", `A separate handshake probe with the same settings reported groups ${connection.hop1_group} / ${connection.hop2_group}.`);
    showText("sealed", `AES-256-GCM seals the order and receipt end to end. The broker has no message keys. Relay time ${sealed.relay_elapsed_ms} ms.`);
    showText("ciphertext", `Ciphertext prefix ${sealed.order_prefix_b64} · Order ${sealed.order_ciphertext_bytes} bytes · Receipt ${sealed.receipt_ciphertext_bytes} bytes`);
  }

  function showBasket(order) {
    const basket = order.basket;
    const store = order.company || order.seller_name;
    const modeLabel = order.mode === "organic" ? "Organic produce" : "Conventional produce";
    showText("caption-heading", `Week ${basket.week} delivery from ${store}`);
    showText("caption-info", `${modeLabel} · ${basket.lines.length} items · $${basket.total} delivered`);
    showText("basket-caption", `Week ${basket.week} delivery from ${store}`);
    byId("basket-body").replaceChildren(...basket.lines.map(([item, price]) => {
      const row = document.createElement("tr");
      row.append(element("td", item), element("td", `$${price}`));
      return row;
    }));
    const deliveryRow = document.createElement("tr");
    const deliveryHead = element("th", "Delivery fee");
    deliveryHead.setAttribute("scope", "row");
    deliveryRow.append(deliveryHead, element("td", `$${basket.delivery}`));
    const totalRow = document.createElement("tr");
    totalRow.className = "basket-total";
    const totalHead = element("th", "Total");
    totalHead.setAttribute("scope", "row");
    totalRow.append(totalHead, element("td", `$${basket.total}`));
    byId("basket-foot").replaceChildren(deliveryRow, totalRow);
    byId("basket").hidden = false;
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
    if (tested) setText(byId("btn-test"), buyLabel(tested));
    if (refused) {
      const spent = tested === "groceries" ? "$0" : "0 credits";
      outcome("💡House refused to buy", `Without your rules in Cognee, 💡House stopped before contacting a seller. It spent ${spent}.`);
    } else {
      outcome("💡House’s memory is disconnected", tested
        ? "💡House can’t check your rules. Try a purchase to see what happens."
        : "Reconnect memory to search for sellers and compare offers.");
    }
  }

  async function readResponse(response) {
    const data = await response.json();
    if (data.run) showText("runtime", `Run ${data.run} · 💡House PID ${data.pid ?? data.new_pid ?? "unavailable"}`);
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
    showReader(state.intent);
    if (!connected) return disconnected();
    showLanding();
    memoryStatus("Memory enabled", "ready");
  }

  async function search() {
    clearDecision();
    outcome("Finding available sellers…", "💡House is checking the live directory for matching services.");
    const data = await apiPost("/api/ask", { query: query.value.trim() });
    showSearch(data);
  }

  function showSearch(data) {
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
      if (tiers.every((tier) => tier.deliverable_kind === "grocery_basket")) {
        showProduct("groceries");
        showText("rule", "Grocery memory isn't loaded, so these stores are listed but not scored.");
      } else if (tiers.every((tier) => tier.deliverable_kind === "contract_review")) {
        showProduct("contract_review");
        showText("rule", "The contract brief and seller bulletin haven’t been loaded into Cognee. 💡House needs both to score offers and buy.");
      } else {
        showProduct("captions");
        showText("rule", "The workshop brief and seller bulletin haven’t been loaded into Cognee. 💡House needs both to score offers and buy.");
      }
      outcome(`${sellers} online`, "These sellers published their prices on their Agent Cards. Set up memory to compare matches and order.");
      return;
    }

    recall(data);
    const pick = data.decision.selected;
    if (!pick) {
      outcome("No tier meets your preferences", "💡House ruled out every offer. See the reasons below each tier.");
      return;
    }
    choose(pick);
    const asked = data.job.request_budget
      ? ` You asked to spend at most ${money(data.job.request_budget, product)}.` : "";
    const rationale = product === "groceries"
      ? "💡House picked the best list match, then the lowest delivered total that fits your rules."
      : "💡House picked the lowest price that fits your rules.";
    outcome(`💡House recommends ${pick.company}`,
      `${sellers} online · ${tiers.length} tier${tiers.length === 1 ? "" : "s"}. ${rationale}${asked}`);
  }

  function showReader(info) {
    if (!info) return;
    showText("chat-reader", info.parser === "gemini-decision-2"
      ? "Gemini Decision 2 reads your request. A number parser reads the budget."
      : `${info.reason} A number parser reads the budget.`);
  }

  function say(who, text, extra = [], memory = null) {
    const log = byId("chat-log");
    const row = document.createElement("li");
    row.className = `msg from-${who}`;  // not "harbor": that class is the lighthouse illustration
    let author = who === "you" ? "You" : "💡House";
    if (memory) {
      // A memory confirmation names its layer, and says plainly when the write failed.
      row.classList.add("memory", memory.ok ? "saved" : "failed");
      author = `💡House · ${LAYERS[memory.layer] ?? "Memory"}${memory.ok ? "" : " · not saved"}`;
    }
    row.append(element("span", author), element("p", text), ...extra);
    log.append(row);
    log.hidden = false;
    while (log.children.length > 20) log.firstElementChild.remove();
    log.scrollTop = log.scrollHeight;
  }

  // 💡House's server sends these only after Cognee confirmed the write (or reports the failure).
  function confirmMemory(items) {
    for (const item of items ?? []) say("harbor", item.text, [], { layer: item.layer, ok: item.ok });
  }

  function showNotes(session, pins) {
    if (pins) pinnedView = pins;
    if (session) sessionNotes = session.notes ?? [];
    const rows = [...(pinnedView?.pins ?? []).map(pinRow), ...sessionNotes.map(noteRow)];
    byId("notes-list").replaceChildren(...rows);
    byId("notes").hidden = !rows.length;
    showMemoryPins();
  }

  function pinRow(pin) {
    const row = document.createElement("li");
    row.className = `note pinned ${pin.kind}`;
    const kind = element("span", pin.kind === "rule" ? "Pinned rule" : "Pinned preference");
    kind.className = "kind";
    const meta = element("p", pin.rule
      ? "Your latest rule in 💡House’s long-term memory. New conversations start with it."
      : "In 💡House’s long-term memory. New conversations start with it.");
    meta.className = "meta";
    const said = saidText(pin.said);
    const words = element("p", said);
    words.className = "reason";
    words.hidden = !said;
    const actions = document.createElement("div");
    actions.className = "note-actions";
    const button = element("button", "Unpin");
    button.type = "button";
    button.className = "secondary";
    button.dataset.action = "unpin";
    button.disabled = busy || !connected;
    button.addEventListener("click", () => run("unpin", () => unpin(pin)));
    actions.append(button);
    row.append(kind, element("p", pin.content), words, meta, actions);
    return row;
  }

  // Unpinning happens only on this click. A pinned rule goes back to the brief, history kept.
  async function unpin(pin) {
    say("you", `Unpin: ${pin.content}`);
    const payload = { pin_id: pin.id };
    const sessionId = conversationId();
    if (sessionId) payload.session_id = sessionId;
    const data = await apiPost("/api/chat/unpin", payload);
    confirmMemory(data.chat.confirmations);
    showNotes(null, data.chat.pins);
    voice?.say(data.chat.spoken);
  }

  // A new conversation reads the pinned notes first (one small file on the server) and greets with them.
  async function loadPins() {
    const data = await apiPost("/api/chat/pins", {});
    const reply = data.chat;
    greeting = reply.greeting;
    showNotes(null, reply.pins);
    if (reply.greeting) say("harbor", reply.greeting);
    else if (reply.notice) say("harbor", reply.notice, [], { layer: "pinned", ok: false });
  }

  function noteRow(note) {
    const row = document.createElement("li");
    row.className = `note ${note.kind}`;
    const kind = element("span", note.kind === "rule" ? "Rule" : "Preference");
    kind.className = "kind";
    const meta = element("p", `Confidence ${note.confidence.toFixed(2)} · helpful ${note.helpful} · harmful ${note.harmful}`);
    meta.className = "meta";
    row.append(kind, element("p", note.content), meta);
    if (note.permanent) {
      const done = element("p", "Permanent: saved to 💡House’s long-term memory.");
      done.className = "permanent";
      row.append(done);
      return row;
    }
    if (!note.usable) {
      const hint = element("p", "Rated harmful or below 75% confidence, so 💡House won’t use it or make it permanent.");
      hint.className = "hint";
      row.append(hint);
    }
    const actions = document.createElement("div");
    actions.className = "note-actions";
    for (const [action, label] of [["helpful", "Helpful"], ["harmful", "Harmful"], ["permanent", "Make this a permanent rule"]]) {
      const button = element("button", label);
      button.type = "button";
      button.className = action === "permanent" ? "primary" : "secondary";
      button.dataset.action = action;
      button.dataset.usable = String(note.usable);
      button.disabled = busy || !connected || (action === "permanent" && !note.usable);
      button.addEventListener("click", () => run(action === "permanent" ? "permanent" : "note", () => rateNote(note, action)));
      actions.append(button);
    }
    row.append(actions);
    return row;
  }

  // Ratings and permanent rules happen only on these clicks; the model never writes memory.
  async function rateNote(note, action) {
    const sessionId = conversationId();
    if (!sessionId) return;
    if (action === "permanent") say("you", `Make this a permanent rule: ${note.content}`);
    const data = await apiPost("/api/chat/note", { session_id: sessionId, entry_id: note.id, action });
    confirmMemory(data.chat.confirmations);
    showNotes(data.chat.session, data.chat.pins);
    voice?.say(data.chat.spoken);
    if (action === "permanent") await resumeConversation("permanent");
  }

  // Recall this tab's conversation from Cognee session memory and reapply its filters.
  async function resumeConversation(reason) {
    const sessionId = conversationId();
    if (!sessionId) return;
    const data = await apiPost("/api/chat/resume", { session_id: sessionId });
    const reply = data.chat;
    keepConversation(reply.session_id);
    showNotes(reply.session, reply.pins);
    if (!reply.filters) return;
    clearDecision();
    if (reason !== "permanent") say("harbor", reason === "restart" ? `💡House restarted. ${reply.reply}` : reply.reply);
    query.value = reply.query;
    showSearch(data);
    searchedBudget = reply.budget;
    searchedExclude = reply.exclude ?? [];
    searchedItems = reply.items ?? null;
    searchedLine = reply.line ?? null;
    voiceOffer = Boolean(data.decision?.selected);
    if (reason === "restart") voice?.say(reply.spoken);
  }

  function newConversation() {
    keepConversation(null);
    chatPending = null;
    voiceOffer = false;
    voiceChallenge = null;
    showOptions(null);
    byId("chat-log").replaceChildren();
    byId("chat-log").hidden = true;
    sessionNotes = [];
    showNotes(null, null);
    chatInput.focus();
    if (connected) run("pins", loadPins);
  }

  // Show how 💡House read the message: which parser answered, how fast, and how sure it was.
  function readout(intent, activeProduct = null) {
    const { parser, slots } = intent;
    const slotProduct = slots.product.value;
    const kind = slotProduct !== "not_mentioned" ? slotProduct : (activeProduct ?? "captions");
    const grocery = kind === "groceries" || (slotProduct === "not_mentioned" && !activeProduct && intent.dollars?.status !== "none");
    const asked = grocery && intent.dollars ? intent.dollars : intent.budget;
    const shown = ["product"];
    if (slotProduct === "captions") shown.push("caption_style");
    if (slotProduct === "contract_review") shown.push("contract_depth");
    // Mention lasting or one-off only when the buyer said so or 💡House is unsure.
    if (slots.lasting && (slots.lasting.value !== "not_stated" || slots.lasting.confidence < intent.threshold)) {
      shown.push("lasting");
    }
    const parts = shown.map((name) => {
      const slot = slots[name];
      const how = slot.source === "you" ? "your answer"
        : slot.source === "gemini" ? `${Math.round(slot.confidence * 100)}% sure`
        : slot.confidence < intent.threshold ? "unsure" : "keyword match";
      return `${SLOT_LABELS[name][slot.value]} (${how})`;
    });
    if (grocery && intent.line === "organic") {
      parts.push("Organic produce (keyword match)");
    }
    const quoted = asked.text && asked.text !== "your answer" ? `, “${asked.text}”` : "";
    parts.push(asked.value ? `Budget ${money(asked.value, grocery ? "groceries" : kind)} (number parser${quoted})`
      : asked.status === "none" ? "No budget given" : "Budget unclear");
    const by = parser.name === "keywords" ? "keyword rules" : parser.label;
    const meta = element("p", `Read by ${by} in ${parser.latency_ms} ms · ${parts.join(" · ")}`);
    meta.className = "meta";
    if (!parser.notice) return [meta];
    const notice = element("p", parser.notice);
    notice.className = "notice";
    return [meta, notice];
  }

  function showOptions(clarify) {
    const box = byId("chat-options");
    box.replaceChildren(...(clarify?.options ?? []).map((option) => {
      const button = element("button", option.label);
      button.type = "button";
      button.className = "secondary";
      button.addEventListener("click", () => {
        if (busy || !chatPending) return;
        const pending = chatPending;
        say("you", option.label);
        run("chat", () => chat(pending.turns, { ...pending.resolved, [clarify.slot]: option.value }));
      });
      return button;
    }));
    box.hidden = !box.children.length;
  }

  async function chat(turns, resolved = {}) {
    clearDecision();
    showOptions(null);
    const payload = { message: turns[0] };
    if (turns.length > 1) payload.replies = turns.slice(1);
    if (Object.keys(resolved).length) payload.resolved = resolved;
    const sessionId = conversationId();
    if (sessionId) payload.session_id = sessionId;
    const data = await apiPost("/api/chat", payload);
    const reply = data.chat;
    const spoken = { text: reply.spoken };
    keepConversation(reply.session_id);
    say("harbor", reply.reply, readout(reply.intent, reply.filters?.product));
    confirmMemory(reply.confirmations);
    showNotes(reply.session, reply.pins);
    if (reply.status === "clarify") {
      chatPending = { turns, resolved };
      showOptions(reply.clarify);
      outcome("💡House has a question", "Answer in the chat. 💡House asks instead of guessing when it isn’t sure.");
      return spoken;
    }
    chatPending = null;
    if (reply.status === "not_offered") {
      outcome("No seller offers that here", "💡House can buy workshop captions, a contract review or groceries.");
      return spoken;
    }
    // Show the canonical search 💡House ran, so the buyer can see and refine it.
    query.value = reply.query;
    showSearch(data);
    searchedBudget = reply.budget;
    searchedExclude = reply.exclude ?? [];
    searchedItems = reply.items ?? null;
    searchedLine = reply.line ?? null;
    // 💡House's spoken reply ends with “Should I buy it?” when it has a pick.
    voiceOffer = Boolean(data.decision?.selected);
    return spoken;
  }

  function sendChat() {
    const text = chatInput.value.trim();
    if (!text || busy || !connected) return;
    chatInput.value = "";
    say("you", text);
    // With voice on, 💡House also speaks its reply to a typed message.
    chatTurn(text).then((reply) => voice?.say(reply?.text));
  }

  // One message to 💡House, typed or spoken. An answer to 💡House's question joins its turns.
  function chatTurn(text) {
    let turns = [text];
    let resolved = {};
    if (chatPending && chatPending.turns.length < MAX_TURNS
        && [...chatPending.turns, text].join("").length <= MAX_CHAT_CHARS) {
      turns = [...chatPending.turns, text];
      resolved = chatPending.resolved;
    }
    return run("chat", () => chat(turns, resolved));
  }

  function narrowing() {
    const limit = searchedBudget ? { budget: searchedBudget } : {};
    if (searchedExclude.length) limit.exclude = searchedExclude;
    if (searchedItems?.length) limit.items = searchedItems;
    if (searchedLine) limit.line = searchedLine;
    return limit;
  }

  async function buy() {
    if (!selected?.eligible || !connected || query.value.trim() !== searched) return;
    voiceChallenge = null;  // a tap settles it: no spoken confirmation can follow
    const data = await apiPost("/api/buy", { query: searched, offer_id: selected.record_id, ...narrowing(), ...shownPrice(selected) });
    showPurchase(data);
    if (data.order) {
      const order = data.order;
      voice?.say(order.basket
        ? `Bought ${order.seller_name}, ${order.basket.total} dollars delivered.`
        : `Bought ${order.seller_name}, ${credits(order.credits)}.`);
    }
  }

  function showPurchase(data) {
    clearOffers();
    recall(data);
    const order = data.order;
    if (!order) {
      outcome("💡House refused the order", "Your tier is no longer available or doesn’t meet the saved rules. Search again to see current offers.");
      return;
    }
    showOrder(order);
    const cheapest = data.decision.offers.find((offer) => offer.eligible);
    if (order.basket) {
      const store = order.company || order.seller_name;
      const reason = cheapest?.record_id === order.offer_id
        ? "This was the best list match and lowest delivered total that met your rules."
        : "You chose this store over 💡House’s top match.";
      outcome(`💡House ordered from ${store} for $${order.basket.total}`,
        `${reason} Week ${order.basket.week}: ${order.basket.lines.length} items plus $${order.basket.delivery} delivery. 💡House checked every line against the store’s card.`);
      return;
    }
    const reason = cheapest?.record_id === order.offer_id
      ? "This was the lowest price that met your rules."
      : "You chose this tier over a cheaper match.";
    outcome(`💡House hired ${order.seller_name} for ${credits(order.credits)}`,
      `${reason} ${order.review
        ? `${order.review.findings.length} findings, ${order.review.counts.high} high risk. 💡House checked every finding against its own run of the same rules.`
        : order.mode === "speakers" ? "The file includes speaker names." : "The basic captions don’t identify speakers."}`);
  }

  // --- Talk to 💡House ---------------------------------------------------------------

  function showVoiceState(state, info = {}) {
    const key = state === "speaking" && info.muted ? "muted" : state;
    const node = byId("voice-state");
    node.dataset.state = key;
    setText(node, VOICE_STATES[key]);
    const on = state !== "off" && state !== "unsupported";
    const button = byId("btn-voice");
    button.setAttribute("aria-pressed", String(on));
    setText(button, on ? "Stop talking" : "Talk to 💡House");
    if (!on) voiceChallenge = null;
    avatar(on ? state : "idle");
    controls();
  }

  function setupVoice() {
    const Recognition = Voice?.recognitionCtor(globalThis);
    if (!Recognition || !globalThis.speechSynthesis || !globalThis.SpeechSynthesisUtterance) {
      showVoiceState("unsupported");
      return;
    }
    voice = Voice.createLoop({
      Recognition,
      synth: globalThis.speechSynthesis,
      Utterance: globalThis.SpeechSynthesisUtterance,
      onTurn: voiceTurn,
      onState: showVoiceState,
      // The live transcript shows in the chat box until 💡House takes the turn.
      onTranscript: (text, final) => {
        chatInput.value = final ? "" : displayText(text);
      },
      onError: (code) => say("harbor", code === "not-allowed" || code === "service-not-allowed"
        ? "💡House can’t use the microphone because permission was denied. Type to 💡House instead."
        : `Voice stopped (${code}). Type to 💡House, or click Talk to 💡House to try again.`),
    });
    showVoiceState("off");
  }

  function toggleVoice() {
    if (!voice) return;
    if (voice.state !== "off") {
      voice.stop("Okay, I stopped listening.");
      return;
    }
    if (!connected || busy) return;
    const remembered = greeting && !conversationId() ? `${greeting} ` : "";
    if (voice.start()) {
      voice.say(voiceOffer ? "I'm listening. Should I buy the tier on screen?" : `I'm listening. ${remembered}What do you need?`);
    }
  }

  // A spoken turn: confirm a read-back, answer “Should I buy it?”, or chat as if typed.
  async function voiceTurn(text) {
    say("you", text);
    if (busy) return { text: "One moment, I’m still working on your last request." };
    if (!connected) return { text: "LightHouse’s memory is disconnected, so I can’t search or buy right now." };
    const kind = Voice.classify(text);
    if (kind === "permanent") {
      const line = "Making a rule permanent needs your tap: use Make this a permanent rule under What 💡House noted.";
      say("harbor", line);
      return { text: line };
    }
    voiceProblem = "";
    let reply;
    // A turn that names no seller can't confirm anything: the buyer moved on, so it goes to the
    // chat. A yes, a no, or any seller name goes to the server, which checks the exact phrase.
    const movedOn = voiceChallenge && kind === "other"
      && !text.toLowerCase().includes(voiceChallenge.seller.toLowerCase());
    if (movedOn) voiceChallenge = null;
    if (voiceChallenge) {
      reply = await run("voice", () => confirmByVoice(text));
    } else if (voiceOffer && kind === "yes") {
      reply = await run("voice", () => readBack("", 1));
    } else if (voiceOffer && kind === "no") {
      voiceOffer = false;
      const line = "Okay, I won’t buy it. Tell me what to change, or tap Buy later.";
      say("harbor", line);
      return { text: line };
    } else {
      reply = await chatTurn(text);
    }
    return reply ?? { text: voiceProblem };
  }

  // 💡House reads back the exact seller, tier and price, with the mic muted while it speaks.
  async function readBack(lead, asks) {
    const sessionId = conversationId();
    if (!selected?.eligible || !sessionId || query.value.trim() !== searched) {
      voiceOffer = false;
      const line = "Tap Buy to confirm the tier on screen.";
      say("harbor", line);
      return { text: line };
    }
    const data = await apiPost("/api/voice/challenge", { session_id: sessionId, query: searched, offer_id: selected.record_id, ...narrowing() });
    const line = `${lead}${data.voice.spoken}`;
    say("harbor", line);
    if (data.status === "challenge") {
      voiceChallenge = { id: data.voice.challenge_id, seller: data.voice.seller, asks };
      return { text: line, mute: true };
    }
    voiceOffer = data.status === "tap";  // above the voice cap the tier stays ready for a tap
    return { text: line };
  }

  // The server checks the transcript against its challenge and buys only if every guard passes.
  async function confirmByVoice(text) {
    const challenge = voiceChallenge;
    voiceChallenge = null;
    const data = await apiPost("/api/voice/confirm", {
      session_id: conversationId(), challenge_id: challenge.id, transcript: text.slice(0, 300),
    });
    const spoken = data.voice.spoken;
    if (data.status === "bought" || data.status === "refused") {
      showPurchase(data);
      say("harbor", spoken);
      return { text: spoken };
    }
    if (data.status === "expired" && challenge.asks < 3) {
      return readBack(`${spoken} I’ll ask again. `, challenge.asks + 1);
    }
    if (data.voice.code === "negated") voiceOffer = false;
    say("harbor", spoken);
    return { text: spoken };
  }

  async function restart() {
    const priorProduct = product;
    const fallback = priorProduct === "groceries" ? "groceries" : "contract review";
    const lastQuery = searched || fallback;
    const narrow = narrowing();
    const data = await apiPost("/api/restart-buyer");
    clearDecision();
    showText("process-change", `Restart · PID ${data.old_pid} → ${data.new_pid}`);
    if (data.cutoff) return disconnected();
    if (!data.recalled) throw new Error("Recall failed", { cause: data.recall_error });
    // The restart recall covers captions. For other products, the new buyer recalls its product memory too.
    const other = Boolean(priorProduct && priorProduct !== "captions");
    const recalled = other ? await apiPost("/api/ask", { query: lastQuery, ...narrow }) : data.recalled;
    if (other && !recalled.decision) throw new Error("Recall failed", { cause: recalled });
    recall(recalled);
    const rule = recalled.decision.effective_rule;
    const latest = recalled.decision.rules.filter((record) => record.kind === "feedback").pop();
    const source = latest
      ? `your correction v${latest.version}`
      : (priorProduct === "captions" || !priorProduct ? "the workshop brief" : `your ${briefLabel(priorProduct)}`);
    const limit = priorProduct === "groceries"
      ? `$${rule.cap} a week, delivery included` : credits(rule.cap);
    outcome("💡House remembered your preferences",
      `After restarting, 💡House found ${source} in Cognee. It will look for ${NEEDS[rule.mode]} within ${limit}. Search again to see the matches.`);
    // The new process recalls this tab's conversation from Cognee session memory too.
    await resumeConversation("restart");
  }

  async function changeAccess(enable) {
    const data = await apiPost("/api/cognee-access", { connected: enable });
    if (!data.connected) return disconnected();
    connected = true;
    clearDecision();
    memoryStatus("Memory connected", "ready");
    outcome("Memory reconnected", "💡House can check seller offers against your rules again.");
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
    const conversation = ["chat", "resume", "note", "permanent", "voice", "unpin", "pins"].includes(action);
    voiceProblem = code ? `I couldn’t finish: ${data.message}` : "I couldn’t reach the server.";
    if (action === "chat") {
      chatPending = null;
      showOptions(null);
      say("harbor", code ? `I couldn’t finish: ${data.message}` : "I couldn’t reach the server.",
        data?.chat?.intent ? readout(data.chat.intent, data?.chat?.filters?.product) : []);
    }
    if (conversation) confirmMemory(data?.chat?.confirmations);
    if (conversation && !data?.chat?.confirmations?.length && action !== "chat") {
      say("harbor", code ? `I couldn’t finish: ${data.message}` : "I couldn’t reach the server.");
    }
    if (code === "invalid_session") {
      newConversation();
      say("harbor", "💡House couldn’t continue that conversation, so this is a new one. Send your request again.");
    }
    showText("problem", code ? `${code} · ${data.message}` : "The server did not return a usable response.");
    if (code === "memory_disconnected") return disconnected(action === "buy" || action === "test" || action === "voice");
    // A note, a recall or a voice step that failed leaves the offers on screen; the thread says what failed.
    if (["note", "permanent", "resume", "voice", "unpin", "pins"].includes(action)) return;
    if (action === "build") {
      showText("build-answer", "The saved build decision is unavailable. Try again later.");
      return;
    }
    clearDecision();
    if (code === "too_many_corrections") {
      outcome("💡House’s rule history is full", "This demo run keeps up to 20 versions of each rule. Start a new run to keep teaching 💡House.");
      return;
    }
    if (code === "not_loaded") {
      memoryStatus("Waiting for setup", "off");
      outcome("Memory isn’t ready", "The marketplace needs access to Cognee before 💡House can place an order.");
      return;
    }
    if (action === "state" || action === "cutoff" || action === "restore" || action === "test") {
      connected = null;
      byId("responses").hidden = byId("btn-retry").hidden = false;
      byId("btn-test").hidden = byId("btn-restore").hidden = true;
    }
    memoryStatus("Check connection", "off");
    const message = {
      buy: "💡House couldn’t confirm the order. Check its status before ordering again.",
      restart: "💡House couldn’t confirm the rules after restarting. Search again to check memory.",
      search: "💡House couldn’t check the directory and your rules. Try searching again.",
      chat: "💡House couldn’t finish your request. Try again in the chat.",
    };
    outcome(code === "memory_busy" ? "💡House is busy" : "💡House couldn’t finish",
      message[action] || "Check the connection to the server and try again.");
  }

  function controls() {
    for (const control of document.querySelectorAll("form input, button[id]")) control.disabled = busy;
    byId("btn-search").disabled = query.disabled = busy || !connected;
    byId("btn-chat").disabled = chatInput.disabled = busy || !connected;
    for (const button of byId("chat-options").querySelectorAll("button")) button.disabled = busy || !connected;
    for (const button of byId("notes-list").querySelectorAll("button")) {
      button.disabled = busy || !connected || (button.dataset.action === "permanent" && button.dataset.usable !== "true");
    }
    byId("btn-buy").disabled = busy || !selected || !connected;
    // Voice can always be switched off; switching it on needs a connected, idle 💡House.
    byId("btn-voice").disabled = !voice || (voice.state === "off" && (busy || !connected));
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
    // Note ratings and the conversation recall have no button of their own.
    const button = byId(`btn-${action === "state" ? "retry" : action}`);
    button?.setAttribute("aria-busy", "true");
    const timed = action === "restart" || action === "permanent";
    const label = button?.textContent;
    let finishTimer;
    const pending = {
      buy: "Checking the selected tier and placing your order…",
      restart: "Restarting 💡House…",
      cutoff: "Disconnecting 💡House’s memory…",
      restore: "Reconnecting 💡House’s memory…",
      test: "Asking 💡House to buy without memory…",
      chat: "Reading your message…",
      resume: "Recalling this conversation…",
      permanent: "Making the note permanent…",
    };
    if (pending[action]) {
      outcome(pending[action], "");
      if (timed) {
        const restarting = action === "restart";
        if (button) setText(button, restarting ? "Restarting…" : "Saving…");
        showText("explanation", restarting
          ? "Starting a brand-new process and reloading 💡House’s Cognee memory…"
          : action === "permanent"
            ? "Cognee improve() is distilling this note into 💡House’s long-term memory. This can take a minute…"
            : "Writing into 💡House’s memory…");
        finishTimer = startMemoryTimer(action);
      }
      byId("outcome").scrollIntoView({ block: "nearest" });
    }
    if (action === "build") showText("build-answer", "Looking up the build decision…");
    const talks = ["chat", "note", "permanent", "resume", "voice", "unpin", "pins"].includes(action);
    if (talks) avatar("thinking");
    let value;
    try {
      value = await operation();
    } catch (error) {
      showFailure(action, error);
    } finally {
      if (talks && voice?.state !== "listening") avatar("telling");
      finishTimer?.();
      if (timed && button) setText(button, label);
      button?.removeAttribute("aria-busy");
      busy = false;
      controls();
      if (talks) {
        // Keep the conversation going: focus a quick answer, else the message box.
        const next = byId("chat-options").querySelector("button") ?? chatInput;
        if (document.activeElement === document.body && !next.disabled) next.focus({ preventScroll: true });
      } else if (action !== "state" && action !== "build") {
        if (document.activeElement === document.body) byId("task-title").focus({ preventScroll: true });
        byId("outcome").scrollIntoView({ block: "nearest" });
      } else if (action === "build" && !build.disabled) {
        build.focus({ preventScroll: true });
      }
    }
    return value;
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
  byId("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    sendChat();
  });
  chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendChat();
    }
  });
  byId("btn-buy").addEventListener("click", () => run("buy", buy));
  byId("btn-restart").addEventListener("click", () => run("restart", restart));
  byId("btn-cutoff").addEventListener("click", () => run("cutoff", () => changeAccess(false)));
  byId("btn-restore").addEventListener("click", () => run("restore", () => changeAccess(true)));
  byId("btn-test").addEventListener("click", () => run("test", async () => {
    await apiPost("/api/buy", { test_cutoff: true });
    await loadState();
  }));
  byId("btn-retry").addEventListener("click", () => run("state", loadState));
  byId("btn-voice").addEventListener("click", toggleVoice);
  byId("btn-new-chat").addEventListener("click", () => {
    if (!busy) newConversation();
  });
  build.addEventListener("click", () => run("build", askBuild));
  byId("btn-download").addEventListener("click", () => {
    if (!lastOrder) return;
    const link = document.createElement("a");
    const receipt = Boolean(lastOrder.receipt_text);
    const review = Boolean(lastOrder.review_text);
    const content = receipt ? lastOrder.receipt_text : review ? lastOrder.review_text : lastOrder.vtt;
    const mime = receipt || review ? "text/plain;charset=utf-8" : "text/vtt;charset=utf-8";
    const suffix = receipt ? "-receipt.txt" : review ? "-review.txt" : ".vtt";
    link.href = URL.createObjectURL(new Blob([content], { type: mime }));
    link.download = `harbor-${lastOrder.seller_id}-${lastOrder.mode}${suffix}`;
    link.click();
    URL.revokeObjectURL(link.href);
    showText("download-label", "Download requested");
    clearTimeout(downloadNotice);
    downloadNotice = setTimeout(() => {
      showText("download-label", downloadLabel(lastOrder));
    }, 1600);
  });

  setupVoice();
  // After the state loads, a tab that already had a conversation recalls it from session memory.
  run("state", loadState).then(() => {
    keepConversation(conversationId());
    if (connected && conversationId()) run("resume", () => resumeConversation("refresh"));
    else if (connected) run("pins", loadPins);
  });
})();
