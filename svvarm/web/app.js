const $ = (s) => document.querySelector(s),
  main = $("#main");
const staticReplay = document.documentElement.dataset.replay === "static";
const stateURL = staticReplay ? "./state.json" : "/state";
const benchmarkURL = staticReplay ? "./benchmark.json" : "/benchmark";
const esc = (x) =>
  String(x).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const num = (x) => x.toLocaleString("en-US");
const get = async (path) => {
  const r = await fetch(path);
  if (!r.ok) throw Error(r.status);
  return r.json();
};
let replayRecords;
async function searchEvents(q) {
  if (!staticReplay) return get("/search?q=" + encodeURIComponent(q));
  replayRecords ??= get("./memory.json").catch((error) => {
    replayRecords = undefined;
    throw error;
  });
  const query = q.slice(0, 200).toLowerCase();
  return (await replayRecords)
    .filter((r) =>
      [r.agent, r.topic, r.upstream, r.body].join(" ").toLowerCase().includes(query),
    )
    .slice(0, 60);
}
let state,
  selected = 0,
  revision = "",
  poll,
  request = 0;
const page = () => location.hash.slice(1) || "monitor";
function intro(title, caption, facts = []) {
  return (
    '<div class="line intro"><div><h1>' +
    title +
    "</h1><p>" +
    caption +
    '</p></div><div class="facts">' +
    facts
      .map(
        ([tag, n]) =>
          "<div><span>" + tag + "</span><b>" + num(n) + "</b></div>",
      )
      .join("") +
    "</div></div>"
  );
}
function chart(a) {
  const focus = a ? [...new Set(a.records.map((e) => e.agent))] : [];
  const others = state.agents.filter((n) => !focus.includes(n));
  const points = new Map();
  // Keep the selected evidence path legible as the inbox selection changes.
  focus.forEach((name, i) =>
    points.set(name, [
      focus.length === 1 ? 350 : 100 + (i * 500) / (focus.length - 1),
      160 + Math.sin(i * 4.8) * 72,
    ]),
  );
  others.forEach((n, i) => {
    let x = 36 + (i % 13) * 52 + (Math.floor(i / 13) % 2) * 19,
      y = 24 + Math.floor(i / 13) * 39;
    if (
      focus.some(
        (t) => Math.hypot(x - points.get(t)[0], y - points.get(t)[1]) < 30,
      )
    )
      y += 26;
    points.set(n, [x, y]);
  });
  function edge(u, v, cls) {
    if (!points.has(u) || !points.has(v)) return "";
    const [x, y] = points.get(u),
      [w, z] = points.get(v),
      mid = (x + w) / 2;
    return (
      '<path class="' +
      cls +
      '" d="M' +
      x +
      " " +
      y +
      " C" +
      mid +
      " " +
      y +
      " " +
      mid +
      " " +
      z +
      " " +
      w +
      " " +
      z +
      '"/>'
    );
  }
  let s =
    '<svg viewBox="0 0 710 326" role="img" aria-label="Agents linked by alert evidence">';
  state.alerts.forEach((b) =>
    b.records.slice(1).forEach((e, i) => {
      s += edge(b.records[i].agent, e.agent, "bgline");
    }),
  );
  others.forEach((n) => {
    const [x, y] = points.get(n);
    s +=
      '<circle class="agent" cx="' +
      x +
      '" cy="' +
      y +
      '" r="4"><title>' +
      esc(n) +
      "</title></circle>";
  });
  focus.slice(1).forEach((n, i) => (s += edge(focus[i], n, "arc")));
  focus.forEach((n, i) => {
    const [x, y] = points.get(n),
      label = esc(n.length > 15 ? n.slice(0, 13) + "…" : n),
      w = Math.min(165, label.length * 9 + 26);
    s +=
      '<g transform="translate(' +
      x +
      " " +
      y +
      ')"><circle r="16" fill="#476542" class="pulse"/><circle class="focus" r="9" stroke="#183323" stroke-width="3"/><rect class="focus" rx="6" x="' +
      -w / 2 +
      '" y="18" width="' +
      w +
      '" height="29"/><text class="route" text-anchor="middle" y="37">' +
      label +
      "</text></g>";
  });
  if (!a)
    s +=
      '<text x="355" y="163" text-anchor="middle" fill="#d5e6d9">Waiting for a shared discovery</text>';
  return s + "</svg>";
}
function recordDetails(r) {
  const fields = [
    ["Scope", r.scope],
    ["Objective", r.objective],
    ["Resources", r.resources?.join(", ")],
    ["Dependencies", r.dependencies?.join(", ")],
    [
      "Assumptions",
      Object.entries(r.assumptions || {})
        .map(([k, v]) => k + " = " + v)
        .join(", "),
    ],
    ["Completion checks", r.completion_checks?.join(" · ")],
    ["Reason", r.reason],
    ["Evidence", r.evidence],
    ["Supersedes", r.supersedes && "#" + r.supersedes],
    ["Superseded by", r.superseded_by && "#" + r.superseded_by],
  ];
  return fields
    .filter(([, value]) => value)
    .map(
      ([label, value]) => "<small>" + label + " · " + esc(value) + "</small>",
    )
    .join("");
}
function drawSelection() {
  const a = state.alerts.find((x) => x.id === selected) || state.alerts[0];
  selected = a?.id;
  $("#graph").innerHTML = chart(a);
  document.querySelectorAll(".item").forEach((b) => {
    b.classList.toggle("active", +b.dataset.id === selected);
    b.setAttribute("aria-pressed", +b.dataset.id === selected);
  });
  $("#evidence").innerHTML = a
    ? '<div class="line"><h2>Evidence trail</h2><span class="pill">Alert #' +
      a.id +
      " → " +
      esc(a.recipient) +
      '</span></div><div class="cards">' +
      a.records
        .map(
          (r) =>
            '<article class="panel"><div class="line"><span class="eyebrow">' +
            ({
              discovery: "Discovery",
              link: "Forwarding link",
              intent: "Planned work",
              decision: "Decision",
              verified_fix: "Verified fix",
              constraint: "Constraint",
              failed_approach: "Failed approach",
            }[r.kind] || "Report") +
            '</span><span class="label">#' +
            r.id +
            "</span></div><b>" +
            esc(r.agent) +
            "</b><p>" +
            esc(r.body) +
            "</p>" +
            recordDetails(r) +
            "</article>",
        )
        .join("") +
      '</div><div class="notice"><b>' +
      esc(a.category) +
      " · " +
      esc(a.recipient) +
      "</b><p>" +
      esc(a.message) +
      "</p><small>" +
      esc([a.source, a.trigger, a.delivered, a.outcome && "Outcome " + a.outcome,
           a.acknowledged ? "Seen" : "Unread", !a.active && "Withdrawn"].filter(Boolean).join(" · ")) +
      "</small></div>"
    : "";
}
function monitor() {
  const c = state.counts;
  main.innerHTML =
    intro(
      "Swarm monitor",
      state.synthetic
        ? "Synthetic print project · Saved Savant review"
        : "Local project · Refreshes every 2 seconds",
      [
        ["Agents", c.agents],
        ["Events", c.events],
        ["Open plans", c.intents],
        ["Unread", c.alerts],
      ],
    ) +
    '<div class="grid"><section class="map"><div class="line"><h2>Agent network</h2><span class="label">' +
    (state.synthetic ? "100 simulated agents" : "Recent activity") +
    '</span></div><div id="graph"></div><div class="line"><div class="legend"><span><i class="dot"></i>Selected route</span><span><i class="dot" style="background:#829b8f"></i>Other agents</span></div><small>Evidence → recipient</small></div></section>' +
    '<section class="panel"><div class="line"><h2>Routed alerts</h2><span class="count">' +
    state.alerts.length +
    ' shown</span></div><div class="list">' +
    (state.alerts
      .map(
        (a) =>
          '<button class="item" data-id="' +
          a.id +
          '"><div class="line"><b>' +
          esc(a.recipient) +
          "</b><span>" +
          (a.acknowledged ? "Handled" : esc(a.category)) +
          " · #" +
          a.id +
          "</span></div><p>" +
          esc(a.message) +
          "</p></button>",
      )
      .join("") ||
      '<p class="empty">No active alerts. Announce a plan through MCP to receive relevant discoveries.</p>') +
    '</div></section></div><section class="trail" id="evidence" aria-live="polite"></section>';
  document.querySelectorAll(".item").forEach(
    (b) =>
      (b.onclick = () => {
        selected = +b.dataset.id;
        drawSelection();
      }),
  );
  drawSelection();
}
async function memory() {
  main.innerHTML =
    intro(
      "Shared memory",
      "Search project events, including closed plans and links.",
    ) +
    '<input type="search" aria-label="Search memory" placeholder="Search topics, agents, messages or evidence…"><section class="panel"><div class="line"><h2>Event log</h2><small>Latest 60 matches</small></div><div id="rows"></div></section>';
  const field = $("input"),
    rows = $("#rows");
  async function search() {
    const q = field.value;
    const events = await searchEvents(q);
    if (q !== field.value) return;
    rows.innerHTML =
      events
        .map(
          (r) =>
            '<div class="record"><span>#' +
            r.id +
            "</span><b>" +
            esc(r.agent) +
            "</b><span>" +
            esc(r.kind) +
            " · " +
            esc(r.topic) +
            (r.active ? "" : " · closed") +
            "</span><p>" +
            esc(r.body) +
            "</p>" +
            recordDetails(r) +
            "</div>",
        )
        .join("") || '<p class="empty">No matching project events.</p>';
  }
  field.oninput = search;
  await search();
}
async function benchmark() {
  const reports = await get(benchmarkURL);
  if (page() !== "benchmark") return;
  const names = {
    recent: "Recent history",
    rag: "One-pass BM25",
    trace: "Follow channel IDs",
    full: "Full archive",
  };
  main.innerHTML =
    intro("Routing benchmark", "Savant 1.4 · Synthetic comparison · Seed 37", [
      ["Agents", 100],
      ["Events", 6000],
      ["Plans", 24],
      ["Mismatches", 12],
    ]) +
    '<section class="panel scroll"><table><thead><tr><th>Input strategy</th><th>Reports</th><th>Input tokens</th><th>Evidence</th><th>Correct alerts</th><th>False alerts</th><th>Time</th></tr></thead><tbody>' +
    reports
      .map(
        (r) =>
          "<tr><td><strong>" +
          names[r.method] +
          "</strong></td><td>" +
          num(r.visible) +
          "</td><td>" +
          num(r.usage.prompt_tokens) +
          "</td><td>" +
          r.covered +
          '/12</td><td><span class="bar"><i style="width:' +
          100 * r.grade.recall +
          '%"></i></span>' +
          r.grade.tp +
          "/12</td><td>" +
          r.grade.fp +
          "</td><td>" +
          r.seconds +
          "s</td></tr>",
      )
      .join("") +
    "</tbody></table></section>" +
    '<div class="notice"><b>Following the channel IDs matched the full archive.</b><p>Both recovered all 12 routes in this run. The structured links make it possible to trace each plan back to a publisher. Svvarm can also do this locally without a model.</p></div>' +
    '<section class="trail"><div class="line"><h2>How scoring works</h2></div><div class="cards"><article class="panel"><b>Find the affected agent</b><p>Each of the last 24 plans reads a forwarded value. Only half expect the wrong unit. All earlier plans are closed.</p></article><article class="panel"><b>Show the complete chain</b><p>A hit requires the right recipient and all three visible event IDs. Duplicate, unsupported and incorrect alerts count against precision.</p></article><article class="panel"><b>Read the limits</b><p>One saved provider call per strategy. Evidence counts complete chains in the input. The score does not assess wording or prove a failure was prevented.</p></article></div></section><div class="trail"><a class="action" href="' + benchmarkURL + '" download="svvarm-results.json">Download run data ↓</a></div>';
}
async function connect() {
  if (staticReplay) {
    main.innerHTML =
      intro("Connect agents locally", "Use Codex, Antigravity or Claude Code with a shared project database.") +
      '<section class="panel padding"><h2>Run Svvarm in your workspace</h2><p>The public replay shows a fictional project. To connect your own agents, follow the setup in the <a href="https://github.com/0xStruct/svvarm#connect-local-agents">Svvarm repository</a>.</p><pre>uv run svvarm init\nuv run svvarm check</pre></section>';
    return;
  }
  const configs = await get("/config");
  if (page() !== "connect") return;
  main.innerHTML =
    intro(
      "Connect agents",
      "Use different agent names with the same local SQLite file.",
    ) +
    '<div class="stack"><div class="panel padding"><h2>Project configuration</h2><p>These entries target the directory where this viewer was started. Run <code>svvarm init</code> to create missing configs. Merge the entries into any existing host files. Run <code>svvarm check</code> to verify the Codex and Antigravity launchers, then enable Svvarm inside each host.</p>' +
    Object.entries(configs)
      .map(([k, v]) => "<b>" + esc(k) + "</b><pre>" + esc(v) + "</pre>")
      .join("") +
    '</div><div class="panel padding"><h2>Try a handoff</h2><p>Ask Antigravity or Claude Code to publish a discovery on <code>print/width</code> with unit <code>inches</code>. Ask Codex to announce an intent on the same topic with unit <code>mm</code>. Review the alert and citations in the tool response.</p><p>The default viewer shows a separate simulation. For your local project, run the following from its directory.</p><pre>svvarm dashboard --db .svvarm/memory.sqlite --port 8733</pre><p>Svvarm never reads chat histories. Connected hosts may send tool results to their own models. Share only project facts approved for those hosts.</p></div></div>';
}
async function load() {
  clearTimeout(poll);
  const id = ++request,
    target = page();
  try {
    const next = await get(stateURL);
    if (id !== request) return;
    state = next;
    $("#mode").textContent = state.synthetic
      ? "Synthetic replay"
      : "Local project";
    document
      .querySelectorAll("nav a")
      .forEach((a) => a.classList.toggle("active", a.hash === "#" + target));
    if (target === "benchmark") return await benchmark();
    if (target === "connect") return await connect();
    if (target === "memory") return await memory();
    const hash = JSON.stringify(state);
    if (hash !== revision || !$("#graph")) {
      revision = hash;
      monitor();
    }
    if (!state.synthetic) poll = setTimeout(load, 2000);
  } catch (err) {
    main.innerHTML =
      '<p class="empty">' + (staticReplay ? "The replay could not load. Reload to try again." : "Viewer disconnected. Check the local server and reload.") + '</p>';
    console.error(err);
  }
}
if (staticReplay) $("#footer").textContent = "Svvarm · Read-only synthetic replay";
window.onhashchange = load;
load();
