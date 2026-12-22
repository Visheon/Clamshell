// Clamshell config app. Loads config.json from the relay, lets you change it,
// and saves the whole file back. The relay checks it and sends the deck to the 3DS.
"use strict";

// ---- State and small helpers ----

const state = {
  config: null,     // config.json as an object; every edit changes this
  saved: "",        // config.json as it was last loaded or saved (JSON text), to spot changes
  version: "",      // the relay's fingerprint of config.json when we loaded it
  options: null,    // grids, action types and so on, from the relay
  page: 0,          // index of the page shown in the Deck tab
  slot: null,       // the selected slot on that page, or null
  status: null,     // the last /api/status answer
  outputs: null,    // the PC's sound outputs from /api/outputs, null until they arrive
  outputsError: "", // why there are none, when the relay says
};

// Buttons added in this visit whose id still follows their label. Typing a label
// like "Task Manager" then gives the id "task-manager" instead of "button".
const autoIds = new WeakSet();

// Builds an element: el("button", {class: "ghost", onclick: f}, "Save").
// Text always goes in as text, never as HTML, so a label like "<b>" shows as typed.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name in node && name !== "list") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false)
      node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const $ = (id) => document.getElementById(id);

// Swaps everything inside an element for new children. Skips the false and null
// that "condition && el(...)" leaves behind, so a part can be shown or not.
function fill(node, ...children) {
  node.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
}

// Every call to the relay. The X-Clamshell header tells it the request comes
// from this page (another website can't add it).
async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: {"X-Clamshell": "1", "Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  return {ok: response.ok, status: response.status, data};
}

let toastTimer;
function toast(text, bad = false) {
  const box = $("toast");
  box.textContent = text;
  box.className = bad ? "toast bad" : "toast";
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), 3500);
}

// Turns "Mute Discord!" into "mute-discord", the shape the relay wants for ids.
function slugify(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 20) || "button";
}

