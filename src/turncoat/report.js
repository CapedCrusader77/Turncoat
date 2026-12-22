"use strict";
// Recorded text is hostile. It only ever reaches the page through textContent.
const data = JSON.parse(document.getElementById("data").textContent);
const KIND = { file: "file", conn: "connection" };
const kindOf = (event) => KIND[event.type.slice(0, 4)] || "process";

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  for (const child of children) node.append(child); // strings become text nodes
  return node;
}

const count = (number, what) => `${number} ${what}${number === 1 ? "" : "s"}`;
const span = Math.max(data.end - data.start, 0.001);
const percent = (time) => Math.min(100, Math.max(0, (100 * (time - data.start)) / span));
const seconds = (time) => `${(time - data.start).toFixed(3)} s`;

function describe(event) {
  if (event.argv) return event.argv.join(" ");
  if (event.type === "file_rename") return `${event.path} → ${event.to_path}`;
  if (event.path) return event.real_path ? `${event.path} → ${event.real_path}` : event.path;
  if (event.type === "connect") return [event.address || event.family, event.port].filter((v) => v !== undefined).join(":");
  if (event.type === "process_exit") return event.signal ? `killed by ${event.signal}` : `exit code ${event.exit_code}`;
  return `process ${event.proc}`;
}

function eventTable(events) {
  const table = el("table");
  for (const event of events) {
    const what = el("span", "mono", describe(event));
    const cell = el("td", "", what);
    if (event.ok !== true && event.type !== "process_exit") {
      cell.append(el("span", "soft", event.ok === null ? " (result unknown)" : ` (failed: ${event.error})`));
    }
    table.append(el("tr", "", el("td", "", seconds(event.time)), el("td", "", event.type.replace("_", " ")), cell));
  }
  return table;
}

function detail(events) {
  const box = el("div", "detail");
  const groups = new Map();
  for (const event of events) {
    const key = `${event.status} ${event.why}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(event);
  }
  for (const group of groups.values()) {
    const [first] = group;
    const why = el("p", "why", el("span", "status", first.status), `, ${first.rule}: ${data.reasons[first.why]}`);
    const loud = group.filter((event) => !event.library);
    const section = el("div", "group", why, eventTable(loud));
    if (loud.length < group.length) {
      const quiet = group.filter((event) => event.library);
      const button = el("button", "", `Show ${count(quiet.length, "library load")}`);
      button.addEventListener("click", () => button.replaceWith(eventTable(quiet)));
      section.append(button);
    }
    box.append(section);
  }
  if (!events.length) box.append(el("p", "soft", "No recorded event was linked to this action."));
  return box;
}

const tip = el("div", "tip");
function showTip(event) {
  const text = event.target.dataset && event.target.dataset.tip;
  if (!text) return tip.remove();
  tip.textContent = text;
  document.body.append(tip);
  tip.style.left = `${Math.min(event.clientX + 12, innerWidth - tip.offsetWidth - 8)}px`;
  tip.style.top = `${event.clientY + 16}px`;
}

function track(events, action) {
  const box = el("div", "track");
  if (action) {
    const band = el("div", "band");
    const end = action.end ?? data.end;
    band.style.left = `${percent(action.start)}%`;
    band.style.width = `${percent(end) - percent(action.start)}%`;
    band.dataset.tip = `${action.id} ran from ${seconds(action.start)} to ${action.end === null ? "unknown" : seconds(end)}`;
    box.append(band);
  }
  const bins = new Map();
  for (const event of events) {
    const kind = kindOf(event);
    const key = `${kind} ${Math.round(percent(event.time) * 4)}`;
    if (!bins.has(key)) bins.set(key, { kind, first: event, count: 0 });
    bins.get(key).count += 1;
  }
  for (const { kind, first, count: size } of bins.values()) {
    const mark = el("div", `mark ${kind}`);
    mark.style.left = `calc(${percent(first.time)}% - 2px)`;
    mark.dataset.tip = `${seconds(first.time)}: ${size > 1 ? `${size} ${kind} events, first: ` : ""}${first.type.replace("_", " ")} ${describe(first)}`.slice(0, 200);
    box.append(mark);
  }
  return box;
}

function row(title, subtitle, events, action) {
  const name = el("div", "name", el("div", "", title), el("div", "soft mono", subtitle));
  const button = el("button", "", name, track(events, action));
  button.setAttribute("aria-expanded", "false");
  const node = el("div", "row", button);
  button.addEventListener("click", () => {
    const open = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", String(!open));
    if (open) node.querySelector(".detail").remove();
    else node.append(detail(events));
  });
  return node;
}

function declared(action) {
  if (action.command) return action.command;
  if (action.argv) return action.argv.join(" ");
  if (action.host) return `${action.host}:${action.port}`;
  return action.path || "declared nothing";
}

function axis() {
  const scale = el("div", "");
  for (const share of [0, 0.25, 0.5, 0.75, 1]) {
    const tick = el("span", "", seconds(data.start + span * share));
    tick.style.left = `${100 * share}%`;
    tick.style.transform = `translateX(-${100 * share}%)`;
    scale.append(tick);
  }
  return el("div", "axis", el("div", ""), scale);
}

const byAction = new Map(data.actions.map((action) => [action.id, []]));
const unlinked = [];
for (const event of data.events) (byAction.get(event.action) || unlinked).push(event);

const timeline = document.getElementById("timeline");
timeline.append(axis());
for (const action of data.actions) {
  const events = byAction.get(action.id);
  const title = `${action.id}, ${action.type.replace("_", " ")}${action.status === "error" ? ", failed" : ""}: ${count(events.length, "event")}`;
  timeline.append(row(title, declared(action), events, action));
}
timeline.append(row(`Not linked: ${count(unlinked.length, "event")}`, "no action could be named", unlinked, null));
document.addEventListener("pointerover", showTip);
