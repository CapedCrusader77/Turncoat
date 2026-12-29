"use strict";
// Recorded text is hostile. It only ever reaches the page through text nodes and dataset.
const data = JSON.parse(document.getElementById("data").textContent);
const view = document.getElementById("view");
const search = document.getElementById("search");
const CHUNK = 100;

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children); // strings become text nodes
  return node;
}

// ---- describing things

const count = (number, one, many = `${one}s`) => `${number.toLocaleString("en")} ${number === 1 ? one : many}`;
const span = Math.max(data.end - data.start, 0.001);
const percent = (time) => Math.min(100, Math.max(0, (100 * (time - data.start)) / span));
const seconds = (time) => `${(time - data.start).toFixed(3)} s`;
const PLACES = { connect: "", listen: "waiting on ", accept: "from " };
const kindOf = (event) =>
  event.type.startsWith("file") ? "file" : event.type in PLACES ? "connection" : "process";

function describe(event) {
  if (event.argv) return event.argv.join(" ");
  if (event.type === "file_rename") return `${event.path} → ${event.to_path}`;
  if (event.type === "file_link") return `${event.to_path} now leads to ${event.path}`;
  if (event.path) return event.real_path ? `${event.path} → ${event.real_path}` : event.path;
  if (event.type in PLACES) {
    const place = event.address || (event.family ? `an unnamed ${event.family} address` : "an unknown address");
    if (event.type === "listen" && event.port === 0) return `waiting on ${place}, any free port`;
    const udp = event.transport === "udp" ? " (UDP)" : "";
    return PLACES[event.type] + place + (event.port === undefined ? "" : `:${event.port}`) + udp;
  }
  if (event.type === "process_exit") {
    return event.signal ? `killed by ${event.signal}` : `exit code ${event.exit_code}`;
  }
  return `process ${event.proc}`;
}

function declared(action) {
  if (action.command) return action.command;
  if (action.argv) return action.argv.join(" ");
  if (action.host) return `${action.host}:${action.port}`;
  return action.path || "declared nothing";
}

for (const event of data.events) {
  event.kind = kindOf(event);
  event.text = [event.type, describe(event), event.proc, event.action, event.triggered_by?.action_id, data.reasons[event.why]].join(" ").toLowerCase();
}

// ---- filters

const box = (name) => document.querySelector(`[name="${name}"]`).checked;

function matching() {
  const wanted = search.value.trim().toLowerCase();
  const shown = {};
  for (const name of ["certain", "likely", "unknown", "process", "file", "connection"]) shown[name] = box(name);
  const library = box("library");
  return data.events.filter(
    (event) =>
      shown[event.status] && shown[event.kind] && (library || !event.library) && (!wanted || event.text.includes(wanted)),
  );
}

// ---- lists that stay quick however long they are

function fill(container, items, render) {
  let next = 0;
  const more = el("button", "more");
  const add = () => {
    more.remove();
    const refocus = next > 0;
    const first = next;
    for (const item of items.slice(next, next + CHUNK)) container.append(render(item));
    next += CHUNK;
    if (next < items.length) {
      more.textContent = `Show more, ${(items.length - next).toLocaleString("en")} left`;
      container.append(more);
    }
    if (refocus && container.children[first]) {
      container.children[first].tabIndex = -1;
      container.children[first].focus();
    }
  };
  more.addEventListener("click", add);
  add();
  return container;
}

// What happened, and whether it worked.
function outcome(event) {
  const text = el("span", "mono", describe(event));
  if (event.ok !== true && event.type !== "process_exit") {
    text.append(el("span", "soft", event.ok === null ? " (result unknown)" : ` (failed: ${event.error})`));
  }
  return text;
}

function eventLine(event) {
  const line = el("li", "event", el("span", "when", seconds(event.time)), el("span", "what", event.type.replace("_", " ")));
  line.append(outcome(event));
  if (event.triggered_by) line.append(el("span", "soft", ` triggered by ${event.triggered_by.action_id}: ${event.triggered_by.reason}`));
  return line;
}