// A fresh id that no button (or page, with pages=true) uses yet: "mute", "mute-2", ...
// "except" leaves one button out, so a button renaming itself doesn't count its own id.
function uniqueId(base, pages = false, except = null) {
  const taken = new Set(pages ? state.config.pages.map((p) => p.id)
                              : allButtons().filter((b) => b !== except).map((b) => b.id));
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}-${n}`;
  return id;
}

const ID_RE = /^[a-z0-9_-]{1,24}$/;
const ASK_FIRST_TYPES = ["launch", "hotkey"];   // as in config.py
const KEY_NAMES = {x: "X", y: "Y", select: "SELECT", up: "D-pad up", down: "D-pad down"};
const HINT_NAMES = {x: "X", y: "Y", select: "SELECT", up: "Up", down: "Down"};   // shorter, for the hint
const TYPE_NAMES = {
  launch: "Open an app", website: "Open a website", hotkey: "Press keys",
  media: "Media key", volume: "Volume", audio_output: "Switch audio output", page: "Go to page",
};
const TAGS = {launch: "app", website: "web", hotkey: "keys", media: "media", volume: "vol",
              audio_output: "audio", page: "page"};


// ---- Loading, saving and changes ----

function allButtons() {
  return state.config.pages.flatMap((page) => page.buttons || []);
}

function isDirty() {
  return JSON.stringify(state.config) !== state.saved;
}

// Call after every edit: redraws everything and lights up the Save button.
function changed() {
  render();
}

async function load() {
  const {ok, data} = await api("GET", "/api/config");
  if (!ok) {
    toast(data.error || "Couldn't load config.json", true);
    return;
  }
  state.config = data.config;
  state.version = data.version;
  state.options = data.options;
  // Fill in what the relay assumes when it's missing, before taking the "saved" copy.
  state.config.pages.forEach((page) => (page.buttons = page.buttons || []));
  state.config.keys = state.config.keys || {y: "type"};
  state.config.outputs = state.config.outputs || [];
  state.saved = JSON.stringify(state.config);
  state.page = Math.min(state.page, state.config.pages.length - 1);
  state.slot = null;
  $("banner").hidden = true;
  $("problems").hidden = true;
  render();
}

async function save() {
  if (!isDirty()) return;
  // Buttons in slot order, so the relay's "button 3" means the third slot used.
  state.config.pages.forEach((page) => page.buttons.sort((a, b) => a.slot - b.slot));
  const {ok, status, data} = await api("PUT", "/api/config", {config: state.config, version: state.version});
  if (ok) {
    state.version = data.version;
    state.saved = JSON.stringify(state.config);
    $("problems").hidden = true;
    toast("Saved. The 3DS has the new deck.");
  } else if (status === 409) {
    $("banner").hidden = false;
    toast("Not saved: config.json changed on the PC.", true);
  } else {
    const list = $("problem-list");
    fill(list, (data.problems || [data.error || "Something went wrong"]).map((p) => el("li", {}, p)));
    $("problems").hidden = false;
  }
  render();
}

// Every 2 seconds: who's online, the pairing code, and whether config.json changed on disk.
async function poll() {
  const {ok, data} = await api("GET", "/api/status").catch(() => ({ok: false}));
  if (!ok) {
    $("pc").textContent = "Relay not running";
    return;
  }
  state.status = data;
  $("pc").textContent = `${data.pc}, relay ${data.relay}`;
  const online = data.devices.filter((d) => d.online).length;
  $("online").textContent = online;
  $("online").className = online ? "pill on" : "pill";
  if (state.config && data.version !== state.version) {
    if (isDirty()) $("banner").hidden = false;   // ask before throwing edits away
    else {
      await load();
      toast("Loaded the new config.json from the PC.");
    }
  }
  renderPairing();
}


// ---- Deck: page tabs and the page bar ----

function currentPage() {
  return state.config.pages[state.page];
}

function renderPageTabs() {
  const tabs = state.config.pages.map((page, i) =>
    el("button", {
      class: i === state.page ? "current" : "",
      onclick: () => { state.page = i; state.slot = null; render(); },
      // A button dropped on a tab moves to that page.
      ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("drop"); },
      ondragleave: (e) => e.currentTarget.classList.remove("drop"),
      ondrop: (e) => { e.preventDefault(); moveToPage(Number(e.dataTransfer.getData("text/plain")), i); },
    }, page.name || page.id));
  const full = state.config.pages.length >= state.options.max_pages;
  tabs.push(el("button", {class: "ghost", disabled: full, onclick: addPage}, "+ Page"));
  fill($("page-tabs"), ...tabs);
}

function renderPageBar() {
  const page = currentPage();
  const last = state.config.pages.length - 1;
  fill($("page-bar"),
    el("label", {}, "Page name",
      el("input", {type: "text", value: page.name || "", maxLength: state.options.max_label,
                   onchange: (e) => { page.name = e.target.value.trim() || page.id; changed(); }})),
    el("label", {class: "small"}, "Grid",
      el("select", {onchange: (e) => setGrid(e.target.value)},
        state.options.grids.map((g) => el("option", {value: g, selected: (page.grid || "3x2") === g}, g)))),
    el("button", {class: "ghost", disabled: state.page === 0, onclick: () => movePage(-1)}, "< Move"),
    el("button", {class: "ghost", disabled: state.page === last, onclick: () => movePage(1)}, "Move >"),
    el("button", {class: "danger", disabled: last === 0, onclick: deletePage}, "Delete page"),
  );
}

function gridSize(page) {
  const [cols, rows] = (page.grid || "3x2").split("x").map(Number);
  return {cols, rows};
}

function addPage() {
  const name = `Page ${state.config.pages.length + 1}`;
  state.config.pages.push({id: uniqueId(slugify(name), true), name, grid: "3x2", buttons: []});
  state.page = state.config.pages.length - 1;
  state.slot = null;
  changed();
}

function movePage(step) {
  const pages = state.config.pages;
  const [page] = pages.splice(state.page, 1);
  state.page += step;
  pages.splice(state.page, 0, page);
  changed();
}

// A smaller grid has fewer slots: buttons past the end move to free slots, if there are enough.
function setGrid(grid) {
  const page = currentPage();
  const [cols, rows] = grid.split("x").map(Number);
  const slots = cols * rows;
  const outside = page.buttons.filter((b) => b.slot >= slots);
  const free = [];
  for (let s = 0; s < slots; s++) if (!page.buttons.some((b) => b.slot === s)) free.push(s);
  if (outside.length > free.length) {
    toast(`A ${grid} grid has ${slots} slots, but this page has ${page.buttons.length} buttons.`, true);
    render();
    return;
  }
  outside.forEach((b, i) => (b.slot = free[i]));
  page.grid = grid;
  state.slot = null;
  changed();
}

function deletePage() {
  const page = currentPage();
  const goes = state.config.pages.flatMap((p) => p.buttons)
    .filter((b) => b.action && b.action.type === "page" && b.action.page === page.id);
  let question = `Delete the page "${page.name}" and its ${page.buttons.length} buttons?`;
  if (goes.length) question += `\nThese buttons go to it and will be deleted too: ${goes.map((b) => b.label).join(", ")}`;
  if (!confirm(question)) return;
  state.config.pages.splice(state.page, 1);
  state.config.pages.forEach((p) => (p.buttons = p.buttons.filter((b) => !goes.includes(b))));
  forgetKeys([...page.buttons, ...goes].map((b) => b.id));
  state.page = Math.max(0, state.page - 1);
  state.slot = null;
  changed();
}

// Keys that pointed at deleted buttons get no job.
function forgetKeys(ids) {
  const keys = state.config.keys || {};
  for (const key of Object.keys(keys)) if (ids.includes(keys[key])) delete keys[key];
}


// ---- Deck: the screen, with drag and drop ----

// Same sizes as deck.c, so the preview matches the 3DS (320 x 240 pixels).
const SCREEN_W = 320, SCREEN_H = 240, GRID_TOP = 32, GRID_BOTTOM = 210, MARGIN = 8, GAP = 6;

function slotRect(page, slot) {
  const {cols, rows} = gridSize(page);
  const w = (SCREEN_W - 2 * MARGIN - (cols - 1) * GAP) / cols;
  const h = (GRID_BOTTOM - GRID_TOP - (rows - 1) * GAP) / rows;
  const col = slot % cols, row = Math.floor(slot / cols);
  return {x: MARGIN + col * (w + GAP), y: GRID_TOP + row * (h + GAP), w, h};
}

function renderScreen() {
  const page = currentPage();
  const {cols, rows} = gridSize(page);
  const bar = el("div", {class: "bar"}, page.name || page.id,
    state.config.pages.map((_, i) => el("span", {class: i === state.page ? "dot on" : "dot"})));
  const slots = [];
  for (let slot = 0; slot < cols * rows; slot++) {
    const button = page.buttons.find((b) => b.slot === slot);
    const r = slotRect(page, slot);
    const box = el("div", {
      class: ["slot", button ? "" : "empty", state.slot === slot ? "selected" : ""].join(" "),
      draggable: Boolean(button),
      title: button ? button.id : "Add a button",
      onclick: () => (button ? select(slot) : addButton(slot)),
      ondragstart: (e) => e.dataTransfer.setData("text/plain", String(slot)),
      ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("drop"); },
      ondragleave: (e) => e.currentTarget.classList.remove("drop"),
      ondrop: (e) => { e.preventDefault(); swapSlots(Number(e.dataTransfer.getData("text/plain")), slot); },
    }, button ? [el("span", {class: "tag"}, TAGS[button.action && button.action.type] || ""),
                 button.label,
                 el("span", {class: "badges"}, button.claude_allowed ? "Claude" : "")]
              : "+");
    // Percent of the screen, so the preview can be any size.
    Object.assign(box.style, {
      left: `${(r.x / SCREEN_W) * 100}%`, top: `${(r.y / SCREEN_H) * 100}%`,
      width: `${(r.w / SCREEN_W) * 100}%`, height: `${(r.h / SCREEN_H) * 100}%`,
    });
    slots.push(box);
  }
  const footer = el("div", {class: "footer"}, keyHint());
  fill($("screen"), bar, ...slots, footer);
}

// The reminder under the grid, as the 3DS shows it (deck.c, load_keys).
function keyHint() {
  const keys = state.config.keys;
  const parts = state.options.keys.filter((key) => keys[key]).map((key) => {
    const job = keys[key];
    const button = allButtons().find((b) => b.id === job);
    const what = button ? button.label : job === "type" ? "ask" : job === "new_chat" ? "new chat" : "?";
    return `${HINT_NAMES[key] || key} ${what}`;
  });
  return [...parts, "< > pages"].join("   ");
}

function select(slot) {
  state.slot = slot;
  render();
}

function addButton(slot) {
  const page = currentPage();
  const button = {slot, id: uniqueId("new-button"), label: "New button",
                  action: {type: "launch", target: "", args: ""}, claude_allowed: false, description: ""};
  page.buttons.push(button);
  autoIds.add(button);
  state.slot = slot;
  changed();
}

function swapSlots(from, to) {
  const page = currentPage();
  if (from === to || Number.isNaN(from)) return;
  const moving = page.buttons.find((b) => b.slot === from);
  const there = page.buttons.find((b) => b.slot === to);
  if (moving) moving.slot = to;
  if (there) there.slot = from;
  state.slot = to;
  changed();
}

function moveToPage(slot, pageIndex) {
  const from = currentPage(), to = state.config.pages[pageIndex];
  const button = from.buttons.find((b) => b.slot === slot);
  if (!button || from === to) return;
  const {cols, rows} = gridSize(to);
  let free = 0;
  while (free < cols * rows && to.buttons.some((b) => b.slot === free)) free++;
  if (free === cols * rows) {
    toast(`"${to.name}" is full.`, true);
    return;
  }
  from.buttons.splice(from.buttons.indexOf(button), 1);
  button.slot = free;
  to.buttons.push(button);
  state.page = pageIndex;
  state.slot = free;
  changed();
}


// ---- Deck: the button editor ----

function renderInspector() {
  const page = currentPage();
  const button = state.slot === null ? null : page.buttons.find((b) => b.slot === state.slot);
  if (!button) {
    fill($("inspector"), el("h3", {}, "No button selected"),
      el("p", {class: "hint"}, "Pick a button on the screen to change it."));
    return;
  }
  const action = button.action || (button.action = {type: "launch", target: ""});
  const forClaude = action.type !== "page";   // Claude is never offered page buttons
  const askFirst = button.ask_first ?? ASK_FIRST_TYPES.includes(action.type);

  fill($("inspector"),
    el("h3", {}, `Slot ${button.slot + 1} on ${page.name}`),
    el("label", {}, "Label (shown on the 3DS)",
      el("input", {type: "text", value: button.label, maxLength: state.options.max_label,
                   oninput: (e) => { setLabel(button, e.target.value); renderScreen(); renderSaveBar(); }})),
    idField(button),
    el("label", {}, "What it does",
      el("select", {onchange: (e) => setType(button, e.target.value)},
        state.options.types.map((t) => el("option", {value: t, selected: t === action.type}, TYPE_NAMES[t] || t)))),
    ...actionFields(action),
    forClaude && el("label", {class: "check"},
      el("input", {type: "checkbox", checked: button.claude_allowed === true,
                   onchange: (e) => { button.claude_allowed = e.target.checked; changed(); }}),
      "Claude may press this"),
    forClaude && button.claude_allowed && el("label", {class: "check"},
      el("input", {type: "checkbox", checked: askFirst,
                   onchange: (e) => { button.ask_first = e.target.checked; changed(); }}),
      "Ask on the 3DS first (A runs it, B cancels)"),
    forClaude && el("label", {}, "Description, for Claude",
      el("textarea", {value: button.description || "", maxLength: 200,
                      placeholder: "What it does, the way you'd ask for it",
                      oninput: (e) => { button.description = e.target.value; renderSaveBar(); }})),
    el("button", {class: "danger", onclick: () => deleteButton(button)}, "Delete button"),
  );
}

function setLabel(button, label) {
  button.label = label;
  if (autoIds.has(button)) {
    renameButton(button, uniqueId(slugify(label), false, button));
    $("button-id").value = button.id;
  }
}

// Give a button a new id, and point the keys that used the old one at it.
function renameButton(button, id) {
  const keys = state.config.keys;
  for (const key of Object.keys(keys)) if (keys[key] === button.id) keys[key] = id;
  button.id = id;
}

// The id: Claude, keys and the log use it. Changing it updates the keys that point at it.
function idField(button) {
  const error = el("span", {class: "error"});
  return el("label", {}, "Id (lowercase, for keys and the log)",
    el("input", {type: "text", id: "button-id", value: button.id, maxLength: 24,
      oninput: (e) => {
        const id = e.target.value.trim();
        const taken = allButtons().some((b) => b !== button && b.id === id);
        const bad = !ID_RE.test(id) ? "a-z, 0-9, - and _ only" : taken ? "another button has this id" : "";
        e.target.classList.toggle("invalid", Boolean(bad));
        error.textContent = bad;
        if (bad) return;
        autoIds.delete(button);   // typed by hand: stop following the label
        renameButton(button, id);
        renderSaveBar();
      }}), error);
}

// A new type starts with that type's fields, blank or at their usual value.
function setType(button, type) {
  const defaults = {
    launch: {target: "", args: ""}, website: {url: "https://"}, hotkey: {keys: ""},
    media: {key: "play_pause"}, volume: {change: "up", step: 6}, audio_output: {},
    page: {page: state.config.pages.find((p) => p !== currentPage())?.id || currentPage().id},
  };
  button.action = {type, ...defaults[type]};
  delete button.ask_first;   // back to the default for the new type
  changed();
}

// The inputs for one action type. Each one writes straight into the action.
function actionFields(action) {
  const text = (field, label, placeholder) => el("label", {}, label,
    el("input", {type: "text", value: action[field] ?? "", placeholder,
                 oninput: (e) => { action[field] = e.target.value; renderSaveBar(); }}));
  const choice = (field, label, values, names = {}) => el("label", {}, label,
    el("select", {onchange: (e) => { action[field] = e.target.value; changed(); }},
      values.map((v) => el("option", {value: v, selected: action[field] === v}, names[v] || v))));

  switch (action.type) {
    case "launch":
      return [text("target", "App, shortcut or app link", "spotify:  or  C:\\Games\\game.exe"),
              text("args", "Arguments (optional)", "")];
    case "website":
      return [text("url", "Web address", "https://")];
    case "hotkey":
      return [text("keys", "Keys, joined with +", "ctrl+shift+m"),
              el("p", {class: "hint"}, "1 to 4 keys: a-z, 0-9, f1-f24, ",
                 state.options.named_keys.join(", "))];
    case "media":
      return [choice("key", "Key", state.options.media_keys,
                     {play_pause: "Play / pause", next: "Next", previous: "Previous", stop: "Stop"})];
    case "volume":
      return [choice("change", "Change", state.options.volume_changes, {up: "Up", down: "Down", mute: "Mute"}),
              action.change !== "mute" && el("label", {}, "Step (percent)",
                el("input", {type: "number", min: 2, max: 20, value: action.step ?? 6,
                             oninput: (e) => { action.step = Number(e.target.value); renderSaveBar(); }}))];
    case "audio_output": {
      const picked = state.config.outputs;
      return [el("p", {class: "hint"}, picked.length >= 2
        ? `Each press moves the sound to the next of: ${picked.join(", ")}. Change them in the Media tab.`
        : "Pick the outputs to switch between in the Media tab first.")];
    }
    case "page": {
      const pages = state.config.pages.map((p) => p.id);
      return [choice("page", "Page", pages,
                     Object.fromEntries(state.config.pages.map((p) => [p.id, p.name])))];
    }
  }
  return [];
}

function deleteButton(button) {
  const page = currentPage();
  page.buttons.splice(page.buttons.indexOf(button), 1);
  forgetKeys([button.id]);
  state.slot = null;
  changed();
}


// ---- 3DS keys ----

function renderKeys() {
  const keys = state.config.keys;
  const rows = state.options.keys.map((key) =>
    el("div", {class: "key"}, el("b", {}, KEY_NAMES[key] || key),
      el("select", {onchange: (e) => {
          if (e.target.value) keys[key] = e.target.value;
          else delete keys[key];
          changed();
        }},
        el("option", {value: ""}, "Nothing"),
        el("optgroup", {label: "On the 3DS"},
          Object.entries(state.options.built_in).map(([job, name]) =>
            el("option", {value: job, selected: keys[key] === job}, name))),
        state.config.pages.map((page) => el("optgroup", {label: `Press a button on ${page.name}`},
          [...page.buttons].sort((a, b) => a.slot - b.slot).map((b) =>
            el("option", {value: b.id, selected: keys[key] === b.id}, b.label)))))));
  fill($("key-list"), el("div", {}, ...rows));
}


// ---- Media: the outputs the Output button switches between ----

function renderMedia() {
  const picked = state.config.outputs;
  const known = state.outputs || [];
  // Ticked outputs that aren't plugged in now still show, so they can be unticked.
  const names = [...known.map((o) => o.name), ...picked.filter((n) => !known.some((o) => o.name === n))];
  const full = picked.length >= state.options.max_outputs;
  const rows = names.map((name) => {
    const output = known.find((o) => o.name === name);
    const place = picked.indexOf(name);
    return el("div", {}, el("label", {class: "check"},
      el("input", {type: "checkbox", checked: place >= 0, disabled: place < 0 && full,
                   onchange: (e) => toggleOutput(name, e.target.checked)}),
      place >= 0 ? `${place + 1}. ${name}` : name,
      output && output.current ? el("span", {class: "pill on"}, "playing now") : null,
      output ? null : el("span", {class: "muted"}, " (not plugged in)")));
  });
  fill($("media-form"),
    state.outputsError ? el("div", {}, state.outputsError) : null,
    el("div", {}, el("b", {}, "Outputs to switch between"),
      el("p", {class: "hint"}, `Tick 2 to ${state.options.max_outputs}, in the order you want them. `,
         "Each press of Output goes to the next one that is plugged in."),
      rows.length ? rows : el("p", {class: "hint"}, state.outputs ? "No outputs found." : "Looking for outputs..."),
      el("button", {class: "ghost", onclick: loadOutputs}, "Look again")),
  );
}

function toggleOutput(name, on) {
  const picked = state.config.outputs;
  if (on) picked.push(name);
  else picked.splice(picked.indexOf(name), 1);
  changed();
}

// Asks the relay which outputs are plugged in. Windows can take a moment, so it's
// only done on start-up and when "Look again" is clicked, not every 2 seconds.
async function loadOutputs() {
  const {ok, data} = await api("GET", "/api/outputs").catch(() => ({ok: false, data: {}}));
  state.outputs = ok ? data.outputs : [];
  state.outputsError = ok ? data.error || "" : "Couldn't ask the relay for the outputs.";
  render();
}


// ---- Claude and web ----

function renderClaude() {
  const c = state.config;
  const pressable = allButtons().filter((b) => b.claude_allowed && b.action && b.action.type !== "page");
  const noChat = state.status && !state.status.chat;
  fill($("claude-form"),
    noChat ? el("div", {}, "Chat is off: there's no API key on this PC. In the relay folder run ",
                el("code", {}, "py -m clamshell_relay --set-key"), " and start the relay again.") : null,
    el("div", {},
      el("label", {}, "Home town (for the weather and local search results; stays on the PC)",
        el("input", {type: "text", value: c.location || "", maxLength: 80, placeholder: "Leeds",
                     oninput: (e) => { c.location = e.target.value; renderSaveBar(); }})),
      el("br"),
      el("label", {}, "Units",
        el("select", {onchange: (e) => { c.units = e.target.value; changed(); }},
          el("option", {value: "metric", selected: c.units !== "imperial"}, "Metric (C, km/h)"),
          el("option", {value: "imperial", selected: c.units === "imperial"}, "Imperial (F, mph)"))),
      el("br"),
      el("label", {class: "check"},
        el("input", {type: "checkbox", checked: c.web !== false,
                     onchange: (e) => { c.web = e.target.checked; changed(); }}),
        "Claude may search the web and read pages (about $10 per 1,000 searches)")),
    el("div", {}, el("b", {}, "Buttons Claude may press: "),
      pressable.length ? pressable.map((b) => b.label).join(", ") : "none yet",
      el("p", {class: "hint"}, "Tick \"Claude may press this\" on a button in the Deck tab to add it.")),
  );
}


// ---- Pairing ----

function renderPairing() {
  const s = state.status;
  if (!s) return;
  const when = (seconds) => seconds ? new Date(seconds * 1000).toLocaleString() : "?";
  const devices = s.devices.map((d) => el("div", {class: "device"},
    el("span", {class: d.online ? "online-dot on" : "online-dot", title: d.online ? "Connected" : "Not connected"}),
    el("div", {class: "grow"}, el("div", {}, d.name), el("div", {class: "hint"}, `Paired ${when(d.paired_at)}`)),
    el("button", {class: "danger", onclick: () => unpair(d)}, "Unpair")));
  fill($("pairing"),
    el("div", {},
      el("div", {class: "muted"}, "Pairing code for a new 3DS"),
      el("div", {class: "code"}, s.code),
      s.locked ? el("p", {class: "hint"}, `Too many wrong codes: pairing works again in ${s.locked} s.`) : null,
      el("button", {class: "ghost", onclick: newCode}, "New code")),
    el("div", {}, el("b", {}, `Paired consoles (${s.devices.length})`),
      devices.length ? devices : el("p", {class: "hint"}, "None yet. Open Clamshell on the 3DS and type the code.")),
  );
}

async function newCode() {
  const {ok, data} = await api("POST", "/api/pairing/code", {});
  if (ok) { state.status = data; renderPairing(); }
}

async function unpair(device) {
  if (!confirm(`Unpair ${device.name}? It will need a new pairing code to connect again.`)) return;
  const {ok, data} = await api("POST", "/api/pairing/forget", {id: device.id});
  if (ok) { state.status = data; renderPairing(); toast("Unpaired."); }
  else toast(data.error || "Couldn't unpair it", true);
}


// ---- Drawing everything, tabs and start-up ----

function renderSaveBar() {
  const dirty = isDirty();
  $("save").disabled = !dirty;
  $("dirty").hidden = !dirty;
  $("discard").hidden = !dirty;
}

function render() {
  if (!state.config) return;
  renderPageTabs();
  renderPageBar();
  renderScreen();
  renderInspector();
  renderKeys();
  renderMedia();
  renderClaude();
  renderPairing();
  renderSaveBar();
}

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("current", b.dataset.tab === name));
  document.querySelectorAll("main > section").forEach((s) => (s.hidden = s.id !== `tab-${name}`));
}

document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("save").addEventListener("click", save);
$("discard").addEventListener("click", load);
$("reload").addEventListener("click", load);
// Ctrl+S saves, like in an editor.
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(); }
});
// Warn before closing the tab with unsaved changes.
window.addEventListener("beforeunload", (e) => { if (state.config && isDirty()) e.preventDefault(); });

load().then(poll).then(loadOutputs);
setInterval(poll, 2000);