function evidence(events) {
  const groups = new Map();
  for (const event of events) {
    const key = `${event.status} ${event.why}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(event);
  }
  return fill(el("div", "detail"), [...groups.values()], (group) => {
    const why = el("p", "why", el("strong", "", group[0].status === "unknown" ? "not linked" : group[0].status));
    if (group[0].repeated) why.append(" (repeated touch)");
    why.append(`, ${group[0].rule}: ${data.reasons[group[0].why]}`);
    return el("div", "group", why, fill(el("ul", ""), group, eventLine));
  });
}

// ---- rows that open

const opened = new Set(); // keys of open rows, so a filter change does not close them

function openable(key, head, makeDetail) {
  head.type = "button";
  head.dataset.nav = "";
  const node = el("div", "row", head);
  const set = (open) => {
    head.setAttribute("aria-expanded", String(open));
    if (open) node.append(makeDetail());
    else if (node.children[1]) node.children[1].remove();
    if (open) opened.add(key);
    else opened.delete(key);
  };
  head.addEventListener("click", () => set(head.getAttribute("aria-expanded") !== "true"));
  set(opened.has(key));
  return node;
}

// ---- view one: what happened, in order

const QUIET = 0.5; // seconds between two entries that are worth pointing out
const FOLD = 3; // this many unexplained reads in a row share a line
const seen = new Set(data.events.map((event) => event.action).filter(Boolean));

function marker(kind) {
  return el("span", "spine", el("span", `dot ${kind}`));
}

// What the agent said, at the moments it said it.
function claimRow(item) {
  const action = item.action;
  const starts = item.order === 0;
  const head = el("div", "");
  if (starts) {
    head.append(el("strong", "", `${action.id} starts`), el("span", "soft", ` the agent logged ${action.type.replace("_", " ")}: `));
    head.append(el("span", "mono", declared(action)));
    if (!seen.has(action.id)) head.append(el("div", "missing", "No recorded activity could be linked to this action."));
  } else {
    head.append(el("strong", "", `${action.id} ends`));
    head.append(el("span", "soft", action.status ? ` the agent logged ${action.status}` : ""));
  }
  return el("div", "row claim", el("div", "moment", el("span", "when", seconds(item.time)), marker("action"), head));
}

// What the machine did. Opening it shows why it was linked, or why not.
function deedRow(event) {
  const owner = event.action ? `${event.action}, ${event.status}${event.repeated ? ", repeated" : ""}` : "not linked";
  const body = el("span", "", el("span", `badge ${event.status}`, owner), ` ${event.type.replace("_", " ")} `, outcome(event));
  const when = el("span", "when", seconds(event.time));
  const head = el("button", "head moment", when, marker(`${event.kind} ${event.status}`), body);
  return openable(`t ${event.seq}`, head, () => {
    const inside = el("div", "detail", el("p", "", `${event.rule}: ${data.reasons[event.why]}`));
    inside.append(el("p", "soft", `Process ${event.proc}.`));
    if (event.triggered_by) inside.append(el("p", "soft", `Triggered by ${event.triggered_by.action_id}: ${event.triggered_by.reason}`));
    return inside;
  });
}

function foldRow(group) {
  const head = el("button", "head moment", el("span", "when", seconds(group.time)), marker("file unknown"),
    el("span", "soft", `${count(group.fold.length, "file")} read that no action accounts for`));
  return openable(`f ${group.fold[0].seq}`, head, () => fill(el("div", "folded"), group.fold, deedRow));
}

// Long runs of reads nobody asked for, such as a program starting up, become one line each.
// Only reads: anything run, written, removed or contacted stays in sight.
function fold(items) {
  const folded = [];
  let run = [];
  const flush = () => {
    if (run.length >= FOLD) folded.push({ time: run[0].time, until: run[run.length - 1].time, fold: run.map((i) => i.event) });
    else folded.push(...run);
    run = [];
  };
  for (const item of items) {
    if (item.event && item.event.type === "file_open" && !item.event.action) run.push(item);
    else {
      flush();
      folded.push(item);
    }
  }
  flush();
  return folded;
}

function showTimeline(events, narrowed) {
  const shown = new Set(events.map((event) => event.action));
  const items = events.map((event) => ({ time: event.time, order: 1, event }));
  for (const action of data.actions) {
    if (narrowed && !shown.has(action.id)) continue;
    items.push({ time: action.start, order: 0, action });
    // Logs often round times down to the millisecond, so an action may end up to 1 ms later than it says.
    if (action.end !== null) items.push({ time: action.end, at: action.end + 0.001, order: 2, action });
  }
  items.sort((a, b) => (a.at ?? a.time) - (b.at ?? b.time) || a.order - b.order);
  const entries = [];
  let last = data.start;
  // Somebody searching wants to see what was found, not a count of it.
  for (const item of search.value.trim() ? items : fold(items)) {
    if (item.time - last > QUIET) entries.push({ gap: item.time - last });
    entries.push(item);
    last = item.until ?? item.time;
  }
  view.append(
    fill(el("div", "timeline"), entries, (item) => {
      if (item.gap) return el("p", "gap soft", `${item.gap.toFixed(1)} s later`);
      if (item.fold) return foldRow(item);
      return item.event ? deedRow(item.event) : claimRow(item);
    }),
  );
}

// ---- view two: what each action caused

function track(events, action) {
  const line = el("div", "track");
  if (action) {
    const band = el("div", "band");
    const end = action.end ?? data.end;
    band.style.left = `${percent(action.start)}%`;
    band.style.width = `${percent(end) - percent(action.start)}%`;
    band.dataset.tip = `${action.id} ran from ${seconds(action.start)} to ${action.end === null ? "an unknown time" : seconds(end)}`;
    line.append(band);
  }
  const bins = new Map();
  for (const event of events) {
    const key = `${event.kind} ${Math.round(percent(event.time) * 4)}`;
    if (!bins.has(key)) bins.set(key, []);
    bins.get(key).push(event);
  }
  for (const [first, ...others] of bins.values()) {
    const mark = el("div", `mark ${first.kind}`);
    mark.style.left = `calc(${percent(first.time)}% - 2px)`;
    const start = others.length ? `${count(others.length + 1, `${first.kind} event`)}, first: ` : "";
    mark.dataset.tip = `${seconds(first.time)}: ${start}${first.type.replace("_", " ")} ${describe(first)}`.slice(0, 200);
    line.append(mark);
  }
  return line;
}

function axis() {
  const scale = el("div", "scale");
  for (const share of [0, 0.5, 1]) {
    const tick = el("span", "", seconds(data.start + span * share));
    tick.style.left = `${100 * share}%`;
    tick.style.transform = `translateX(-${100 * share}%)`;
    scale.append(tick);
  }
  return el("div", "axis", el("div", ""), scale);
}

function actionRow(key, title, subtitle, events, action) {
  const name = el("div", "name", el("div", "", title), el("div", "soft mono", subtitle));
  return openable(key, el("button", "head", name, track(events, action)), () =>
    events.length ? evidence(events) : el("p", "detail soft", "No event to show here."),
  );
}

function showActions(events, narrowed) {
  const byAction = new Map(data.actions.map((action) => [action.id, []]));
  const unlinked = [];
  for (const event of events) (byAction.get(event.action) || unlinked).push(event);
  const rows = data.actions.filter((action) => !narrowed || byAction.get(action.id).length);
  view.append(axis());
  view.append(
    fill(el("div", ""), [...rows, null], (action) => {
      if (!action) return actionRow("", `Not linked: ${count(unlinked.length, "event")}`, "no action could be named", unlinked, null);
      const mine = byAction.get(action.id);
      const failed = action.status === "error" ? ", failed" : "";
      const title = `${action.id}, ${action.type.replace("_", " ")}${failed}: ${count(mine.length, "event")}`;
      return actionRow(`a ${action.id}`, title, declared(action), mine, action);
    }),
  );
}

// ---- view three: the process tree

const processes = new Map();
for (const event of data.events) {
  if (!processes.has(event.proc)) processes.set(event.proc, { id: event.proc, start: event.time, program: "", parent: null, link: null });
  const process = processes.get(event.proc);
  if (event.type === "process_start") process.parent = event.parent;
  if (event.type === "exec" && (event.ok || !process.program)) process.program = describe(event);
  if (event.kind === "process" && !process.link) process.link = event;
}

function showProcesses(events) {
  const mine = new Map();
  for (const event of events) {
    if (!mine.has(event.proc)) mine.set(event.proc, []);
    mine.get(event.proc).push(event);
  }
  // Keep every process with something to show, and the path down to it.
  const children = new Map([[null, []]]);
  const kept = new Set();
  for (const id of mine.keys()) {
    for (let at = processes.get(id); at && !kept.has(at.id); at = processes.get(at.parent)) kept.add(at.id);
  }
  for (const process of processes.values()) {
    if (!kept.has(process.id)) continue;
    const parent = processes.has(process.parent) ? process.parent : null;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent).push(process);
  }
  const branch = (process) => {
    const below = children.get(process.id) || [];
    const own = mine.get(process.id) || [];
    const link = process.link;
    const owner = link && link.action ? `${link.action}, ${link.status}` : "not linked";
    const title = el("div", "mono clip", process.program || "(same program as its parent)");
    const about = [process.id, seconds(process.start), owner, count(own.length, "event")];
    if (below.length) about.push(count(below.length, "child process", "child processes"));
    return openable(`p ${process.id}`, el("button", "head tree", title, el("div", "soft", about.join(", "))), () => {
      const inside = el("div", "detail");
      if (own.length) inside.append(evidence(own));
      if (below.length) inside.append(fill(el("div", ""), below, branch));
      if (!inside.children.length) inside.append(el("p", "soft", "No event to show here."));
      return inside;
    });
  };
  view.append(fill(el("div", ""), children.get(null), branch));
}

// ---- putting it together

function render() {
  const events = matching();
  const narrowed = search.value.trim() !== "" || ["certain", "likely", "unknown", "process", "file", "connection"].some((name) => !box(name));
  const hidden = box("library") ? 0 : data.events.filter((event) => event.library).length;
  document.getElementById("shown").textContent =
    `Showing ${events.length.toLocaleString("en")} of ${count(data.events.length, "event")}` +
    (hidden ? `. ${count(hidden, "library load")} hidden.` : ".");
  view.replaceChildren();
  const chosen = document.querySelector('[name="view"]:checked').value;
  if (chosen === "tree") showProcesses(events);
  else if (chosen === "actions") showActions(events, narrowed);
  else showTimeline(events, narrowed);
}

let timer = 0;
document.getElementById("controls").addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(render, 80);
});
document.getElementById("controls").addEventListener("submit", (event) => event.preventDefault());

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const typing = event.target === search;
  if (event.key === "/" && !typing) {
    event.preventDefault();
    search.focus();
  } else if (event.key === "Escape" && typing) {
    search.value = "";
    render();
  } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    if (event.target.type === "radio") return;
    const stops = [...view.querySelectorAll("[data-nav]")];
    const here = stops.indexOf(event.target);
    const next = stops[here + (event.key === "ArrowDown" ? 1 : -1)];
    if (here < 0 && !typing) return;
    event.preventDefault();
    if (typing) stops[0]?.focus();
    else if (next) next.focus();
    else if (event.key === "ArrowUp") search.focus();
  } else if ((event.key === "ArrowRight" || event.key === "ArrowLeft") && "nav" in event.target.dataset) {
    const open = event.target.getAttribute("aria-expanded") === "true";
    if (open !== (event.key === "ArrowRight")) event.target.click();
  }
});

const tip = el("div", "tip");
document.addEventListener("pointerover", (event) => {
  const text = event.target.dataset?.tip;
  if (!text) return tip.remove();
  tip.textContent = text;
  document.body.append(tip);
  tip.style.left = `${Math.max(8, Math.min(event.clientX + 12, innerWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${event.clientY + 16}px`;
});

render();
