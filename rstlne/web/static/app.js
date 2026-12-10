"use strict";
// rstlne in the browser. The server runs the game; this page draws what it sends and sends the human's
// commands, in the same words the terminal takes ("s", "v E", "solve ...", "T", "keep", "B G H I").
// Replays draw a logged game's events the same way, one move at a time.

const $ = (sel) => document.querySelector(sel);
const VOWELS = new Set("AEIOU");
const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
const CONSONANTS = [...ALPHABET].filter((c) => !VOWELS.has(c)).join("");
const KIND_NAMES = { human: "Human", bot: "Bot", llm: "Model", hybrid: "Hybrid (bot + model)", decision: "Decision seat" };
const SAVED = "rstlne.setup", NAMES_SAVED = "rstlne.names", STOPS_SAVED = "rstlne.stops", ANIMATE_SAVED = "rstlne.animate";
const SPIN_MS = 1700;
const LANDED_MS = 1200;  // where a spin landed shows big over the board this long, for every seat
const CALL_MS = 1100;  // a bot's or model's letter shows big over the board this long before the tiles turn
const LETTER_KINDS = new Set(["call_consonant", "call_letter", "buy_vowel"]);
const SOLVE_LEAD_MS = 1000;  // the board as it stands, before a bot's or model's answer covers it
const SOLVE_MS = 1500;  // a bot's or model's answer shows on the board this long before it's judged
const SOLVE_KINDS = new Set(["solve", "bonus_solve"]);
const GAP_MS = 900;      // at least this long between two moves by bots or models, so each can be read
const MISS_MS = 900;     // a letter that isn't there, a wrong answer, or a choice's outcome holds this long
const CHOICE_MS = 1200;  // a special wedge choice or bonus picks show this long before they play out
const ROUND_MS = 2600;   // a new round's card
const SOLVED_MS = 5000;
const SOURCE_MS = 8000;  // the same, when the puzzle's source shows under it
const BONUS_EMPTY_MS = 1800;  // the bonus board, empty, before its wheel spins
const BONUS_FREE_MS = 1600;   // R S T L N E announced
const BONUS_LIT_MS = 1600;    // R S T L N E lit on the board before the picks  // a solved board holds this long, its banner up, before the next round's card
const ROUND_START_MS = 700;  // and the new round's board shows this much longer than the usual gap before its first move
const OVER_MS = 3000;    // the last result holds this long before the final scores
let lastMoveAt = 0;
const staged = (seat) => mode === "replay" || !humans.includes(seat);  // a bot's or model's move, or any move in a replay  // after a bot's or model's spin lands, a beat to read the wedge before its next move

let setupInfo = null;
let mode = "play";       // "play" a live game, or "replay" a log
let ws = null, gameId = null;
let seats = [], humans = [], me = null, table = null, prompt = null, thoughts = {};
let lastShown = new Set(), replaying = false, replayTimer = null;
let wheelSignature = "", wheelAngle = 0, clockTimer = null, over = false, seed = null;
let roundList = null;
let thinkingSeat = null;  // the bot or model the server says is about to move
let bonusSpun = false;
let bonusRevealed = false;   // the bonus wheel turns once, when the bonus round starts    // the <ol> the next move goes into
let rp = null;           // the replay: meta, groups of events, position, playing, speed, stops
// The bot's read: each bot or hybrid move's read of the board, and each move by its number, for the chart's hover text
let minds = [], reads = [], moveInfo = {}, mindQueued = false;  // the bots' reads, and the reader's read of each letter call
let mindOn = null, mindTab = null, mindPick = {}, mindTall = {};  // the bot's read: seats shown, the card's seat, picked items, the card's tallest; a seek keeps them
let mover = null;  // the seat that made the latest move, which Follow play shows
let opponents = [], oppSel = {};  // each bot's read of its opponents' choices; the choice picked in its charts, by "observer:seat"
let readsFetch = null;  // a replay's reads asked of the server: "loading", "done", or an error

const short = (label) => String(label).split(" + ").map((p) => (p.includes("/") ? p.split("/").pop() : p)).join(" + ");
const money = (n) => "$" + Number(n).toLocaleString("en-US");
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const store = {
  get(key, fallback) { try { const v = JSON.parse(localStorage.getItem(key)); return v ?? fallback; } catch { return fallback; } },
  set(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* private window */ } },
};
let speed = store.get("rstlne.speed", 1), paused = false, resume = null;  // a live game's speed and pause

function show(view) {
  for (const id of ["setup", "replays", "game", "over"]) $("#" + id).hidden = id !== view;
  queueMind();  // the bot's read goes with the game
  const onReplays = view === "replays" || (mode === "replay" && view !== "setup");
  for (const [id, on] of [["#nav-play", !onReplays], ["#nav-replays", onReplays]]) {
    if (on) $(id).setAttribute("aria-current", "page"); else $(id).removeAttribute("aria-current");
  }
}

// ---------- Setup ----------

async function showSetup(error) {
  leave();
  show("setup");
  $("#status").textContent = "";
  if (!setupInfo) setupInfo = await (await fetch("/api/setup")).json();
  drawPickers(store.get(SAVED, ["human", "bot", "bot"]), store.get(NAMES_SAVED, [null, null, null]));
  $("#setup-error").textContent = error || "";
}

function drawPickers(chosen, names = []) {
  const pickers = $("#pickers");
  pickers.innerHTML = "";
  chosen.forEach((seat, i) => pickers.appendChild(picker(i, seat, names[i] || "")));
}

function picker(i, seat, name = "") {
  const [kind, ...rest] = seat.split(":");
  const [named, solver = ""] = rest.join(":").split("@");  // a decision seat may name its solver: decision:<model>@<solver>
  // a hybrid seat may name variants (hybrid:<model>+trust_fit+all_wins); a bot's strategies are no model
  const [model = "", ...variants] = kind === "bot" ? [] : named.split("+");
  const picked = new Set(kind === "bot" ? named.split("+") : kind === "hybrid" ? variants : []);  // the seat's strategies
  const box = document.createElement("div");
  box.className = "picker";
  box.innerHTML = `<h3>Seat ${i + 1}</h3>
    <select class="kind" aria-label="Seat ${i + 1} plays as">
      ${Object.entries(KIND_NAMES).map(([k, name]) => `<option value="${k}">${name}</option>`).join("")}
    </select>
    <select class="model" aria-label="Seat ${i + 1} model"></select>
    <input class="other" placeholder="any OpenRouter slug, like openai/gpt-6-luna" hidden>
    <select class="solver" aria-label="Seat ${i + 1} solver" hidden></select>
    <select class="trust" aria-label="Seat ${i + 1} trust" hidden>
      <option value="">weighs the model's answer</option>
      <option value="trust_fit">takes a fitting answer as the answer</option>
    </select>
    <div class="strategies" hidden>
      ${Object.entries(setupInfo.bot_strategies || {}).map(([part, menu]) => `<select class="strategy" aria-label="Seat ${i + 1} ${part} strategy">
        <option value="">${part}: standard</option>
        ${Object.entries(menu).map(([k, words]) => `<option value="${k}">${part}: ${words}</option>`).join("")}
      </select>`).join("")}
    </div>
    <input class="nick" placeholder="Nickname (optional)" maxlength="20" autocomplete="off" aria-label="Seat ${i + 1} nickname" hidden>`;
  const kindSel = box.querySelector(".kind"), modelSel = box.querySelector(".model"), other = box.querySelector(".other");
  const solverSel = box.querySelector(".solver"), trustSel = box.querySelector(".trust");
  trustSel.value = variants.includes("trust_fit") ? "trust_fit" : "";
  const strategies = box.querySelector(".strategies");  // one strategy per part of play: bot:hit_first+all_wins
  strategies.querySelectorAll(".strategy").forEach((sel) => {
    sel.value = [...sel.options].find((o) => o.value && picked.has(o.value))?.value || "";
  });
  const nick = box.querySelector(".nick");
  nick.value = name;
  kindSel.value = KIND_NAMES[kind] ? kind : "bot";
  const fill = () => {
    const k = kindSel.value;
    const list = k === "llm" ? setupInfo.models : k === "hybrid" ? setupInfo.hybrid_models : k === "decision" ? setupInfo.decision_models : [];
    // a model or decision seat may name any slug the page doesn't list; the API refuses one it doesn't serve
    const typed = k === "llm" || k === "decision";
    modelSel.hidden = list.length === 0 && !typed;
    modelSel.innerHTML = list.map((m) => `<option value="${m}">${m}</option>`).join("") +
      (typed ? `<option value="__other">${k === "decision" ? "another decision model…" : "another model…"}</option>` : "");
    other.placeholder = k === "decision" ? "any Decisions API model, like liquid/d1-ultra" : "any OpenRouter slug, like openai/gpt-6-luna";
    if (list.includes(model)) modelSel.value = model;
    else if (typed && model) { modelSel.value = "__other"; other.value = model; }
    other.hidden = modelSel.value !== "__other" || modelSel.hidden;
    nick.hidden = k !== "human";
    // A decision seat's solver writes its answers: config's by default, or any model the page lists
    solverSel.hidden = k !== "decision";
    const solvers = setupInfo.models.filter((m) => m !== setupInfo.solver_model);
    solverSel.innerHTML = `<option value="">${setupInfo.solver_model} solves (default)</option>` +
      solvers.map((m) => `<option value="${m}">${m} solves</option>`).join("");
    solverSel.value = solvers.includes(solver) ? solver : "";
    trustSel.hidden = k !== "hybrid";  // the full-trust variant: a fitting answer is the answer until the board rules it out
    strategies.hidden = k !== "bot" && k !== "hybrid";  // a hybrid's bot may play them too
  };
  kindSel.onchange = fill;
  modelSel.onchange = () => { other.hidden = modelSel.value !== "__other"; };
  fill();
  return box;
}

function chosenSeats() {
  return [...document.querySelectorAll(".picker")].map((box) => {
    const kind = box.querySelector(".kind").value;
    const modelSel = box.querySelector(".model");
    if (kind === "human") return kind;
    const strategies = [...box.querySelectorAll(".strategy")].map((sel) => sel.value).filter(Boolean);
    if (kind === "bot") return strategies.length ? `bot:${strategies.join("+")}` : "bot";
    const model = modelSel.value === "__other" ? box.querySelector(".other").value.trim() : modelSel.value;
    const solver = kind === "decision" ? box.querySelector(".solver").value : "";
    const variants = kind === "hybrid" ? [box.querySelector(".trust").value, ...strategies].filter(Boolean) : [];
    return model ? `${kind}:${model}${variants.map((v) => "+" + v).join("")}${solver ? "@" + solver : ""}` : kind;
  });
}

function chosenNames() {
  return [...document.querySelectorAll(".picker")].map((box) =>
    (box.querySelector(".kind").value === "human" ? box.querySelector(".nick").value.trim() || null : null));
}

async function startGame() {
  const chosen = chosenSeats();
  const names = chosenNames();
  store.set(NAMES_SAVED, names);
  store.set(SAVED, chosen);
  const body = { seats: chosen, names };
  const seedText = $("#seed").value.trim();
  if (seedText) body.seed = Number(seedText);
  $("#start").disabled = true;
  try {
    const r = await fetch("/api/games", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json();
    if (!r.ok) { $("#setup-error").textContent = data.detail || "The game couldn't start."; return; }
    setHash("g=" + data.id);
    connect(data.id, true);
  } finally {
    $("#start").disabled = false;
  }
}

// ---------- A live game ----------

function resetBoard() {
  table = null; prompt = null; thoughts = {}; lastShown = new Set(); over = false; roundList = null;
  thinkingSeat = null; bonusSpun = false; bonusRevealed = false; wheelSignature = "";
  minds = []; reads = []; moveInfo = {}; mover = null; opponents = [];
  pending.length = 0;
  $("#moves").innerHTML = ""; $("#thinking").innerHTML = ""; $("#mind").innerHTML = ""; $("#banner").hidden = true; $("#answer").hidden = true; $("#call").hidden = true;
  $("#source").hidden = true; $("#pace").hidden = true;
  $("#board").innerHTML = ""; $("#category").textContent = ""; $("#round-line").textContent = "";
  $("#controls").innerHTML = "";
  $("#wheel-rot").innerHTML = ""; $("#wheel-rot").classList.remove("spinning"); wheelAngle = 0;
  $("#wheel-rot").style.transform = "rotate(0deg)";
  $("#wheel-wrap").hidden = true;  // until the new game's first table draws its own wheel
  $("#seats").innerHTML = ""; $("#letters").innerHTML = ""; $("#wedge-line").textContent = "";
  show("game");
}

function connect(id, fresh = false) {
  leave();
  mode = "play";
  gameId = id;
  mindOn = null; mindTab = null; mindPick = {}; mindTall = {}; readsFetch = null; oppSel = {};
  resetBoard();
  $("#controls").hidden = false; $("#transport").hidden = true;
  replaying = !fresh;  // a game just started here plays from its first event; a reconnect catches up at once
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/api/games/${id}`);
  ws.onmessage = (e) => {
    clearTimeout(replayTimer);
    replayTimer = setTimeout(() => { replaying = false; }, 250);  // a reconnect's history arrives in a burst
    enqueue(JSON.parse(e.data));
  };
  ws.onclose = () => { if (!over && mode === "play") $("#status").textContent += " · disconnected"; };
}

function leave() {
  paused = false;
  if (resume) { resume(); resume = null; }
  if (ws) { ws.onclose = null; ws.close(); ws = null; }
  if (rp) rp.playing = false;
}

function send(command) {
  earlyKey = null;
  const seat = prompt ? prompt.seat : me;
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ command, seat }));
  prompt = null;
  renderControls();
}

// Events play one at a time. A spin holds the ones after it until the wheel stops, so the next seat's
// highlight, the wedge's result, and the human's controls wait for the wheel.
const pending = [];
let draining = false;
let rush = false;  // a replay step asked for while one plays skips the rest of its animation
const drained = [];

function enqueue(ev) {
  pending.push(ev);
  if (paused && ev.type === "move") renderPace();
  if (!draining) drain();
}

function settled() {
  return draining || pending.length ? new Promise((done) => drained.push(done)) : Promise.resolve();
}

async function drain() {
  draining = true;
  while (pending.length) {
    if (paused && mode === "play" && !replaying) {  // the server plays on; its moves wait here until Resume
      renderPace();
      await new Promise((go) => { resume = go; });
      continue;
    }
    const wait = handle(pending.shift());
    // a live game's speed stretches every hold but the wheel's own spin, which returns { ms }
    const ms = wait && typeof wait === "object" ? wait.ms : (wait || 0) / (mode === "play" ? speed : 1);
    if (ms && !replaying && !rush) await pause(ms);
  }
  draining = false;
  rush = false;
  drained.splice(0).forEach((done) => done());
}

function handle(ev) {
  switch (ev.type) {
    case "start":
      seats = ev.seats;
      humans = seats.map((s, i) => (s.kind === "human" ? i : -1)).filter((i) => i >= 0);
      me = humans.length === 1 ? humans[0] : null;  // "You" only when one human plays
      seed = ev.seed;
      $("#thinking-panel").hidden = mode === "play" && humans.length > 0;  // it would give a bot's best guess away
      renderPace();
      $("#status").textContent = mode === "replay" ? `Replay · ${rp.meta.name}` : `seed ${seed}`;
      break;
    case "round": {
      const title = ev.round ? `Round ${ev.round}` : "Bonus round";
      $("#round-line").textContent = title;
      if (mode === "play") $("#status").textContent = `${title} · seed ${seed}`;
      startRound(title, ev.category);
      lastShown = new Set();
      addInfo(ev.round ? `${seatName(ev.starts)} ${isYou(ev.starts) ? "start" : "starts"}.` : `${seatName(ev.starts)} ${isYou(ev.starts) ? "play" : "plays"} for an envelope.`);
      if (!replaying) {
        overlay({ who: ev.category || "", text: title.toUpperCase(), tone: "round" });
        pending.unshift({ type: "hide" });
        return ROUND_MS;
      }
      break;
    }
    case "table":
      table = ev;
      queueMind();
      $("#banner").hidden = true;
      $("#source").hidden = true;
      $("#board").classList.remove("solved");
      renderTable();
      if (!ev.wheel.length && String(ev.phase).startsWith("bonus") && !bonusSpun) {
        bonusSpun = true;
        if (replaying) { spinBonus(); break; }
        // An empty board, a beat, the envelope wheel, then R S T L N E: the picks wait for all of it
        drawBoard(blankRows(ev.rows), false);
        pending.unshift({ type: "bonus_spin" }, { type: "bonus_free", table: ev });
        return BONUS_EMPTY_MS;
      }
      break;
    case "bonus_spin":
      return { ms: spinBonus() };
    case "bonus_free":
      overlay({ who: "Every bonus round starts with", text: "R  S  T  L  N  E" });
      pending.unshift({ type: "bonus_lit", table: ev.table });
      return BONUS_FREE_MS;
    case "bonus_lit":
      hideOverlay();
      drawBoard(ev.table.rows, false);  // the free letters light up
      return BONUS_LIT_MS;
    case "thinking":
      thinkingSeat = ev.seat;
      renderControls();
      break;
    case "move": {
      moveInfo[ev.index] = ev;
      if (!replaying && staged(ev.seat)) {  // a breather after the last move before this one plays
        const gap = GAP_MS - (performance.now() - lastMoveAt);
        if (gap > 40) { pending.unshift(ev); return gap; }
      }
      prompt = null;
      thinkingSeat = null;
      mover = ev.seat;
      if (followPlay && (!mindOn || mindOn.has(mover))) { mindTab = mover; queueMind(); }  // its tab, as it plays
      renderControls();
      if (!replaying && LETTER_KINDS.has(ev.kind) && showCall(ev)) {  // every seat's letter, big; then a miss, or the tiles
        pending.unshift({ type: "called", move: ev });
        return CALL_MS;
      }
      if (!replaying && staged(ev.seat)) {
        if (SOLVE_KINDS.has(ev.kind)) {  // a beat on the board, then the answer, then the verdict
          pending.unshift({ type: "solving", move: ev });
          return SOLVE_LEAD_MS;
        }
        const choice = choiceOverlay(ev);
        if (choice) {  // a special wedge choice or the bonus picks, then what came of it
          overlay(choice);
          pending.unshift({ type: "chosen", move: ev });
          return CHOICE_MS;
        }
      }
      if (ev.wedge && !replaying) {  // the wheel turns first; its result shows once it stops
        spinTo(ev.wedge);
        pending.unshift({ type: "landed", move: ev });
        return { ms: SPIN_MS };
      }
      if (ev.wedge) spinTo(ev.wedge);
      addMove(ev);
      break;
    }
    case "solving":
      if (showSolve(ev.move)) {
        pending.unshift({ type: "verdict", move: ev.move });
        return SOLVE_MS;
      }
      addMove(ev.move);
      break;
    case "verdict":
      if (["wrong_solve", "bonus_missed", "forfeit"].includes(ev.move.outcome) && !ev.shown) {
        $("#call").classList.add("miss");
        $("#call-who").textContent = "Not it";
        pending.unshift({ ...ev, shown: true });
        return MISS_MS;
      }
      hideOverlay();
      addMove(ev.move);
      break;
    case "called":
      if (["missing", "repeated"].includes(ev.move.outcome) && !ev.shown) {  // the letter isn't there: say so
        showMiss(ev.move);
        pending.unshift({ ...ev, shown: true });
        return MISS_MS;
      }
      hideOverlay();
      addMove(ev.move);
      break;
    case "chosen": {
      const result = !ev.shown && choiceResult(ev.move);
      if (result) {
        overlay(result);
        pending.unshift({ ...ev, shown: true });
        return MISS_MS;
      }
      hideOverlay();
      addMove(ev.move);
      break;
    }
    case "hide":
      hideOverlay();
      lastMoveAt = performance.now() + ROUND_START_MS;  // the new board stands a little longer before its first move
      break;
    case "landed":
      addMove(ev.move);
      $("#wedge-line").innerHTML = `Wedge: <b>${escapeHtml(ev.move.wedge.text)}</b>`;
      if (replaying) break;
      landedOverlay(ev.move);  // the wedge, big over the board, before the letter it pays for
      pending.unshift({ type: "unland" });
      return LANDED_MS;
    case "unland":
      hideOverlay();
      break;
    case "thoughts":
      thoughts[ev.seat] = ev.lines;
      renderThoughts();
      break;
    case "mind":
      minds.push(ev);
      queueMind();
      break;
    case "read":
      reads.push(ev);
      queueMind();
      break;
    case "opponent":
      opponents.push(ev);
      queueMind();
      break;
    case "solved":
      drawBoard(ev.rows, true);
      $("#board").classList.add("solved");
      $("#category").textContent = ev.category;
      showSource(ev.source);
      const hold = ev.source ? SOURCE_MS : SOLVED_MS;  // a longer look when the puzzle's origin shows too
      showBanner(ev.bonus && !ev.solved ? `The answer was ${ev.answer}.` : lastMoveText());
      if (ev.bonus) bonusRevealed = true;  // the bonus board's hold stands in for the one before the final scores
      return replaying || mode === "replay" ? 0 : hold;  // the page holds the solved board itself: it may run behind the server; a replay's play() holds it
    case "round_over":
      addInfo(ev.text);
      showSource(ev.source);
      break;
    case "prompt":
      prompt = ev;
      renderControls();
      playEarlyKey();
      break;
    case "over":
      if (!replaying && !ev.held && !bonusRevealed) {  // let the result land on the stage before the final scores
        pending.unshift({ ...ev, held: true });
        return OVER_MS;
      }
      over = true;
      hideOverlay();
      renderOver(ev);
      break;
    case "stalled": {
      // A model's calls failed after their retries. The game waits: ask again, or let the seat lose the turn.
      thinkingSeat = null;
      const who = escapeHtml(seatName(ev.seat));
      const box = $("#controls");
      box.innerHTML = `<div class="error"><b>${who}</b>'s model didn't answer: ${escapeHtml(ev.text)}</div>
        <div class="actions"><button class="spin-btn" data-control="retry">Try again</button>
        <button data-control="skip">Skip the turn</button>
        <span class="label">Nothing was played yet, so trying again picks up right here. Skipping counts as ${who}'s forfeit.</span></div>`;
      box.querySelectorAll("[data-control]").forEach((b) => {
        b.onclick = () => {
          if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ control: b.dataset.control }));
          box.innerHTML = `<div class="waiting">${b.dataset.control === "retry" ? `Asking <b>${who}</b>'s model again…` : `Skipping <b>${who}</b>'s turn…`}</div>`;
        };
      });
      return 0;
    }
    case "retrying":
      thinkingSeat = ev.seat;
      renderControls();
      break;
    case "failed":
      over = true;
      if (!table) { setHash(""); showSetup(ev.text); return 0; }
      $("#controls").innerHTML = `<div class="error">${escapeHtml(ev.text)}</div>`;
      break;
  }
  return 0;
}

// ---------- Drawing the table ----------

// A seat's name on the page: a human's nickname, "You" when one human plays unnamed, or its number.
const nameOf = (i) => (seats[i] && seats[i].name) || null;
const isYou = (i) => i === me && !nameOf(i);
const seatName = (i) => nameOf(i) || (isYou(i) ? "You" : `Seat ${i + 1}`);

function renderTable() {
  const t = table;
  if (t.round) $("#round-line").textContent = `Round ${t.round}`;
  drawBoard(t.rows, false);
  $("#category").textContent = t.category;
  drawLetters(new Set(t.used));
  const bonus = !t.wheel.length && String(t.phase).startsWith("bonus");
  if (bonus) drawBonusWheel(); else drawWheel(t.wheel);
  $("#wheel-wrap").hidden = !t.wheel.length && !bonus;
  $("#wedge-line").innerHTML = bonus ? "An envelope, <b>sealed</b> until the end"
    : t.express ? "Riding the <b>Express</b>" : t.wedge ? `Wedge: <b>${escapeHtml(t.wedge.text)}</b>` : "";
  drawSeats();
  drawAnswer();
  renderControls();
}

function drawBoard(rows, solved) {
  const board = $("#board");
  board.innerHTML = "";
  const shown = new Set();
  const animate = !replaying && lastShown.size > 0;
  rows.forEach((row, r) => {
    const line = document.createElement("div");
    line.className = "row";
    row.forEach((ch, c) => {
      const tile = document.createElement("div");
      const key = `${r}:${c}`;
      if (ch === " ") tile.className = "tile gap";
      else if (ch === "_") tile.className = "tile hidden";
      else {
        tile.className = "tile shown";
        tile.textContent = ch;
        shown.add(key);
        if (animate && !lastShown.has(key)) { tile.classList.add("fresh"); tile.style.animationDelay = `${(c % 14) * 40}ms`; }
      }
      line.appendChild(tile);
    });
    board.appendChild(line);
  });
  lastShown = shown.size ? shown : new Set(["start"]);  // a blank board still counts as drawn
}

function drawLetters(used) {
  $("#letters").innerHTML = [...ALPHABET].map((c) =>
    `<span class="letter${VOWELS.has(c) ? " vowel" : ""}${used.has(c) ? " used" : ""}" aria-label="${c}${used.has(c) ? " used" : ""}">${c}</span>`).join("");
}

function drawSeats() {
  const t = table;
  $("#seats").innerHTML = t.seats.map((label, i) => {
    const kind = seats[i] ? seats[i].kind : "";
    const cards = (t.wild[i] ? `<span class="card">Wild Card</span>` : "") + (t.million[i] ? `<span class="card million">Million</span>` : "");
    const tag = ["llm", "hybrid", "decision"].includes(kind) && i !== me ? ` <span class="kind">(${kind === "llm" ? "model" : kind})</span>` : "";
    return `<div class="seat${t.turn === i && t.phase !== "game_over" ? " turn" : ""}">
      <div class="who">Seat ${i + 1} · <b>${escapeHtml(nameOf(i) || (isYou(i) ? "You" : short(label)))}</b>${tag}</div>
      <div class="bank">${money(t.banks[i])}</div>
      <div class="total">Total ${money(t.totals[i])}</div>
      <div class="cards">${cards}</div>
    </div>`;
  }).join("");
}

function drawAnswer() {
  const box = $("#answer");
  if (mode !== "replay" || !rp || !rp.reveal || !table) { box.hidden = true; return; }
  const round = rp.meta.rounds.find((r) => r.round === table.round) || (table.round === null ? rp.meta.rounds.find((r) => r.round === null) : null);
  box.hidden = !round;
  if (round) box.textContent = `Answer: ${round.answer}`;
}

const expandedThoughts = new Set();  // seats whose thinking the viewer opened in full

function thoughtLine(line) {  // --verbose working arrives indented under its move: keep the nesting
  const depth = line.length - line.trimStart().length;
  return depth ? `<p class="work" style="padding-left:${depth * 0.45}em">${escapeHtml(line.trim())}</p>` : `<p>${escapeHtml(line)}</p>`;
}

function renderThoughts() {
  if (mode === "play" && humans.length) return;  // live, it would give a bot's best guess away; a replay shows it all
  const box = $("#thinking");
  box.innerHTML = Object.keys(thoughts).sort().map((s) =>
    `<div class="think s${s}"><b>Seat ${Number(s) + 1} · ${escapeHtml(short(seats[s] ? seats[s].label : ""))}</b>
      <div class="think-body${expandedThoughts.has(s) ? " open" : ""}">${thoughts[s].map(thoughtLine).join("")}</div>
      <button class="more" data-seat="${s}" hidden>${expandedThoughts.has(s) ? "Show less" : "Show all"}</button></div>`).join("");
  box.querySelectorAll(".think").forEach((t) => {  // a button only where six lines don't hold it all
    const body = t.querySelector(".think-body"), more = t.querySelector(".more");
    more.hidden = !(body.classList.contains("open") || body.scrollHeight > body.clientHeight + 2);
    more.onclick = () => {
      const s = more.dataset.seat;
      if (expandedThoughts.has(s)) expandedThoughts.delete(s); else expandedThoughts.add(s);
      renderThoughts();
    };
  });
}

// The bot's read: what each bot or hybrid made of the board when it last moved, its confidence over the round, and
// its work, each number it chose by worked out term by term (logged by web games from 2026-12-09). It comes only
// when no human plays (the server holds it back, as it does the Thinking panel). The seats shown and a picked item
// survive a replay's seek; a new game or replay resets them.

const MOVE_NAMES = { spin: "Spin", buy_vowel: "Buy a vowel", solve: "Solve" };
const PLAN_NAMES = { spin: "Spin again", solve: "Solve" };
const BUSTS = { bankrupt: "loses its bank and turn", lose_a_turn: "loses its turn" };
// A chance reads 0% or 100% only when it is one: 99.5% to hit is 99.5%, and the letter it trails is likelier
const pct = (p) => {
  const v = p * 100;
  if (v >= 99.5 && v < 100 - 1e-6) return `${Math.min(v, 99.9).toFixed(1)}%`;
  if (v > 1e-6 && v < 0.5) return `${Math.max(v, 0.1).toFixed(1)}%`;
  return `${Math.round(v)}%`;
};
const worth = (v, win) => (win ? `${(v * 100).toFixed(1)}%` : (v < 0 ? "−" : "") + money(Math.round(Math.abs(v))));
const copies = (n) => Number(n).toFixed(1);
const frac = (n) => {  // wedges: the Million wedge's thirds read as ⅓ and ⅔
  const thirds = Math.round(n * 3);
  if (Math.abs(n * 3 - thirds) > 0.01) return n.toFixed(2);
  const whole = Math.floor(thirds / 3), part = ["", "⅓", "⅔"][thirds % 3];
  return whole && part ? `${whole}${part}` : part || String(whole);
};
const isBot = (s) => !!(seats[s] && (seats[s].kind === "bot" || seats[s].kind === "hybrid"));
const seatTitle = (i) => `Seat ${i + 1} · ${escapeHtml(short(seats[i] ? seats[i].label : ""))}`;
// One line in the sidebar's seat list: a bot's strategy words would push a hybrid's model out of sight; the full name
// is the line's hover text and its card's heading
const seatBrief = (i) => `Seat ${i + 1} · ${escapeHtml(short(seats[i] ? seats[i].label : "").replace(/^(bot v\S+) \([^)]*\)/, "$1"))}`;
const ordinal = (n) => `${n}${[11, 12, 13].includes(n % 100) ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th"}`;

function queueMind() {  // one drawing a frame: a seek handles a whole game's events at once
  if (mindQueued) return;
  mindQueued = true;
  requestAnimationFrame(() => { mindQueued = false; renderMind(); });
}

function roundAnswer(round) {  // a replay's answer for the round, when its switch shows it
  if (mode !== "replay" || !rp || !rp.reveal) return null;
  const r = rp.meta.rounds.find((x) => x.round === round);
  return r ? r.answer : null;
}

// The bot's read is a sidebar: docked beside the page on a wide screen, so the board, the wheel and the banks stay in
// view, and a drawer over the dimmed page on a narrow one. It is there when no human plays a live game, and in every
// replay. Open or shut is remembered in the browser, apart for each kind of screen.
const DOCKED = matchMedia("(min-width: 1200px)");
const WORK_SAVED = "rstlne.workopen";
let workOpen = store.get(WORK_SAVED, false);  // the work under a formula: shut at first
// Follow play: the card switches to each seat's tab as it moves, so when the turn passes, the last read of the seat
// that lost it (often the miss that lost it) stays up until the next seat's first move. Off at first, remembered
const FOLLOW_SAVED = "rstlne.followplay";
let followPlay = store.get(FOLLOW_SAVED, false);
const readKey = () => (DOCKED.matches ? "rstlne.readopen" : "rstlne.readdrawer");
const readAvailable = () => !$("#game").hidden && seats.length > 0 && (mode === "replay" || !humans.length);
const isReadOpen = () => store.get(readKey(), DOCKED.matches);
const readButton = () => `<button class="chip${isReadOpen() ? " on" : ""}" data-t="read" aria-pressed="${isReadOpen()}" title="The bot's read (R)">The bot's read</button>`;

function toggleRead(open = !isReadOpen()) {
  store.set(readKey(), open);
  mindTall = {};
  renderMind();
}
DOCKED.addEventListener("change", () => { mindTall = {}; queueMind(); });
$("#read-close").onclick = () => toggleRead(false);
$("#read-dim").onclick = () => toggleRead(false);

function renderMind() {
  const avail = readAvailable(), open = avail && isReadOpen();
  $("#read-side").hidden = !open;
  $("#read-dim").hidden = !open || DOCKED.matches;
  document.body.classList.toggle("read-open", open && DOCKED.matches);
  document.querySelectorAll('[data-t="read"]').forEach((b) => { b.classList.toggle("on", open); b.setAttribute("aria-pressed", String(open)); });
  if (!open) return;
  const all = seats.map((_, i) => i);
  const last = [...minds, ...reads].sort((a, b) => a.move - b.move).pop();
  const round = table ? table.round : last ? last.round : 1;
  if (!mindOn) mindOn = new Set(all);
  const latest = {}, called = {};  // each seat's latest read this round, and its latest letter call's
  for (const p of minds) if (p.round === round) latest[p.seat] = p;
  for (const r of reads) if (r.round === round) called[r.seat] = r;
  const on = all.filter((s) => mindOn.has(s));
  if (!on.includes(mindTab)) mindTab = on.length ? on[0] : null;
  const charts = MIND_CHARTS.filter((c) => mindCharts.has(c.key)).map((c) => mindChart(c, round, on, latest, called)).join("");
  const follow = `<button type="button" class="tog follow${followPlay ? " on" : ""}" data-follow aria-pressed="${followPlay}" title="Switch to each seat's tab as it plays (F)">Follow play</button>`;
  const tabs = on.length > 1 ? `<div class="mind-tabs"><div role="tablist">${on.map((s) =>
    `<button type="button" role="tab" class="mind-tab${s === mindTab ? " on" : ""}" aria-selected="${s === mindTab}" data-tab="${s}"><span class="dot s${s}"></span>Seat ${s + 1}</button>`).join("")}</div>${follow}</div>` : "";
  const card = mindTab == null ? `<p class="mind-note mind-pick">Pick a seat to see its read.</p>`
    : isBot(mindTab) ? mindCard(latest[mindTab], mindTab, called[mindTab]) : readCard(called[mindTab], mindTab);
  const box = $("#mind");
  box.innerHTML = mindSeats(all, latest, called) + mindChartBar() + (charts ? `<div class="mind-charts">${charts}</div>` : "") + tabs + card;
  // The card never shrinks during a game, whichever seat it shows, so what's under it stays put as the reads change
  box.querySelectorAll(".mind-card").forEach((c) => {
    mindTall.card = Math.max(mindTall.card || 0, c.offsetHeight);
    c.style.minHeight = `${mindTall.card}px`;
  });
  box.querySelectorAll("figure.mind-chart[data-chart]").forEach(wireChart);
  box.querySelectorAll("figure.work-chart[data-opp]").forEach(wireOpponent);
  box.querySelectorAll("figure.work-chart[data-trust]").forEach(wireTrust);
  box.querySelectorAll("[data-chart]:not(figure)").forEach((b) => {
    b.onclick = () => {
      if (!mindCharts.delete(b.dataset.chart)) mindCharts.add(b.dataset.chart);
      store.set(CHARTS_SAVED, [...mindCharts]);
      renderMind();
    };
  });
  box.querySelectorAll("[data-toggle]").forEach((b) => {
    b.onclick = () => { const s = Number(b.dataset.toggle); if (!mindOn.delete(s)) { mindOn.add(s); mindTab = s; } renderMind(); };
  });
  box.querySelectorAll("[data-tab]").forEach((b) => { b.onclick = () => { mindTab = Number(b.dataset.tab); renderMind(); }; });
  box.querySelectorAll("[data-follow]").forEach((b) => { b.onclick = () => toggleFollow(); });
  box.querySelectorAll("[data-pick]").forEach((b) => {
    b.onclick = () => {  // a pick may open charts: the card takes its new height, then holds it as the reads change
      mindPick[b.dataset.seat] = { move: Number(b.dataset.move), key: b.dataset.pick };
      mindTall = {};
      renderMind();
    };
  });
  box.querySelectorAll("[data-work]").forEach((b) => {
    b.onclick = () => { workOpen = !workOpen; store.set(WORK_SAVED, workOpen); mindTall = {}; renderMind(); };
  });
}
window.addEventListener("resize", () => { mindTall = {}; queueMind(); });  // a new width, new heights

function toggleFollow() {  // on, it goes straight to the seat that moved last
  followPlay = !followPlay;
  store.set(FOLLOW_SAVED, followPlay);
  if (followPlay && mover !== null && (!mindOn || mindOn.has(mover))) mindTab = mover;
  renderMind();
}

// A replay's log may not keep the reader's reads (an older log, or a game a human played): the server reads its
// letter calls, a few seconds' work, and they join the replay's moves
async function fetchReads(name) {
  readsFetch = "loading";
  queueMind();
  try {
    const r = await fetch(`/api/logs/${encodeURIComponent(name)}/reads`);
    const data = await r.json();
    if (!rp || rp.meta.name !== name) return;
    if (!r.ok) throw new Error(data.detail || r.statusText);
    const missing = [...(rp.meta.letter_calls > rp.meta.reads ? data.reads : []),  // only what the log doesn't keep
                     ...(!rp.meta.opponents_logged ? data.opponents || [] : [])];
    for (const ev of missing) if (rp.groups[ev.move]) rp.groups[ev.move].push(ev);
    const here = (ev) => ev.move <= rp.pos;
    reads = reads.concat(missing.filter((ev) => ev.type === "read" && here(ev))).sort((a, b) => a.move - b.move);
    opponents = opponents.concat(missing.filter((ev) => ev.type === "opponent" && here(ev))).sort((a, b) => a.move - b.move);
    readsFetch = "done";
  } catch (err) {
    if (!rp || rp.meta.name !== name) return;
    readsFetch = String(err.message || err);
  }
  queueMind();
}
const readsNote = () => (mode !== "replay" || !readsFetch || readsFetch === "done" ? ""
  : readsFetch === "loading" ? "The reader is reading this game's moves…" : `The reader couldn't read this log: ${escapeHtml(readsFetch)}`);

// The seats, each one a toggle: a bot's line gives its best answer as it last moved, any other seat's its last call
function mindSeats(all, latest, called) {
  const rows = all.map((s) => {
    const m = latest[s], r = called[s];
    const now = isBot(s) ? (!m ? "no move yet this round" : m.best ? `${pct(m.confidence)} sure · ${escapeHtml(m.best)}` : "no answer in sight")
      : r ? `called ${r.letter}: ${r.repeat ? "already called" : `${pct(r.p)} to hit, ${standing(r)}`}` : readsNote() || "no letter called yet this round";
    return `<button type="button" class="mind-seat${mindOn.has(s) ? " on" : ""}" data-toggle="${s}" aria-pressed="${mindOn.has(s)}" title="${seatTitle(s)}"><span class="dot s${s}"></span><b>${seatBrief(s)}</b><small>${now}</small></button>`;
  }).join("");
  return `<div class="mind-seats"><h3>Seats shown</h3><div class="mind-seat-row">${rows}</div></div>`;
}

// The charts: each one a toggle, saved in the browser, plotting every shown seat over this round's moves.
// Expected dollars and chance to win are what the bot chose at each move, valued both ways in every round: the one
// it plays for is the worth it chose by, and the other comes from its work (logs before 9 December 2026 have only
// the one it played for).
const CHARTS_SAVED = "rstlne.mindcharts";
const isWin = (p) => !!(p.win || (p.letters && p.letters.win_mode));
const dollarsOf = (p) => (p.work && p.work.chosen ? p.work.chosen.dollars : isWin(p) ? null : chosen(p).v);
const winOf = (p) => (p.work && p.work.chosen && p.work.chosen.win != null ? p.work.chosen.win : isWin(p) ? chosen(p).v : null);
const MIND_CHARTS = [
  { key: "confidence", title: "Confidence", note: "in its best answer", y: (p) => p.confidence,
    tip: (p) => (p.best ? `${escapeHtml(p.best)}, ${pct(p.confidence)} sure` : "No answer in sight")
      + (Math.abs(p.raw - p.confidence) >= 0.005 ? ` (raw ${pct(p.raw)})` : "") },
  { key: "dollars", title: "Expected dollars", note: "this round, cards included", money: true, y: dollarsOf,
    tip: (p) => `${money(Math.round(dollarsOf(p)))}: ${chosen(p).what}` },
  { key: "win", title: "Chance to win", y: winOf,
    tip: (p) => `${worth(winOf(p), true)} to win: ${chosen(p).what}${isWin(p) ? "" : ", as its win objective rates it (it plays this round for money)"}` },
  { key: "steal", title: "Steal odds", note: "an opponent solves first", y: (p) => p.p_steal, tip: (p) => `${pct(p.p_steal)} an opponent solves before its next turn` },
  { key: "shown", title: "Board showing", y: (p) => p.shown, tip: (p) => `${pct(p.shown)} of the board showing` },
  { key: "oov", title: "Outside its word lists", note: "share of its answers", y: (p) => p.oov, tip: (p) => `${pct(p.oov)} of its answers outside its word lists` },
  { key: "calls", title: "Letter calls", note: "the reader's odds; ○ the best open letter", reads: true, y: (r) => r.p,
    tip: (r) => `${r.letter}: ${r.repeat ? "already called" : `${pct(r.p)} to hit, ${standing(r)}`}${r.rank === 1 ? "" : `; the best, ${r.best[0]}, ${pct(r.best[1])}`}${r.repeat ? "" : `; ${found(r)}`}` },
];
let mindCharts = new Set(store.get(CHARTS_SAVED, ["confidence", "calls"]).flatMap((k) => (k === "worth" ? ["dollars", "win"] : [k])));
if (!store.get("rstlne.callsadded", false)) { mindCharts.add("calls"); store.set("rstlne.callsadded", true); }  // new on 9 December 2026: on once
const found = (r) => (r.repeat ? "called before" : r.found ? `found ${r.found}` : "not there");
const standing = (r) => (r.repeat ? "already called" : `${ordinal(r.rank)} of ${r.open}`);

function chosen(p) {  // what it chose at this move and its worth: the known answer's plan, a move, or its letter
  if (p.planner && p.planner_values[p.planner] != null) {
    return { v: p.planner_values[p.planner], what: `knows the answer, ${(PLAN_NAMES[p.planner] || p.planner).toLowerCase()}` };
  }
  const keys = Object.keys(p.values);
  if (keys.length) {
    const k = p.chose in p.values ? p.chose : keys.sort((a, b) => p.values[b] - p.values[a])[0];
    return { v: p.values[k], what: (MOVE_NAMES[k] || k).toLowerCase() };
  }
  const r = p.letters && p.letters.ranked && p.letters.ranked[0];
  return r && r[3] != null ? { v: r[3], what: `${p.letters.verb.toLowerCase()} ${r[0]}` } : { v: null, what: "" };
}

function niceTop(v) {  // the dollar axis's top: the next 1, 2, 2.5 or 5 times a power of ten
  if (!(v > 0)) return 1000;
  const e = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * e).find((t) => v <= t);
}
const shortMoney = (v) => (v >= 1000 ? `$${+(v / 1000).toFixed(1)}k` : money(Math.round(v)));

function mindChartBar() {
  return `<div class="mind-bar"><h3>Charts</h3><div class="chips">${MIND_CHARTS.map((c) =>
    `<button type="button" class="tog${mindCharts.has(c.key) ? " on" : ""}" data-chart="${c.key}" aria-pressed="${mindCharts.has(c.key)}">${c.title}</button>`).join("")}</div></div>`;
}

function mindChart(def, round, on, latest, called) {
  const src = def.reads ? reads : minds;
  const all = src.filter((p) => p.round === round);
  const pts = all.filter((p) => on.includes(p.seat) && def.y(p) != null);
  const xs = [...minds, ...reads].filter((p) => p.round === round).map((p) => p.move);  // the whole round's moves, so a toggle never rescales a chart
  const x0 = xs.length ? Math.min(...xs) : 0;
  const x1 = x0 + Math.max(10, Math.ceil((Math.max(x0, ...xs) - x0 + 1) / 10) * 10);  // widens ten moves at a time
  const dollars = !!def.money;
  const top = dollars ? niceTop(Math.max(0, ...all.map((p) => def.y(p) || 0))) : 1;  // every seat's, so a toggle never rescales it
  const label = (v) => (dollars ? shortMoney(v) : pct(v));
  const W = 360, H = 112, L = 36, R = 8, T = 8, B = 6;
  const X = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R);
  const Y = (y) => T + (1 - Math.max(0, Math.min(y, top)) / top) * (H - T - B);
  let svg = [0, 0.5, 1].map((g) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${Y(g * top)}" y2="${Y(g * top)}"/>
    <text class="axis" x="${L - 5}" y="${Y(g * top) + 3}" text-anchor="end">${label(g * top)}</text>`).join("");
  const sure = def.key === "confidence" && (all.find((p) => p.sure_at != null) || minds.find((p) => p.sure_at != null));
  if (sure) svg += `<line class="sure" x1="${L}" x2="${W - R}" y1="${Y(sure.sure_at)}" y2="${Y(sure.sure_at)}"/>
    <text class="axis" x="${L + 4}" y="${Y(sure.sure_at) + 11}">sure, ${pct(sure.sure_at)}</text>`;
  const bySeat = {};
  for (const p of pts) (bySeat[p.seat] ||= []).push(p);
  for (const [s, list] of Object.entries(bySeat)) {
    if (list.length > 1) svg += `<polyline class="line s${s}" points="${list.map((p) => `${X(p.move)},${Y(def.y(p))}`).join(" ")}"/>`;
  }
  // the best open letter's odds: a ring, over the dot, when the call wasn't a top pick (within 2 points of the best,
  // as in the letter study) or was a letter called before
  const missed = def.reads ? pts.filter((r) => r.top === false || r.repeat) : [];
  svg += missed.map((r) => `<line class="gap" x1="${X(r.move)}" x2="${X(r.move)}" y1="${Y(r.p)}" y2="${Y(r.best[1])}"/>`).join("");
  const now = new Set(on.map((s) => (def.reads ? called : latest)[s]));
  svg += pts.map((p) => `<circle class="pt s${p.seat}${now.has(p) ? " now" : ""}" cx="${X(p.move)}" cy="${Y(def.y(p))}" r="${now.has(p) ? 5.5 : 4}"/>`).join("");
  svg += missed.map((r) => `<circle class="best s${r.seat}" cx="${X(r.move)}" cy="${Y(r.best[1])}" r="3.5"/>`).join("");
  svg += pts.map((p) => `<circle class="hit" data-i="${src.indexOf(p)}" cx="${X(p.move)}" cy="${Y(def.y(p))}" r="10"/>`).join("");
  // which one it plays for this round, from its reads (a strategy can play every round for either)
  const plays = all.length ? (all.some(isWin) ? "win" : "dollars") : null;
  const title = def.title;
  const note = def.key === "win" && plays === "dollars" ? "as its win objective rates it"
    : def.key === "dollars" && plays === "win" ? "cards included; it plays to win" : def.note;
  return `<figure class="mind-chart" data-chart="${def.key}"><h3>${title}${note ? ` <span>${note}</span>` : ""}</h3>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${title} at each of each shown seat's moves this round">${svg}</svg>
    <div class="mind-tip" hidden></div></figure>`;
}

function placeTip(fig, tip, c, html) {  // over the point, inside the figure
  tip.innerHTML = html;
  tip.hidden = false;
  const box = fig.getBoundingClientRect(), at = c.getBoundingClientRect();
  const left = at.left - box.left + at.width / 2;
  tip.style.left = `${Math.min(Math.max(left - 110, 0), box.width - 220)}px`;
  tip.style.top = `${at.top - box.top - tip.offsetHeight - 4}px`;
}

function wireChart(fig) {
  const def = MIND_CHARTS.find((c) => c.key === fig.dataset.chart);
  const tip = fig.querySelector(".mind-tip");
  fig.querySelectorAll(".hit").forEach((c) => {
    const p = (def.reads ? reads : minds)[Number(c.dataset.i)];
    c.onmouseenter = () => {
      const mv = moveInfo[p.move];
      placeTip(fig, tip, c, `<b>Move ${p.move} · Seat ${p.seat + 1}</b><br>${def.tip(p)}` + (mv ? `<br><span>${escapeHtml(mv.text)}</span>` : ""));
    };
    c.onmouseleave = () => { tip.hidden = true; };
    if (mode === "replay") { c.style.cursor = "pointer"; c.onclick = () => seek(p.move); }
  });
}

function mindAnswers(m, answer, title = "Top answers", none = "No move yet this round") {  // always five rows and a line under them, so the card keeps its shape
  const list = m ? m.answers : [];
  const rows = [0, 1, 2, 3, 4].map((i) => {
    if (!list[i]) return `<li class="empty"><span class="ans">${i ? "" : m ? "No answer in sight yet" : none}</span></li>`;
    const [a, p] = list[i];
    return `<li class="${i === 0 ? "best" : ""}${answer && a === answer ? " right" : ""}"><span class="ans">${escapeHtml(a)}</span><span class="pct">${pct(p)}</span></li>`;
  }).join("");
  let tail = "";
  if (m) {
    const others = m.distinct - list.length;
    const rest = Math.max(0, 1 - list.reduce((s, [, p]) => s + p, 0) - m.oov);
    tail = [others > 0 ? `${others} other answer${others > 1 ? "s" : ""} ${pct(rest)}` : "",
            m.oov >= 0.005 ? `outside its word lists ${pct(m.oov)}` : ""].filter(Boolean).join(" · ");
  }
  const missing = answer && !list.some(([a]) => a === answer) ? `<p class="mind-note">The answer, ${escapeHtml(answer)}, isn't among them.</p>` : "";
  return `<div class="mind-answers"><h3>${title}</h3><ol>${rows}</ol>
    <p class="mind-note">${tail ? tail[0].toUpperCase() + tail.slice(1) : "&nbsp;"}</p>${missing}</div>`;
}

// One seat's read: its answers, then three rows of chips (the turn's moves, the letters, the odds), each in its place
// even when it has nothing this move. A chip shows its work below; the work starts on what the bot chose. A pick
// holds for that move, and the steal odds or win chance hold until another pick.
function mindCard(m, seat, r) {
  // A letter call weighs no moves: show the turn choice that led to it, as the Thinking panel does
  const turn = !m ? null : Object.keys(m.values).length || m.planner ? m
    : [...minds].reverse().find((p) => p.seat === m.seat && p.round === m.round && p.move < m.move && (Object.keys(p.values).length || p.planner));
  let moves = [m && m.win ? "Chance to win" : "Worth", []], chosen = null;
  if (turn && turn.planner) {
    chosen = `plan:${turn.planner}`;
    moves = ["Knows the answer", Object.entries(turn.planner_values).map(([k, v]) =>
      ({ key: `plan:${k}`, name: PLAN_NAMES[k] || k, value: worth(v, turn.win), on: k === turn.planner }))];
  } else if (turn && Object.keys(turn.values).length) {
    const chose = turn.chose || Object.entries(turn.values).sort((a, b) => b[1] - a[1])[0][0];
    chosen = `move:${chose}`;
    moves = [turn.win ? "Chance to win" : "Worth", Object.entries(turn.values).map(([k, v]) =>
      ({ key: `move:${k}`, name: MOVE_NAMES[k] || k, value: worth(v, turn.win), on: k === chose }))];
  }
  const ranked = m && m.letters && m.letters.ranked ? m.letters.ranked : [];
  const win = !!(m && m.letters && m.letters.win_mode);
  const letters = [ranked.length ? m.letters.verb : "Letters", ranked.map(([k, p, n, v], i) => ({ key: `letter:${k}`, name: k, value: pct(p), on: i === 0,
    title: `${copies(n)} copies expected${v == null ? "" : `, ${win ? "chance to win" : "worth"} ${worth(v, win)}`}` }))];
  const odds = ["Odds", []];
  if (m && m.p_steal != null) odds[1].push({ key: "steal", name: "Opponent solves first", value: pct(m.p_steal) });
  if (m && m.work && m.work.goal) odds[1].push({ key: "goal", name: "Taking the round", value: `${worth(m.work.goal.chance, true)} to win` });
  const hybrid = seats[seat] && seats[seat].kind === "hybrid";  // its own odds mix in its model's answer; the reader's don't
  const call = [hybrid ? "Reader alone" : "Reader", r ? [{ key: "call", name: r.repeat ? r.letter : `${r.letter} ${pct(r.p)}`, value: standing(r), title: `move ${r.move}: ${found(r)}` }] : []];
  const others = seats.map((_, i) => i).filter((i) => i !== seat && opponents.some((e) => e.observer === seat && e.seat === i));
  const opp = ["Opponents", others.map((i) => {
    const trail = opponents.filter((e) => e.observer === seat && e.seat === i);
    return { key: `opp:${i}`, name: `Seat ${i + 1}`, value: `${pct(trail[trail.length - 1].after)} LLM-like`,
             title: `from ${trail.length} choice${trail.length === 1 ? "" : "s"} it could have solved on` };
  })];
  const asked = hybrid && m ? latestAsk(seat, m.round) : null;
  const ask = ["Its model", asked ? [{ key: "ask", name: modelOf(seat), value: (ASKED[asked.asked.status] || (() => asked.asked.status))(asked.asked),
                                       title: asked.asked.answer ? `move ${asked.move}: ${asked.asked.answer}` : `move ${asked.move}` }] : []];
  const rows = [moves, letters, odds, opp, ...(hybrid ? [ask] : []), call];
  const none = ["—", "no letter this move", "—", "no choice of theirs to read yet", ...(hybrid ? ["not asked this round"] : []), "no letter called yet this round"];

  const keys = rows.flatMap(([, cs]) => cs.map((c) => c.key));
  const saved = mindPick[seat];
  const lasting = (k) => ["steal", "goal", "call", "ask"].includes(k) || k.startsWith("opp:");  // they hold until another pick
  const holds = saved && keys.includes(saved.key) && ((m && saved.move === m.move) || lasting(saved.key));
  const own = (k) => k.startsWith("opp:");  // how it reads an opponent, whether or not it has moved this round
  const key = holds && (m || own(saved.key)) ? saved.key : !m ? null : turn === m && chosen ? chosen : ranked.length ? `letter:${ranked[0][0]}` : keys[0];
  const chips = rows.map(([title, cs], r) => `<h3>${escapeHtml(title)}</h3><div class="chips">${cs.length ? cs.map((c) =>
    `<button type="button" class="opt${c.on ? " on" : ""}${c.key === key ? " sel" : ""}" data-seat="${seat}" data-move="${m ? m.move : 0}" data-pick="${escapeHtml(c.key)}"${c.title ? ` title="${escapeHtml(c.title)}"` : ""}>${escapeHtml(c.name)} <b>${c.value}</b></button>`).join("")
    : `<span class="none">${none[r]}</span>`}</div>`).join("");
  const blank = (note) => `<div class="work"><p class="mind-note">${note}</p></div>`;
  const work = key && own(key) ? opponentWork(seat, Number(key.slice(4))) : !m ? blank("No move yet this round.") : (key && showWork(key, m, turn, r))
    || blank(m.round ? "This move weighed nothing." : "In the bonus round it shows its answers alone.");
  return `<article class="mind-card" data-seat="${seat}">
    <div class="mind-head"><span class="dot s${seat}"></span><b>${seatTitle(seat)}</b>
      <span>${m ? `move ${m.move}${m.round ? "" : " · bonus round"} · ${pct(m.shown)} of the board showing` : "no move yet this round"}</span></div>
    <div class="mind-body">${mindAnswers(m, m ? roundAnswer(m.round) : null)}
      <div class="mind-side"><div class="mind-rows">${chips}</div>${work}</div></div>
    ${m && m.ask ? `<p class="mind-foot">${escapeHtml(m.ask)}</p>` : ""}</article>`;
}

// Any other seat's card: the reader's read of its latest letter call this round, on the board as it stood
function readCard(r, seat) {
  const by = r && r.reader === "frequency" ? "letter frequency (no word data)" : r ? `bot v${r.version}'s reader` : "";
  const waiting = readsNote() || "Its letter calls show here, each judged by the bot's reader on the board as it stood.";
  return `<article class="mind-card" data-seat="${seat}">
    <div class="mind-head"><span class="dot s${seat}"></span><b>${seatTitle(seat)}</b>
      <span>${r ? `move ${r.move} · ${pct(r.shown)} of the board showing · ${by}` : "no letter called yet this round"}</span></div>
    <div class="mind-body">${mindAnswers(r, r ? roundAnswer(r.round) : null, "The reader's top answers before the call", "No letter called yet this round")}
      <div class="mind-side">${r ? callWork(r) : `<div class="work"><p class="mind-note">${waiting}</p></div>`}</div></div></article>`;
}

// The work behind one chip, from the bot's record (rstlne/players/bot/work.py)

function showWork(key, m, turn, r) {
  const [kind, name] = key.split(":");
  if (kind === "call") return r ? callWork(r, r.move !== m.move) : "";
  if (kind === "ask") { const p = latestAsk(m.seat, m.round); return p ? askWork(p, m.seat) : ""; }
  const src = kind === "move" || kind === "plan" ? turn : m;
  const w = src && src.work;
  if (!w) return `<div class="work"><p class="mind-note">No work in this log: only web games from 9 December 2026 on record it.</p></div>`;
  if (w.error) return `<div class="work"><p class="mind-note">The bot couldn't show this one (${escapeHtml(w.error)}).</p></div>`;
  const win = !!w.win, steal = src.p_steal || 0;
  if (kind === "move") {
    const mv = w.moves && w.moves[name];
    if (!mv) return "";
    if (name === "solve") return solveWork(mv, win, steal);
    if (name === "spin") return spinWork(mv, win);
    return letterWork(`Buy ${mv.letter} for ${money(mv.cost)}`, mv.letter, mv, win, steal, mv.odds);
  }
  if (kind === "plan") return w.plan ? planWork(name, w.plan, win) : "";
  if (kind === "letter") {
    const l = (w.letters || []).find((x) => x.letter === name);
    return l ? letterWork(l.label || name, name, l.worth, win, steal, l.odds) : "";
  }
  if (kind === "steal") return w.steal ? stealWork(w.steal, seats[m.seat] && seats[m.seat].kind === "hybrid") : "";
  return w.goal ? goalWork(w.goal, m.seat) : "";
}

const line = (html, cls) => `<div${cls ? ` class="${cls}"` : ""}>${html}</div>`;

// A formula, and under it each term on its own row, shut until "Show the work" (remembered in the browser)
function workBox(title, eq, rows, figures = "") {  // figures show whether the work is open or shut
  const more = rows.length ? `<button type="button" class="more" data-work aria-expanded="${workOpen}">${workOpen ? "Hide the work" : "Show the work"}</button>` : "";
  return `<div class="work${workOpen ? "" : " shut"}"><p class="eq"><b>${title}</b>${eq ? ` ${eq}` : ""}</p>${figures}`
    + (rows.length && workOpen ? `<dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>` : "") + more + "</div>";
}

// A letter call judged by the reader: its odds against every open letter of its kind, the best of them, and the
// letter English frequency order calls next (rstlne/web/reads.py)
function callWork(r, earlier = false) {
  const kind = r.vowel ? "vowel" : "consonant";
  const verb = (moveInfo[r.move] || {}).kind === "buy_vowel" ? "Bought" : "Called";
  const tied = r.odds.filter(([, p]) => Math.abs(p - r.p) < 1e-9).length > 1 ? ", tied" : "";
  const best = `the best, ${r.best[0]}, hits ${pct(r.best[1])} with ${copies(r.best[2])} copies`;
  const rank = r.repeat ? `${r.letter} was called before this round, so it wasn't open; of the ${r.open} open ${kind}s, ${best}`
    : r.rank === 1 ? `the best of ${r.open} open ${kind}s${tied}`
    : `${ordinal(r.rank)} of ${r.open} open ${kind}s${tied}; ${best}`;
  const order = r.rule[0] === r.letter ? `English frequency order calls ${r.letter} next too`
    : `English frequency order calls ${r.rule[0]} next: ${pct(r.rule[1])} to hit`;
  const strip = `<div class="strip">${r.odds.map(([k, p]) =>
    `<span class="${[k === r.letter ? "called" : "", k === r.best[0] ? "best" : ""].join(" ").trim()}">${k}<b>${pct(p)}</b></span>`).join("")}</div>`;
  const eq = r.repeat ? `<b>already called</b>` : `${pct(r.p)} to hit, ${standing(r)}: <b>${found(r)}</b>`;
  return workBox(`${verb} ${r.letter}${earlier ? ` at move ${r.move}` : ""}`, eq, [
    ["Rank", rank], ["Order", order], ["Open", strip], ...(r.repeat ? [] : [["Odds", oddsHtml(r.letter, r.breakdown)]]),
  ]);
}

// Solving: what it banks, and in win mode the chance to win that gives
function banks(banked, bank, won, win) {
  const V = (v) => worth(v, win);
  const what = banked > bank + 0.5 ? `the ${money(Math.round(banked))} minimum` : money(Math.round(banked));
  if (win) return `banks ${what}: ${V(won)} to win`;
  const cards = won - banked;
  return `banks ${what}${cards > 0.5 ? `, plus ${money(Math.round(cards))} for the cards it holds` : ""}`;
}

// Holding the wheel at confidence c: it takes the round before an opponent does with the race's chance
function held(l, win, steal, lead = "") {
  const V = (v) => worth(v, win);
  const terms = win || Math.abs(l.stolen) > 0.5 ? `${pct(l.race)} × ${V(l.won)} + ${pct(1 - l.race)} × ${V(l.stolen)}` : `${pct(l.race)} × ${V(l.won)}`;
  const t = pct(l.turn);
  const turn = l.turn - l.c > 0.005 ? `; ${t} is how often a bot solves on a turn at this board` : "";
  const solving = win || Math.abs(l.won - l.bank) > 0.5 ? line(`solving ${banks(l.banked, l.bank, l.won, win)}`, "sub") : "";
  return line(`${lead}at ${pct(l.c)} sure, it takes the round: ${terms} = <b>${V(l.total)}</b>`) + solving
    + line(`takes the round ${pct(l.race)} = ${t} ÷ (${t} + ${pct(1 - l.turn)} × ${pct(steal)} steal odds)${turn}`, "sub");
}

// The wheel passing: an opponent solves first, or it comes back
function passes(p, win) {
  const V = (v) => worth(v, win);
  return line(`the wheel passes: ${pct(p.steal)} stolen × ${V(p.stolen)} + ${pct(1 - p.steal)} back × ${V(p.back.total)} = <b>${V(p.total)}</b>`)
    + held(p.back, win, p.steal, "back to it ");
}

function solveWork(w, win, steal) {
  const V = (v) => worth(v, win);
  return workBox("Solve", `= ${pct(w.c)} right × ${V(w.won)} + ${pct(1 - w.c)} wrong × ${V(w.wrong.total)} = <b>${V(w.total)}</b>`, [
    ["Right", banks(w.banked, w.bank, w.won, win)],
    ["Wrong", passes(w.wrong, win)],
  ]);
}

function wedgeCells(list, win, note) {
  const V = (v) => worth(v, win);
  return `<div class="cells">${[...list].sort((a, b) => b.value - a.value).map((g) =>
    `<span><span>${escapeHtml(g.wedge)} <i>×${frac(g.wedges)}</i></span><b>${V(g.value)}</b><small>${note(g)}</small></span>`).join("")}</div>`;
}

function spinWork(w, win) {
  return workBox("Spin", `= the average over its 24 wedges = <b>${worth(w.total, win)}</b>`, [
    ["Wedges", wedgeCells(w.wedges, win, (g) => (g.letter ? `calls ${g.letter}` : BUSTS[g.kind] || ""))],
  ]);
}

function letterWork(title, letter, w, win, steal, odds) {
  const V = (v) => worth(v, win);
  const rows = [];
  let eq = "";
  if (w) {
    eq = `= ${pct(w.p)} hit × ${V(w.hit.total)} + ${pct(1 - w.p)} miss × ${V(w.miss.total)} = <b>${V(w.total)}</b>`;
    const bank = money(Math.round(w.hit.bank));
    const gain = w.cost ? `it pays ${money(w.cost)}, leaving ${bank}`
      : w.money ? `its bank ${money(Math.round(w.bank))} + ${Number(w.count).toFixed(2)} copies × ${money(w.money)} = ${bank}` : `its bank stays ${bank}`;
    rows.push(["Hit", line(gain) + held(w.hit, win, steal)]);
    rows.push(["Miss", w.miss_keeps ? line("it keeps the wheel") + held(w.miss, win, steal) : passes(w.miss, win)]);
  }
  if (odds) rows.push(["Odds", oddsHtml(letter, odds)]);
  return workBox(escapeHtml(title), eq, rows);
}

// A letter's odds: the share of its sampled answers with the letter in a hidden square
function oddsHtml(letter, o) {
  const rows = o.answers.map(([a, share, n]) => `<tr><td>${escapeHtml(a)}</td><td>${pct(share)}</td><td>${n ? `${n} ${letter}` : `no ${letter}`}</td></tr>`).join("");
  // the other answers' share as the rounded total less the rounded shares above it, so the line adds up as shown
  const shown = o.answers.filter(([, , n]) => n).map(([, share]) => Math.round(share * 100));
  const rest = Math.round(o.p * 100) - shown.reduce((a, b) => a + b, 0);
  const sum = [...shown.map((x) => `${x}%`), rest > 0 ? `${rest}% from other answers` : ""].filter(Boolean);
  return line(`hits ${pct(o.p)} of its sampled answers, with ${copies(o.count)} copies when it does`)
    + (rows ? `<table class="odds">${rows}</table>` : "")
    + (sum.length > 1 ? line(`${pct(o.p)} = ${sum.join(" + ")}`, "sub") : "");
}

function planWork(name, p, win) {
  const V = (v) => worth(v, win);
  const knows = ["Knows", `${escapeHtml(p.answer)}, ${pct(p.c)} sure`];
  if (name === "solve" || !p.spin) {
    return workBox("Solve", `= ${pct(p.solve.c)} right × ${V(p.solve.won)} + ${pct(1 - p.solve.c)} wrong × ${V(p.solve.wrong)} = <b>${V(p.solve.total)}</b>`, [
      knows, ["Right", banks(p.solve.banked, p.solve.banked, p.solve.won, win)],
      ["Wrong", `the wheel passes, and it knows nothing: ${V(p.solve.wrong)}`],
    ]);
  }
  const s = p.spin;
  return workBox("Spin again", `= the average over its 24 wedges = <b>${V(s.total)}</b>`, [
    knows,
    ["Calls", `${p.letters.map(([k, n]) => `${k} ×${n}`).join(", ")}, most copies first; after each, it solves or spins again, whichever is worth more`],
    ["Wedges", wedgeCells(s.wedges, win, (g) => (g.hit_chance == null ? "" : `hits ${pct(g.hit_chance)}`))],
    ["Busts", `Bankrupt or Lose a Turn on ${pct(s.busts)} of spins, and then ${pct(s.steal)} an opponent solves first`],
  ]);
}

// The steal odds: the next seat's chance, then the one after's if the next seat doesn't solve
function stealWork(w, hybrid) {
  const n = w.next, a = w.after;
  const seatOdds = (p, where) => {
    // its record scales the curve's odds: odds = q ÷ (1 − q)
    const scale = (p.solves + p.k) / (p.expected + p.k), odds = p.prior / (1 - p.prior);
    const lines = [line(`${pct(p.q)} = ${pct(p.prior)} scaled by its record, (${p.solves} solves + ${p.k}) ÷ (${Number(p.expected).toFixed(1)} expected + ${p.k}) = ${scale.toFixed(2)}`),
      line(`on the odds: ${pct(p.prior)} is ${odds.toFixed(2)} to 1; × ${scale.toFixed(2)} = ${(odds * scale).toFixed(2)} to 1, which is ${pct(p.q)}`, "sub")];
    if (p.llm_like != null) lines.push(line(`${pct(p.prior)} = ${pct(p.llm_like)} LLM-like × ${pct(p.as_model)} + ${pct(1 - p.llm_like)} bot-like × ${pct(p.as_bot)}`, "sub"));
    const curves = p.llm_like != null ? `${pct(p.as_model)} ${hybrid ? "its model's curve" : "an LLM's curve"}, ${pct(p.as_bot)} a bot's, ` : `${pct(p.prior)} the curve, `;
    lines.push(line(`${curves}at ${pct(p.share)} of the board showing and its own read ${pct(p.confidence)} sure${where}`, "sub"));
    return lines.join("");
  };
  return workBox("Opponent solves first", `= ${pct(n.q)} + ${pct(1 - n.q)} × ${pct(a.q)} = <b>${pct(w.total)}</b>`, [
    [`Seat ${n.seat + 1} next`, seatOdds(n, "")],
    [`Seat ${a.seat + 1} after`, seatOdds(a, a.letter ? `, after Seat ${n.seat + 1} calls ${a.letter}` : "")],
  ]);
}

// How LLM-like an opponent plays, from version 4: each time it could have solved (a spin, a vowel bought, a solve), how
// likely its choice is from an LLM and from a bot, on two curves of the chance to solve at that board, by the share
// showing and the bot's own read's confidence; the odds it plays like an LLM start even and multiply by that ratio
// (rstlne/players/bot/steal.py). They mix its steal odds' two per-turn curves.
const logisticOf = (w, share, c) => 1 / (1 + Math.exp(-(w[0] + w[1] * share + w[2] * c)));
const chance = (p) => (p < 0.001 ? "under 0.1%" : p > 0.999 ? "over 99.9%" : pct(p));
const times = (r) => (r >= 1000 ? Math.round(r).toLocaleString("en-US") : r >= 10 ? r.toFixed(0) : r.toFixed(2));
const oddsText = (p) => (p >= 0.5 ? `${times(p / (1 - p))} to 1` : `1 to ${times((1 - p) / p)}`);
const ACTED = { spin: "spun", buy_vowel: "bought a vowel", solve: "solved wrong" };
const trailOf = (observer, seat) => opponents.filter((e) => e.observer === observer && e.seat === seat);

function leans(e) {  // the choice's likelihood ratio, said the way it points
  const r = e.solved ? e.q_llm / e.q_bot : (1 - e.q_llm) / (1 - e.q_bot), did = e.solved ? "solving" : "passing it up";
  return r >= 1 ? `${did} is ${times(r)}× as likely from an LLM` : `${did} is ${times(1 / r)}× as likely from a bot`;
}

function choiceLines(e) {
  return [`${e.solved ? "solved it" : ACTED[e.action] || e.action} at ${pct(e.share)} of the board showing, its own read ${pct(e.confidence)} sure`,
          `an LLM solves there ${chance(e.q_llm)} of the time, a bot ${chance(e.q_bot)}: ${leans(e)}`,
          `LLM-like ${pct(e.before)} → ${pct(e.after)}`];
}

function opponentWork(observer, seat) {
  const trail = trailOf(observer, seat);
  if (!trail.length) return "";
  const key = `${observer}:${seat}`, sel = oppSel[key] != null && oppSel[key] < trail.length ? oppSel[key] : trail.length - 1;
  const last = trail[trail.length - 1], solves = trail.filter((e) => e.solved).length;
  const eq = `= <b>${pct(last.after)}</b>, odds ${oddsText(last.after)} from even, over ${trail.length} choice${trail.length === 1 ? "" : "s"} it could have solved on, ${solves} of them a solve`;
  const rows = [...trail].reverse().slice(0, 12).map((e) => {
    const [did, curves, moved] = choiceLines(e);
    return [`Move ${e.move}`, line(did) + line(curves, "sub") + line(moved, "sub")];
  });
  if (trail.length > 12) rows.push(["Before", `${trail.length - 12} earlier choice${trail.length > 13 ? "s" : ""}, from 50%`]);
  return workBox(`How LLM-like Seat ${seat + 1} plays`, eq, rows, oppCurves(trail, sel, key, seat) + oppTrail(trail, sel, key, seat));
}

// The two curves at the picked choice's board, against the bot's own read's confidence, with every choice the seat made:
// a solve on the top line, a pass on the bottom one
function oppCurves(trail, sel, key, seat) {
  const e = trail[sel];
  const W = 360, H = 150, L = 36, R = 12, T = 8, B = 22;
  const X = (c) => L + c * (W - L - R), Y = (p) => T + (1 - p) * (H - T - B);
  let svg = [0, 0.5, 1].map((g) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${Y(g)}" y2="${Y(g)}"/>
    <text class="axis" x="${L - 5}" y="${Y(g) + 3}" text-anchor="end">${pct(g)}</text>
    <text class="axis" x="${X(g)}" y="${H - 6}" text-anchor="middle">${pct(g)} sure</text>`).join("");
  const path = (w) => Array.from({ length: 61 }, (_, i) => `${X(i / 60).toFixed(1)},${Y(logisticOf(w, e.share, i / 60)).toFixed(1)}`).join(" ");
  svg += `<polyline class="curve llm" points="${path(e.llm_curve)}"/><polyline class="curve bot" points="${path(e.bot_curve)}"/>`;
  svg += `<line class="guide" x1="${X(e.confidence)}" x2="${X(e.confidence)}" y1="${Y(0)}" y2="${Y(1)}"/>
    <circle class="on-curve llm" cx="${X(e.confidence)}" cy="${Y(e.q_llm)}" r="3.5"/><circle class="on-curve bot" cx="${X(e.confidence)}" cy="${Y(e.q_bot)}" r="3.5"/>`;
  const at = (t) => [X(t.confidence), Y(t.solved ? 1 : 0)];
  svg += trail.map((t, i) => `<circle class="pt s${seat}${t.solved ? "" : " pass"}${i === sel ? " now" : ""}" cx="${at(t)[0]}" cy="${at(t)[1]}" r="${i === sel ? 5.5 : 4}"/>`).join("");
  svg += trail.map((t, i) => `<circle class="hit" data-i="${i}" cx="${at(t)[0]}" cy="${at(t)[1]}" r="9"/>`).join("");
  return `<figure class="mind-chart work-chart" data-opp="${key}"><h3>Chance to solve <span>at ${pct(e.share)} showing, as at move ${e.move}</span></h3>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="An LLM's and a bot's chance to solve against the bot's own confidence, with Seat ${seat + 1}'s choices">${svg}</svg>
    <p class="legend"><span class="lg llm">an LLM</span><span class="lg bot">a bot</span><span class="lg mk s${seat}">solved</span><span class="lg mk pass s${seat}">passed it up</span></p>
    <div class="mind-tip" hidden></div></figure>`;
}

// How LLM-like it read the seat after each choice, from 50% before the first
function oppTrail(trail, sel, key, seat) {
  const W = 360, H = 104, L = 36, R = 12, T = 8, B = 16;
  const n = Math.max(trail.length, 5);
  const X = (i) => L + (i / n) * (W - L - R), Y = (p) => T + (1 - p) * (H - T - B);
  let svg = [0, 0.5, 1].map((g) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${Y(g)}" y2="${Y(g)}"/>
    <text class="axis" x="${L - 5}" y="${Y(g) + 3}" text-anchor="end">${pct(g)}</text>`).join("");
  trail.forEach((e, i) => {  // where each round's choices begin
    if (i === 0 || e.round !== trail[i - 1].round) svg += `<text class="axis" x="${X(i + 1)}" y="${H - 3}" text-anchor="middle">R${e.round}</text>`;
  });
  svg += `<polyline class="line s${seat}" points="${[[0, 0.5], ...trail.map((e, i) => [i + 1, e.after])].map(([i, p]) => `${X(i)},${Y(p)}`).join(" ")}"/>`;
  svg += `<circle class="start" cx="${X(0)}" cy="${Y(0.5)}" r="3"/>`;
  svg += trail.map((e, i) => `<circle class="pt s${seat}${e.solved ? "" : " pass"}${i === sel ? " now" : ""}" cx="${X(i + 1)}" cy="${Y(e.after)}" r="${i === sel ? 5.5 : 4}"/>`).join("");
  svg += trail.map((e, i) => `<circle class="hit" data-i="${i}" cx="${X(i + 1)}" cy="${Y(e.after)}" r="9"/>`).join("");
  return `<figure class="mind-chart work-chart" data-opp="${key}"><h3>LLM-like <span>after each choice; pick one to see its curves</span></h3>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="How LLM-like it read Seat ${seat + 1} after each choice">${svg}</svg>
    <div class="mind-tip" hidden></div></figure>`;
}

function wireOpponent(fig) {
  const key = fig.dataset.opp, [observer, seat] = key.split(":").map(Number), trail = trailOf(observer, seat);
  const tip = fig.querySelector(".mind-tip");
  fig.querySelectorAll(".hit").forEach((c) => {
    const i = Number(c.dataset.i), e = trail[i];
    c.onmouseenter = () => placeTip(fig, tip, c, `<b>Move ${e.move} · Seat ${e.seat + 1}</b><br>${choiceLines(e).join("<br>")}`);
    c.onmouseleave = () => { tip.hidden = true; };
    c.style.cursor = "pointer";
    c.onclick = () => {  // picking the picked one goes back to following the latest
      if (oppSel[key] === i) delete oppSel[key]; else oppSel[key] = i;
      renderMind();
    };
  });
}

// A hybrid's model: what it said at its latest ask this round, and how far the bot trusted a fitting answer, on the
// model's trust curve (rstlne/players/hybrid.py): t = logistic(a + b × shown + c × agrees + d × p + g × sure)
const ASKED = { used: (a) => `trusted ${pct(a.trust)}`, "not solvable": () => "not solvable", "doesn't fit": () => "doesn't fit",
                refuted: () => "ruled out", failed: () => "no answer", trusted: () => "taken as the answer" };
const latestAsk = (seat, round) => [...minds].reverse().find((p) => p.seat === seat && p.round === round && p.asked);
const modelOf = (seat) => short(String(seats[seat] ? seats[seat].label : "").split(" + ").pop().replace(" (full trust)", ""));

function askWork(p, seat) {
  const a = p.asked, name = escapeHtml(modelOf(seat)), answer = escapeHtml(a.answer || "");
  const when = `at move ${p.move}${a.reused ? ", asked about this board already" : ""}`;
  if (a.status === "trusted") return workBox(`${name}'s answer`, `${answer}, <b>taken as the answer</b>: it gave it earlier this round and the board still allows it`, []);
  if (a.status !== "used") {
    const said = { "not solvable": "said the board isn't solvable yet, so the bot reads alone", "doesn't fit": `answered ${answer}, which doesn't fit the board: ignored`,
                   refuted: `answered ${answer}, which a wrong solve ruled out: ignored`, failed: "gave no answer: the call failed" }[a.status] || escapeHtml(a.status);
    return workBox(name, `${said} (${when})`, []);
  }
  const mixed = a.terms ? a.trust + (1 - a.trust) * a.terms.p_reader : null;
  const eq = `${answer}, trusted <b>${pct(a.trust)}</b>; the bot's read went from ${pct(a.from)} to ${pct(a.to)} sure (${when})`;
  if (!a.terms) return workBox(`Trust in ${name}`, eq, [["Terms", "This log doesn't keep what the trust read: hybrid asks record it from 10 December 2026."]]);
  const t = a.terms, [A, B, C, D, G] = t.curve, n = (v) => (v < 0 ? "− " : "+ ") + Math.abs(v).toFixed(2);
  const x = A + B * t.shown + C * t.agree + D * t.p_reader + G * t.confidence;
  return workBox(`Trust in ${name}`, eq, [
    ["Curve", line(`logistic(${A.toFixed(2)} ${n(B)} × ${pct(t.shown)} shown ${n(C)} × ${t.agree} ${n(D)} × ${pct(t.p_reader)} ${n(G)} × ${pct(t.confidence)}) = logistic(${x.toFixed(2)}) = ${pct(a.trust)}`)
      + line(`${t.agree ? "the reader's best answer is the same, so agrees is 1" : "the reader's best answer is another, so agrees is 0"}; ${pct(t.p_reader)} is the reader's chance for ${answer}, ${pct(t.confidence)} its confidence in its own best`, "sub")
      + line(`fit for ${name} on real game boards: how often a fitting answer it gave was right`, "sub")],
    ["Mixed in", line(`${answer} carries ${pct(a.trust)} of the weight and the reader's answers the rest: ${pct(a.trust)} + ${pct(1 - a.trust)} × ${pct(t.p_reader)} = ${pct(mixed)}`)
      + line(`the bot's read: ${pct(a.from)} → ${pct(a.to)} sure in its best answer`, "sub")],
  ], trustCurve(a, name));
}

// Trust against the share showing, with and without the reader agreeing, at this ask's other terms; the ask on its curve
function trustCurve(a, name) {
  const t = a.terms, [A, B, C, D, G] = t.curve;
  const f = (shown, agree) => 1 / (1 + Math.exp(-(A + B * shown + C * agree + D * t.p_reader + G * t.confidence)));
  const W = 360, H = 140, L = 36, R = 12, T = 8, B2 = 22;
  const X = (v) => L + v * (W - L - R), Y = (p) => T + (1 - p) * (H - T - B2);
  let svg = [0, 0.5, 1].map((g) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${Y(g)}" y2="${Y(g)}"/>
    <text class="axis" x="${L - 5}" y="${Y(g) + 3}" text-anchor="end">${pct(g)}</text>
    <text class="axis" x="${X(g)}" y="${H - 6}" text-anchor="middle">${pct(g)} shown</text>`).join("");
  const path = (agree) => Array.from({ length: 61 }, (_, i) => `${X(i / 60).toFixed(1)},${Y(f(i / 60, agree)).toFixed(1)}`).join(" ");
  svg += `<polyline class="curve llm" points="${path(1)}"/><polyline class="curve bot" points="${path(0)}"/>`;
  svg += `<circle class="pt ask now" cx="${X(t.shown)}" cy="${Y(a.trust)}" r="5.5"/><circle class="hit" cx="${X(t.shown)}" cy="${Y(a.trust)}" r="9"/>`;
  return `<figure class="mind-chart work-chart" data-trust="${escapeHtml(a.answer || "")}"><h3>Trust in ${name} <span>at the reader's ${pct(t.p_reader)} for it, ${pct(t.confidence)} sure</span></h3>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Trust in ${name}'s answer against the share of the board showing">${svg}</svg>
    <p class="legend"><span class="lg llm">the reader agrees</span><span class="lg bot">it doesn't</span><span class="lg mk ask">this ask</span></p>
    <div class="mind-tip" hidden></div></figure>`;
}

function wireTrust(fig) {
  const tip = fig.querySelector(".mind-tip"), c = fig.querySelector(".hit");
  if (!c) return;
  c.onmouseenter = () => placeTip(fig, tip, c, `<b>${escapeHtml(fig.dataset.trust)}</b><br>${fig.querySelector("h3 span").textContent}`);
  c.onmouseleave = () => { tip.hidden = true; };
}

function goalWork(g, seat) {
  const totals = (list) => list.map((t, i) => (i === seat ? `<b>Seat ${i + 1} ${money(Math.round(t))}</b>` : `Seat ${i + 1} ${money(Math.round(t))}`)).join(" · ");
  const lead = (g.lead < 0 ? "−" : "") + money(Math.round(Math.abs(g.lead)));
  const from = g.source === "table" ? "from bot self-play games with that lead" : "from its formula for a lead and the rounds left";
  return workBox("Taking the round", `= <b>${worth(g.chance, true)}</b> to win`, [
    ["Now", totals(g.totals)],
    ["Solving", `banks ${money(Math.round(g.banked))}: ${totals(g.after)}`],
    ["Lead", g.rounds_left ? `${lead} with ${g.rounds_left} round${g.rounds_left > 1 ? "s" : ""} left: ${worth(g.chance, true)}, ${from}`
      : `${lead} with no rounds left: the lead decides`],
  ]);
}

// The Moves panel: a section per round, newest first, each move marked by its seat and what it did.

function startRound(title, category) {
  const sec = document.createElement("section");
  sec.className = "mround";
  sec.innerHTML = `<h3>${escapeHtml(title)}<span>${escapeHtml(category || "")}</span></h3><ol></ol>`;
  $("#moves").prepend(sec);
  roundList = sec.querySelector("ol");
}

function moveClass(ev) {
  const o = ev.outcome, k = ev.kind, events = ev.events || [];
  if (o === "solved" || o === "bonus_solved") return "solve";
  if (o === "bankrupt" || o === "flipped_bankrupt" || o === "lose_a_turn" || events.includes("bankrupt")) return "bust";
  if (o === "wrong_solve" || o === "bonus_missed" || o === "forfeit") return "wrong";
  if (["keep", "flip", "pass", "play", "use_wild"].includes(k) || o === "flipped_prize" || o === "rode_express") return "special";
  return "";
}

function addMove(ev) {
  if (!roundList) startRound("Start", "");
  const li = document.createElement("li");
  li.className = `mv s${ev.seat} ${moveClass(ev)}`;
  li.innerHTML = `<span class="dot"></span><span>${escapeHtml(ev.text)}${ev.note ? `<span class="note">${escapeHtml(ev.note)}</span>` : ""}</span>`;
  if (mode === "replay") { li.dataset.index = ev.index; li.onclick = () => seek(ev.index); }
  roundList.prepend(li);
  lastMoveAt = performance.now();
}

function addInfo(text) {
  if (!roundList) startRound("Start", "");
  const li = document.createElement("li");
  li.className = "mv info";
  li.innerHTML = `<span></span><span>${escapeHtml(text)}</span>`;
  roundList.prepend(li);
}

function lastMoveText() {
  const first = $("#moves .mv:not(.info)");
  return first ? first.querySelector("span:last-child").firstChild.textContent : "";
}

// The overlay over the board: who is doing what, a big letter or a line of text, and a tone (a miss, a good
// result, or a round's card).
function overlay({ who = "", big = null, text = null, tone = "" }) {
  const box = $("#call"), letter = $("#call-letter"), answer = $("#call-answer");
  $("#call-who").textContent = who;
  letter.hidden = big === null;
  if (big !== null) { letter.textContent = big; letter.classList.toggle("vowel", VOWELS.has(big)); }
  answer.hidden = text === null;
  if (text !== null) answer.textContent = text;
  answer.style.background = answer.style.color = "";  // a wedge's colours belong to its own overlay only
  box.className = `call ${tone}`.trim();
  box.hidden = false;
  $("#banner").hidden = true;  // the banner sits on the board's edge, under the overlay's reach
  void box.offsetWidth;
  box.classList.add("pop");  // restart the pop each time
}

// Where a spin landed, big over the board in the wedge's own colours: its value, or Bankrupt, Lose a Turn, Free Play.
function landedOverlay(ev) {
  const w = ev.wedge, [bg, fg] = wedgeStyle(w);
  const name = { million: "the Million wedge", mystery: "a Mystery wedge", express: "the Express" }[w.kind] || (w.wild ? "the Wild Card" : "");
  const big = { bankrupt: "BANKRUPT", lose_a_turn: "LOSE A TURN", free_play: "FREE PLAY" }[w.kind] || money(w.value);
  const bust = w.kind === "bankrupt" || w.kind === "lose_a_turn";
  overlay({ who: `${seatName(ev.seat)} spun${name ? ` · ${name}` : ""}`, text: big, tone: `wedge${bust ? " bust" : ""}` });
  const pill = $("#call-answer");
  pill.style.background = bg;
  pill.style.color = fg;
}

function hideOverlay() {
  $("#call").hidden = true;
}

const doing = (seat, verb) => `${seatName(seat)} ${isYou(seat) ? verb.replace(/s$/, "") : verb}`;

function showCall(ev) {
  const letter = (ev.text.match(/(?:called|bought) ([A-Z])/) || [])[1];
  if (!letter) return false;
  overlay({ who: doing(ev.seat, ev.kind === "buy_vowel" ? "buys" : "calls"), big: letter });
  return true;
}

function showMiss(ev) {
  const letter = (ev.text.match(/(?:called|bought) ([A-Z])/) || [])[1] || "";
  overlay({ who: ev.outcome === "repeated" ? `${letter} was already called` : `No ${letter}`, big: letter, tone: "miss" });
}

function showSolve(ev) {
  const m = ev.text.match(/solved it: (.+?)! Banked|tried "(.+?)"\.|solved the bonus puzzle: (.+?)! The envelope|guessed "(.+?)"\./);
  const answer = m && (m[1] || m[2] || m[3] || m[4]);
  if (!answer) return false;
  overlay({ who: doing(ev.seat, "solves"), text: answer });
  return true;
}

function choiceOverlay(ev) {
  const on = (wedge) => `${seatName(ev.seat)} · ${wedge}`;  // the caption: who, and which wedge; the big text: what they did
  switch (ev.kind) {
    case "keep": {
      const amount = (ev.text.match(/kept the (\$[\d,]+)/) || [])[1];
      return { who: on("Mystery wedge"), text: amount ? `Kept ${amount}` : "Kept" };
    }
    case "flip": return { who: on("Mystery wedge"), text: "Flips!" };
    case "play": return { who: on("Express"), text: "Rides!" };
    case "pass": return { who: on("Express"), text: "Passes" };
    case "use_wild": return { who: on("Wild Card"), text: ev.outcome === "used_wild" ? "Spent!" : "Kept" };
    case "bonus_picks": {
      const m = ev.text.match(/picked (.+?) and ([A-Z])\./);
      return m ? { who: doing(ev.seat, "picks"), text: `${m[1]}  ${m[2]}` } : null;
    }
  }
  return null;
}

function choiceResult(ev) {
  if (ev.outcome === "flipped_prize") return { who: "Behind the wedge", text: "$10,000!", tone: "good" };
  if (ev.outcome === "flipped_bankrupt") return { who: "Behind the wedge", text: "BANKRUPT", tone: "miss" };
  return null;
}

// Where the puzzle came from, once its round is over: an aired puzzle's season, episode, air date and round;
// a generated one's deck.
function showSource(source) {
  const box = $("#source");
  box.hidden = !source;
  if (!source) return;
  if (source.kind === "generated") {
    box.textContent = `Written for rstlne · ${(source.decks || []).join(", ")}`;
    return;
  }
  const first = (source.airings || [])[0] || {};
  const when = first.date ? new Date(`${first.date}T12:00:00`).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" }) : "";
  const round = first.round === "BR" ? "bonus round" : first.round ? `round ${String(first.round).replace(/[^0-9]/g, "")}` : "";
  const episode = first.season_episode ? `episode ${first.season_episode} (#${first.episode} overall)` : first.episode ? `episode #${first.episode}` : "";
  const parts = [first.season ? `Aired in season ${first.season}` : "Aired", episode, when, round].filter(Boolean);
  const more = (source.airings || []).length > 1 ? ` · aired ${source.airings.length} times` : "";
  box.textContent = parts.join(" · ").replace(" · episode", ", episode") + more;
}

function showBanner(text) {
  const b = $("#banner");
  b.textContent = text;
  b.hidden = !text;
}

// ---------- The wheel ----------

const CASH = ["--w1", "--w2", "--w3", "--w4", "--w5", "--w6", "--w7", "--w8"];
const LIGHT = new Set(["--w2", "--w8"]);

function wedgeStyle(w) {
  switch (w.kind) {
    case "bankrupt": return ["var(--w-bankrupt)", "#fff"];
    case "lose_a_turn": return ["var(--w-lose)", "#1b1030"];
    case "free_play": return ["var(--w-free)", "#1b1030"];
    case "mystery": return ["var(--w-mystery)", "#fff"];
    case "express": return ["var(--w-express)", "#fff"];
    case "million": return ["var(--w-million)", "#1b1030"];
  }
  const tone = CASH[(w.number - 1) % CASH.length];
  return [`var(${tone})`, LIGHT.has(tone) ? "#1b1030" : "#fff"];
}

function wedgeLabel(w) {
  return { bankrupt: "BANKRUPT", lose_a_turn: "LOSE A TURN", free_play: "FREE PLAY", mystery: "MYSTERY", express: "EXPRESS", million: "MILLION" }[w.kind] || `${w.value}`;
}

const point = (r, deg) => [r * Math.sin(deg * Math.PI / 180), -r * Math.cos(deg * Math.PI / 180)];

function drawWheel(thirds) {
  if (!thirds.length) return;
  const signature = JSON.stringify(thirds.map((w) => [w.kind, w.value, w.wild]));
  if (signature === wheelSignature) return;
  wheelSignature = signature;
  let svg = "";
  thirds.forEach((w, i) => {
    const a1 = i * 5, a2 = a1 + 5;
    const [x1, y1] = point(103, a1), [x2, y2] = point(103, a2);
    svg += `<path d="M0 0 L${x1.toFixed(2)} ${y1.toFixed(2)} A103 103 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z" fill="${wedgeStyle(w)[0]}"/>`;
  });
  for (let k = 0; k < thirds.length / 3; k++) {
    const [x, y] = point(103, k * 15);
    svg += `<line x1="0" y1="0" x2="${x.toFixed(2)}" y2="${y.toFixed(2)}" stroke="rgba(0,0,0,.35)" stroke-width=".7"/>`;
    const [px, py] = point(106.5, k * 15);
    svg += `<circle cx="${px.toFixed(2)}" cy="${py.toFixed(2)}" r="2.1" fill="#fff3c4" stroke="#8a5a00" stroke-width=".6"/>`;
    const mid = thirds[k * 3 + 1];
    const text = wedgeLabel(mid);
    const size = text.length > 6 ? 5.6 : 8.4;
    svg += `<text transform="rotate(${k * 15 + 7.5}) translate(0 -96) rotate(90)" font-size="${size}" text-anchor="start" dominant-baseline="middle" fill="${wedgeStyle(mid)[1]}">${text}${mid.wild ? " ★" : ""}</text>`;
  }
  const g = $("#wheel-rot");
  g.innerHTML = svg;
  g.style.transform = `rotate(${wheelAngle}deg)`;
}

// The bonus wheel: 24 sealed envelopes. The engine picks the envelope from the seed and keeps it hidden, so the
// drawing lands on one of 24 identical envelopes for show; where it lands says nothing about what's inside.
function drawBonusWheel() {
  if (wheelSignature === "bonus") return;
  wheelSignature = "bonus";
  let svg = "";
  for (let k = 0; k < 24; k++) {
    const a1 = k * 15, a2 = a1 + 15;
    const [x1, y1] = point(103, a1), [x2, y2] = point(103, a2);
    svg += `<path d="M0 0 L${x1.toFixed(2)} ${y1.toFixed(2)} A103 103 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z" fill="${k % 2 ? "#2a1a5c" : "#3a2478"}" stroke="rgba(255,201,74,.35)" stroke-width=".6"/>`;
    const [px, py] = point(106.5, a1);
    svg += `<circle cx="${px.toFixed(2)}" cy="${py.toFixed(2)}" r="2.1" fill="#fff3c4" stroke="#8a5a00" stroke-width=".6"/>`;
    svg += `<g transform="rotate(${a1 + 7.5}) translate(0 -80)"><rect x="-7" y="-5" width="14" height="10" rx="1.2" fill="#fff3d6" stroke="#b77a12" stroke-width=".6"/>`
      + `<path d="M-7 -5 L0 1 L7 -5" fill="none" stroke="#b77a12" stroke-width=".6"/></g>`;
  }
  const g = $("#wheel-rot");
  g.innerHTML = svg;
  g.style.transform = `rotate(${wheelAngle}deg)`;
}

// The board with every letter hidden: the bonus puzzle before R S T L N E go up. Punctuation shows, as on the board.
function blankRows(rows) {
  return rows.map((row) => row.map((ch) => (ch === " " || !/[A-Z]/.test(ch) ? ch : "_")));
}

function spinBonus() {
  const k = Math.floor(Math.random() * 24);
  const target = ((-(k * 15 + 7.5) - wheelAngle) % 360 + 360) % 360;
  wheelAngle += (replaying ? 0 : 1080) + target;
  const g = $("#wheel-rot");
  g.classList.toggle("spinning", !replaying);
  g.style.transform = `rotate(${wheelAngle}deg)`;
  return replaying ? 0 : SPIN_MS;
}

function spinTo(wedge) {
  if (!table || !table.wheel.length) return;
  const thirds = table.wheel;
  const base = (wedge.number - 1) * 3;
  const options = [0, 1, 2].filter((k) => thirds[base + k] && thirds[base + k].kind === wedge.kind);
  const k = options.includes(1) ? 1 : options.length ? options[Math.floor(Math.random() * options.length)] : 1;
  const center = (base + k) * 5 + 2.5;
  const target = ((-center - wheelAngle) % 360 + 360) % 360;
  wheelAngle += (replaying ? 0 : 720) + target;
  const g = $("#wheel-rot");
  g.classList.toggle("spinning", !replaying);
  g.style.transform = `rotate(${wheelAngle}deg)`;
  $("#wedge-line").innerHTML = replaying ? `Wedge: <b>${escapeHtml(wedge.text)}</b>` : "Spinning…";
}

// ---------- The human's controls ----------

// A live game's speed (every hold but the wheel's spin, saved in the browser) and, with no human seated, Pause:
// the page stops between moves while the server plays on, and Resume goes on from there.
function renderPace() {
  const box = $("#pace");
  if (mode !== "play" || over || !seats.length) { box.hidden = true; return; }
  box.hidden = false;
  const waiting = pending.filter((e) => e.type === "move").length;
  box.innerHTML = `<label class="toggle">Speed <select data-t="speed" aria-label="Speed">${[0.5, 0.75, 1, 2].map((v) =>
      `<option value="${v}"${v === speed ? " selected" : ""}>${v}×</option>`).join("")}</select></label>`
    + (humans.length ? "" : `<button class="chip" data-t="pause">${paused ? "Resume" : "Pause"}</button>${readButton()}`)
    + (paused ? `<span class="waiting-count">Paused${waiting ? ` · ${waiting} move${waiting > 1 ? "s" : ""} waiting` : ""}</span>` : "");
  box.querySelector('[data-t="speed"]').onchange = (e) => { speed = Number(e.target.value); store.set("rstlne.speed", speed); e.target.blur(); };
  const rb = box.querySelector('[data-t="read"]');
  if (rb) rb.onclick = () => toggleRead();
  const b = box.querySelector('[data-t="pause"]');
  if (b) b.onclick = () => {
    paused = !paused;
    if (!paused && resume) { const go = resume; resume = null; go(); }
    renderPace();
  };
}

function renderControls() {
  renderPace();
  const box = $("#controls");
  clearInterval(clockTimer);
  if (mode !== "play") return;
  if (over) { box.innerHTML = ""; return; }
  if (!prompt || !humans.includes(prompt.seat)) {
    const turn = table ? table.turn : null;
    const who = turn === null ? "" : `<b>${escapeHtml(seatName(turn))}</b> (${escapeHtml(short(table.seats[turn]))})`;
    box.innerHTML = turn === null ? "" : `<div class="waiting">${isYou(turn) ? "Your move…"
      : humans.includes(turn) ? `<b>${escapeHtml(seatName(turn))}</b> is up.`
      : thinkingSeat === turn ? `${who} is thinking<span class="dots"></span>` : `${who} is on the wheel.`}</div>`;
    return;
  }
  const p = prompt;
  const used = new Set(table ? table.used : []);
  const legal = new Set(p.legal);
  let html = humans.length > 1 || nameOf(p.seat) ? `<div class="whose seat-c${p.seat}"><b>${escapeHtml(seatName(p.seat))}</b>, you're up.</div>` : "";
  if (p.error) html += `<div class="error">${escapeHtml(p.error)}</div>`;
  const keys = (letters, cmd) => `<div class="keys">${[...letters].map((c) =>
    `<button class="key${VOWELS.has(c) ? " vowel" : ""}" data-cmd="${cmd(c)}" ${used.has(c) ? "disabled" : ""} aria-label="${c}">${c}</button>`).join("")}</div>`;

  switch (p.phase) {
    case "turn":
    case "express":
      html += `<div class="actions">
        ${legal.has("spin") ? `<button class="spin-btn" data-cmd="s">Spin</button>` : ""}
        ${p.phase === "express" ? `<span class="label">Riding the Express: call a consonant, buy a vowel, or solve.</span>` : `<span class="label">Spin, buy a vowel, or solve. Press S to spin, or type a vowel to buy it.</span>`}
      </div>`;
      if (p.phase === "express" && legal.has("call_consonant")) html += keys(CONSONANTS, (c) => c);
      if (legal.has("buy_vowel")) html += `<div class="actions"><span class="label">Buy a vowel ($250):</span>${keys("AEIOU", (c) => `v ${c}`)}</div>`;
      if (legal.has("solve")) html += solveBox("Solve", (text) => `solve ${text}`);
      break;
    case "call_consonant":
    case "wild_consonant":
      html += `<div class="label">${p.phase === "wild_consonant" ? "Call your extra consonant." : "Call a consonant, or type it."}</div>` + keys(CONSONANTS, (c) => c);
      break;
    case "free_play":
      html += `<div class="label">Free Play: call any letter. A vowel is free, and a miss keeps your turn.</div>` + keys(ALPHABET, (c) => c);
      break;
    case "mystery_choice":
      html += `<div class="actions"><span class="label">Keep the money, or flip the wedge: $10,000 or Bankrupt.</span>
        <button data-cmd="keep">Keep</button><button class="go" data-cmd="flip">Flip it</button></div>`;
      break;
    case "express_choice":
      html += `<div class="actions"><span class="label">Ride the Express? Any miss or wrong solve is Bankrupt.</span>
        <button data-cmd="pass">Pass</button><button class="go" data-cmd="play">Ride</button></div>`;
      break;
    case "wild_choice":
      html += `<div class="actions"><span class="label">Spend the Wild Card on one more consonant at this value?</span>
        <button data-cmd="no">Keep the card</button><button class="go" data-cmd="wild">Spend it</button></div>`;
      break;
    case "bonus_picks":
      html += picksBox(p.bonus_consonants || 3, used);
      break;
    case "bonus_solve":
      html += `<div class="clock"><div id="clock-bar"></div></div>` + solveBox("Answer", (text) => text, true);
      break;
  }
  box.innerHTML = html;
  box.querySelectorAll("[data-cmd]").forEach((b) => { b.onclick = () => send(b.dataset.cmd); });
  wireSolve(box);
  wirePicks(box, p.bonus_consonants || 3);
  if (p.phase === "bonus_solve") startClock(p.seconds);
}

function solveBox(label, toCommand, focus = false) {
  solveBox.toCommand = toCommand;
  return `<form class="solve" data-solve>
    <input name="answer" placeholder="Type the whole answer" autocomplete="off" aria-label="Your answer" ${focus ? "autofocus" : ""}>
    <button class="go" type="submit">${label}</button></form>`;
}

function wireSolve(box) {
  const form = box.querySelector("[data-solve]");
  if (!form) return;
  form.onsubmit = (e) => {
    e.preventDefault();
    const text = form.answer.value.trim();
    if (text || prompt?.phase === "bonus_solve") send(solveBox.toCommand(text || " "));
  };
  if (prompt?.phase === "bonus_solve") form.answer.focus();
}

function picksBox(n, used) {
  const letters = [...ALPHABET].filter((c) => !used.has(c));
  return `<div class="label">Pick ${n} consonants and 1 vowel. R S T L N E are already up.</div>
    <div class="keys" data-picks>${letters.map((c) => `<button class="key${VOWELS.has(c) ? " vowel" : ""}" data-pick="${c}">${c}</button>`).join("")}</div>
    <div class="actions"><button class="spin-btn" data-picks-go disabled>Reveal</button><span class="label" data-picks-left></span></div>`;
}

function wirePicks(box, n) {
  const keysBox = box.querySelector("[data-picks]");
  if (!keysBox) return;
  const chosen = new Set();
  const go = box.querySelector("[data-picks-go]"), left = box.querySelector("[data-picks-left]");
  const update = () => {
    const c = [...chosen].filter((x) => !VOWELS.has(x)).length, v = [...chosen].filter((x) => VOWELS.has(x)).length;
    go.disabled = !(c === n && v === 1);
    left.textContent = `${c} of ${n} consonants, ${v} of 1 vowel`;
  };
  keysBox.querySelectorAll("[data-pick]").forEach((b) => {
    b.onclick = () => {
      const c = b.dataset.pick, vowel = VOWELS.has(c);
      if (chosen.has(c)) chosen.delete(c);
      else {
        const same = [...chosen].filter((x) => VOWELS.has(x) === vowel);
        if (same.length >= (vowel ? 1 : n)) chosen.delete(same[0]);
        chosen.add(c);
      }
      keysBox.querySelectorAll("[data-pick]").forEach((k) => k.classList.toggle("on", chosen.has(k.dataset.pick)));
      update();
    };
  });
  go.onclick = () => send([...chosen].join(" "));
  update();
}

function startClock(seconds) {
  const bar = $("#clock-bar");
  if (!bar || !seconds) return;
  const end = performance.now() + seconds * 1000;
  clockTimer = setInterval(() => {
    const left = Math.max(0, end - performance.now());
    bar.style.width = `${(left / (seconds * 1000)) * 100}%`;
    if (!left) clearInterval(clockTimer);
  }, 50);
}

// ---------- Replays ----------

const STOPS = [
  ["solve", "Solves"], ["wrong", "Wrong solves"], ["bust", "Bankrupt & Lose a Turn"], ["round", "New rounds"],
  ["special", "Mystery, Express, Wild"], ["bonus", "Bonus round"], ["s0", "Seat 1"], ["s1", "Seat 2"], ["s2", "Seat 3"],
];

async function showReplays() {
  leave();
  mode = "replay";
  show("replays");
  $("#status").textContent = "";
  const list = $("#replay-list");
  list.innerHTML = `<div class="empty">Reading the log folder…</div>`;
  const r = await fetch("/api/logs");
  if (!r.ok) { list.innerHTML = `<div class="empty">Replays are off on this server.</div>`; return; }
  const data = await r.json();
  if (!data.logs.length) { list.innerHTML = `<div class="empty">No games in ${escapeHtml(data.folder)} yet.</div>`; return; }
  list.innerHTML = data.logs.map((l) => {
    const when = l.started ? new Date(l.started).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : l.name;
    const best = l.totals ? Math.max(...l.totals) : null;
    const res = l.finished ? l.totals.map((t, i) => (t === best ? `<b>${money(t)}</b>` : money(t))).join(" · ") : "unfinished";
    return `<button class="replay-row" data-name="${escapeHtml(l.name)}">
      <span class="when">${escapeHtml(when)}</span>
      <span class="who">${l.seats.map((s, i) => `<span class="pill s${i}" title="${escapeHtml(s)}">${escapeHtml(short(s))}</span>`).join("")}</span>
      <span class="seedcol">seed ${l.seed}</span>
      <span class="res">${res}</span>
      <span class="file">${escapeHtml(l.name.replace(/\.jsonl$/, ""))}</span></button>`;
  }).join("");
  list.querySelectorAll("[data-name]").forEach((b) => { b.onclick = () => { setHash("r=" + encodeURIComponent(b.dataset.name)); openReplay(b.dataset.name); }; });
}

async function openReplay(name) {
  leave();
  mode = "replay";
  mindOn = null; mindTab = null; mindPick = {}; mindTall = {}; readsFetch = null; oppSel = {};
  const r = await fetch(`/api/logs/${encodeURIComponent(name)}`);
  const data = await r.json();
  if (!r.ok) { await showReplays(); $("#replay-list").insertAdjacentHTML("afterbegin", `<div class="setup-error">${escapeHtml(data.detail || "That log couldn't be replayed.")}</div>`); return; }
  const groups = [[]];
  for (const ev of data.events) {
    if (ev.type === "move") groups.push([ev]);
    else groups[groups.length - 1].push(ev);
  }
  rp = { meta: data.meta, groups, pos: 0, held: [], playing: false, run: 0, speed: 1, reveal: false,
         animate: store.get(ANIMATE_SAVED, true), stops: new Set(store.get(STOPS_SAVED, ["solve", "bust", "round"])) };
  $("#controls").hidden = true; $("#transport").hidden = false;
  seek(0);
  const bots = (data.meta.kinds || []).some((k) => k === "bot" || k === "hybrid");
  if (data.meta.letter_calls > data.meta.reads || (bots && !data.meta.opponents_logged)) fetchReads(name);
}

// A solve's step ends on the solved board. What follows it in the log (the next round's card, the new scores,
// the final scores) waits for the next step, so a replay stopped or paused on a solve stays on the answer.
function solvedSplit(group) {
  const i = group.findIndex((ev) => ev.type === "solved");
  return i >= 0 && i < group.length - 1 ? [group.slice(0, i + 1), group.slice(i + 1)] : [group, []];
}

// To move k at once, with no animation. `whole` goes past a solved board to what follows it.
function seek(k, whole = false) {
  if (!rp) return;
  rp.playing = false;
  k = Math.max(0, Math.min(k, rp.groups.length - 1));
  resetBoard();
  $("#controls").hidden = true; $("#transport").hidden = false;
  const [now, rest] = whole ? [rp.groups[k], []] : solvedSplit(rp.groups[k]);
  replaying = true;
  for (let i = 0; i < k; i++) for (const ev of rp.groups[i]) handle(ev);
  for (const ev of now) handle(ev);
  replaying = false;
  rp.pos = k;
  rp.held = rest;
  renderTransport();
}

// A step back: from what follows a solve to the solved board, otherwise to the move before.
function stepBack() {
  if (!rp) return;
  if (!rp.held.length && solvedSplit(rp.groups[rp.pos])[1].length) seek(rp.pos);
  else seek(rp.pos - 1);
}

// The next move, or what a solve held back. Returns "move", "after" (the held part), or null at the end.
async function stepForward() {
  if (!rp) return null;
  let events, step;
  if (rp.held.length) {
    [events, rp.held, step] = [rp.held, [], "after"];
  } else if (rp.pos < rp.groups.length - 1) {
    rp.pos += 1;
    [events, rp.held] = solvedSplit(rp.groups[rp.pos]);
    step = "move";
  } else return null;
  updatePosition();
  if ($("#over").hidden === false) show("game");
  if (rp.animate) {
    if (draining) rush = true;
    for (const ev of events) enqueue(ev);
  } else {
    if (draining) { rush = true; await settled(); }
    replaying = true;
    for (const ev of events) handle(ev);
    replaying = false;
  }
  await settled();
  renderTransport();
  return step;
}

// Whether move k is one the stops catch: by its kind, its seat, or the new round after it.
function caught(k, round = true) {
  const group = rp.groups[k], move = group[0];
  if (!move || move.type !== "move") return false;
  const cls = moveClass(move);
  if (cls && rp.stops.has(cls)) return true;
  if (round && rp.stops.has("round") && group.some((e) => e.type === "round")) return true;
  if (rp.stops.has("bonus") && (move.kind === "bonus_picks" || move.kind === "bonus_solve")) return true;
  return rp.stops.has(`s${move.seat}`);
}

// Whether playback stops after a step. A new round stops on its own card, once the solved board before it is done.
function stopsAt(step) {
  const group = rp.groups[rp.pos];
  if (step === "after") return rp.stops.has("round") && group.some((e) => e.type === "round");
  return caught(rp.pos, !rp.held.length);
}

// To the next or the last point the stops catch, at once. A point is a move, or what a solve held back: a new
// round's stop lands on its card, after the solved board. Points count 2k for move k and 2k + 1 for its card.
function jump(dir) {
  if (!rp) return;
  const splits = (k) => solvedSplit(rp.groups[k])[1].length > 0;
  const here = 2 * rp.pos + (splits(rp.pos) && !rp.held.length ? 1 : 0);
  const points = [];
  for (let k = 1; k < rp.groups.length; k++) {
    if (caught(k, false)) points.push(2 * k);
    if (rp.stops.has("round") && rp.groups[k].some((e) => e.type === "round")) points.push(2 * k + (splits(k) ? 1 : 0));
  }
  const to = dir > 0 ? points.find((v) => v > here) : points.filter((v) => v < here).pop();
  if (to === undefined) return dir > 0 ? seek(rp.groups.length - 1, true) : seek(0);
  seek(to >> 1, to % 2 === 1);
}

async function play() {
  if (!rp) return;
  rp.playing = !rp.playing;
  const run = ++rp.run;  // a newer Play or Pause ends this loop
  const going = () => rp && rp.playing && rp.run === run;
  renderTransport();
  let first = true;
  while (going()) {
    const step = await stepForward();
    if (!step || !going()) break;
    if (stopsAt(step) && !(first && step === "after")) break;  // Play on a solved board goes on to the next round
    first = false;
    const solved = rp.held.length && rp.groups[rp.pos].find((ev) => ev.type === "solved");
    await pause(solved ? (solved.source ? SOURCE_MS : SOLVED_MS) : 900 / rp.speed);
  }
  if (rp && rp.run === run) { rp.playing = false; renderTransport(); }
}

function updatePosition() {
  const pos = $("#transport .pos"), scrub = $('#transport [data-t="scrub"]');
  if (pos) pos.textContent = `Move ${rp.pos} of ${rp.groups.length - 1}`;
  if (scrub) scrub.value = rp.pos;
}

function renderTransport() {
  if (!rp) return;
  const last = rp.groups.length - 1;
  const box = $("#transport");
  box.innerHTML = `
    <div class="bar">
      <button class="icon" data-t="start" title="Start (Home)" aria-label="Back to the start">⏮</button>
      <button class="icon" data-t="prev" title="Back to the last stop (Shift ←)" aria-label="Back to the last stop">⏪</button>
      <button class="icon" data-t="back" title="Back a move (←)" aria-label="Back a move">◀</button>
      <button class="spin-btn" data-t="play" title="Play or pause (space)">${rp.playing ? "Pause" : "Play"}</button>
      <button class="icon" data-t="fwd" title="Forward a move (→)" aria-label="Forward a move">▶</button>
      <button class="icon" data-t="next" title="On to the next stop (Shift →)" aria-label="On to the next stop">⏩</button>
      <button class="icon" data-t="end" title="End (End)" aria-label="To the end">⏭</button>
      <select data-t="speed" aria-label="Speed">${[0.5, 1, 2, 4].map((s) => `<option value="${s}" ${s === rp.speed ? "selected" : ""}>${s}×</option>`).join("")}</select>
      <span class="pos">Move ${rp.pos} of ${last}</span>
      <label class="toggle"><input type="checkbox" data-t="animate" ${rp.animate ? "checked" : ""}> Animations</label>
      <label class="toggle"><input type="checkbox" data-t="reveal" ${rp.reveal ? "checked" : ""}> Show the answer</label>
      ${readButton()}
    </div>
    <input type="range" min="0" max="${last}" value="${rp.pos}" data-t="scrub" aria-label="Move">
    <div class="stops"><span class="label">Stop at:</span>${STOPS.map(([key, name]) =>
      `<button class="chip${rp.stops.has(key) ? " on" : ""}" data-stop="${key}">${name}</button>`).join("")}</div>`;
  box.querySelector('[data-t="start"]').onclick = () => seek(0);
  box.querySelector('[data-t="prev"]').onclick = () => jump(-1);
  box.querySelector('[data-t="back"]').onclick = stepBack;
  box.querySelector('[data-t="fwd"]').onclick = () => { rp.playing = false; stepForward(); };
  box.querySelector('[data-t="next"]').onclick = () => jump(1);
  box.querySelector('[data-t="end"]').onclick = () => seek(last, true);
  box.querySelector('[data-t="play"]').onclick = play;
  box.querySelector('[data-t="speed"]').onchange = (e) => { rp.speed = Number(e.target.value); e.target.blur(); };
  box.querySelector('[data-t="animate"]').onchange = (e) => { rp.animate = e.target.checked; store.set(ANIMATE_SAVED, rp.animate); e.target.blur(); };
  box.querySelector('[data-t="reveal"]').onchange = (e) => { rp.reveal = e.target.checked; drawAnswer(); queueMind(); };
  box.querySelector('[data-t="scrub"]').oninput = (e) => seek(Number(e.target.value));
  box.querySelector('[data-t="read"]').onclick = () => toggleRead();
  box.querySelectorAll("[data-stop]").forEach((b) => {
    b.onclick = () => {
      const key = b.dataset.stop;
      if (rp.stops.has(key)) rp.stops.delete(key); else rp.stops.add(key);
      store.set(STOPS_SAVED, [...rp.stops]);
      b.classList.toggle("on", rp.stops.has(key));
    };
  });
  document.querySelectorAll(".mv.now").forEach((m) => m.classList.remove("now"));
  const now = document.querySelector(`.mv[data-index="${rp.pos}"]`);
  if (now) now.classList.add("now");
}

// ---------- How to play ----------

// "rounds 1 to 3", "round 2", "rounds 2 and 3"
function roundsText(list) {
  if (!list.length) return "";
  if (list.length === 1) return `round ${list[0]}`;
  const run = list.every((r, i) => i === 0 || r === list[i - 1] + 1);
  if (run) return list.length === 2 ? `rounds ${list[0]} and ${list[1]}` : `rounds ${list[0]} to ${list[list.length - 1]}`;
  return `rounds ${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

// The top wedge's value by round, runs of equal values joined: "$2,500 in round 1, $3,500 in rounds 2 and 3, ..."
function topsText(tops) {
  const runs = [];
  tops.forEach((v, i) => {
    const last = runs[runs.length - 1];
    if (last && last.value === v) last.rounds.push(i + 1); else runs.push({ value: v, rounds: [i + 1] });
  });
  return runs.map((r) => `${money(r.value)} in ${roundsText(r.rounds)}`).join(", ");
}

function rulesHtml(r) {
  const env = r.envelopes, top = env[env.length - 1], rest = env.slice(0, -1);
  const envelopes = env.reduce((n, e) => n + e.count, 0);
  const envText = rest.length
    ? `${envelopes} sealed envelopes, from ${money(rest[0].value)} to ${money(rest[rest.length - 1].value)}, and ${top.count === 1 ? "one" : top.count} with ${money(top.value)}`
    : `${envelopes} sealed envelopes`;
  const v = money(r.vowel_cost);
  const special = (rounds) => (rounds.length ? ` (${roundsText(rounds)})` : "");
  return `
    <p>Three players take turns guessing a hidden phrase, one letter at a time. Whoever has the most money after
      ${r.main_rounds} rounds plays a bonus puzzle alone for a big prize.</p>

    <h3>The board</h3>
    <p>Each round hides a phrase behind tiles. The category under the board is your clue. Calling a letter turns
      every tile that holds it.</p>

    <h3>On your turn, do one of three things</h3>
    <ol>
      <li><b>Spin, then call a consonant.</b> If it's in the phrase, you win the wedge's amount for every tile it fills,
        and you go again. If it isn't, or someone already called it, your turn ends.</li>
      <li><b>Buy a vowel</b> (A, E, I, O, U) for ${v} out of your money this round. You pay even if it isn't there.
        If it's there you go again; if not, your turn ends. You need ${v} this round to buy one.</li>
      <li><b>Solve.</b> Type the whole phrase, spelled exactly, punctuation included. If you're right, you keep your
        money from this round (at least ${money(r.solve_minimum)}) and the round ends. If you're wrong, your turn ends.</li>
    </ol>
    <p>Only the player who solves keeps the round's money. The others lose what they made this round, but money from
      earlier rounds is safe. Once every consonant is showing, nobody can spin: buy a vowel or solve.</p>

    <h3>Wedges to watch</h3>
    <ul>
      <li><b>Bankrupt</b> takes all your money from this round, and any card you hold, and ends your turn.</li>
      <li><b>Lose a Turn</b> ends your turn.</li>
      <li><b>The top wedge</b> pays the most: ${topsText(r.tops)}.</li>
      <li><b>Free Play</b>: call any letter. A consonant wins ${money(r.free_play)} a tile, a vowel is free, and a
        miss doesn't end your turn. You can't solve on that spin.</li>
      ${r.wild_rounds.length ? `<li><b>Wild Card</b>${special(r.wild_rounds)}: call a right consonant on it to take the card.
        It stays with you from round to round. After a right consonant on a money wedge, you may spend it to call one
        more consonant at the same amount. Still holding it at the bonus round? It gives you an extra consonant there.</li>` : ""}
      ${r.million_rounds.length ? `<li><b>The Million wedge</b>${special(r.million_rounds)}: a thin ${money(r.million_center)}
        slice between two Bankrupt slices. A right consonant on the middle wins the Million card, but you keep it only
        if you solve that round. In the bonus round it turns the ${money(r.million_swap[0])} envelope into
        ${money(r.million_swap[1])}.</li>` : ""}
      ${r.mystery_rounds.length ? `<li><b>Mystery</b>${special(r.mystery_rounds)}: ${money(r.mystery_face)} a tile. After a
        right consonant, keep the money or flip the wedge over: one Mystery wedge hides ${money(r.mystery_prize)},
        the other hides Bankrupt.</li>` : ""}
      ${r.express_rounds.length ? `<li><b>Express</b>${special(r.express_rounds)}: ${money(r.express)} a tile. After a
        right consonant you may ride the Express: call consonants at ${money(r.express)} and buy vowels at
        ${money(r.express_vowel_cost)} with no more spinning, until you solve. One miss or one wrong answer counts as
        Bankrupt.</li>` : ""}
    </ul>

    <h3>The bonus round</h3>
    <p>The player with the most money plays alone (a tie is settled by a random draw). They spin for one of
      ${envText}, and nobody sees which until the end. ${r.bonus_letters.join(" ")} are shown for free. Pick
      ${r.bonus_consonants} more consonants and 1 vowel (one more consonant with a Wild Card), see the board, then make
      one guess within ${r.bonus_seconds} seconds. Solve it and the envelope is yours.</p>

    <h3>One change from TV</h3>
    <p>There are no toss-up puzzles. Every round is played on the wheel.</p>

    <h3>Keys</h3>
    <ul>
      <li><kbd>S</kbd> spins. After the wheel stops, type the consonant you want. A key pressed while it's still turning counts once it stops.</li>
      <li>Type <kbd>A</kbd> <kbd>E</kbd> <kbd>I</kbd> <kbd>O</kbd> <kbd>U</kbd> on your turn to buy that vowel.</li>
      <li>To solve, click the answer box, type the phrase, and press <kbd>Enter</kbd>.</li>
      <li>In the bonus round, type your picks, then press <kbd>Enter</kbd> to reveal them.</li>
      <li>In a replay: <kbd>Space</kbd> plays or pauses, <kbd>←</kbd> <kbd>→</kbd> step, <kbd>Shift</kbd>+<kbd>←</kbd> <kbd>→</kbd> jump between stops, <kbd>Home</kbd> <kbd>End</kbd> jump to the start or the end.</li>
      <li><kbd>R</kbd> opens and closes the bot's read, when no human plays and in replays.</li>
      <li><kbd>F</kbd> turns Follow play on and off while the bot's read is open: its card switches to each seat's tab as that seat plays.</li>
      <li><kbd>?</kbd> opens and closes this page.</li>
    </ul>`;
}

async function toggleRules() {
  const box = $("#rules");
  if (box.open) { box.close(); return; }
  if (!setupInfo) setupInfo = await (await fetch("/api/setup")).json();
  $("#rules-body").innerHTML = setupInfo.rules ? rulesHtml(setupInfo.rules) : "<p>The rules couldn't load.</p>";
  box.showModal();
  $("#rules-close").focus();
}

$("#nav-rules").onclick = toggleRules;
$("#setup-rules").onclick = toggleRules;
$("#rules-close").onclick = () => $("#rules").close();
$("#rules").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });  // the backdrop

// ---------- Keys ----------

// Keys typed into a text box stay there; a checkbox, a slider, or a button left focused by a click doesn't take
// the key from the game.
const TYPING = 'input:not([type="checkbox"]):not([type="radio"]):not([type="range"]), select, textarea';
const EARLY_MS = 4000;  // a key pressed while the human's controls are on their way counts when they arrive
let earlyKey = null;

document.addEventListener("keydown", (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if ($("#rules").open) {
    if (e.key === "?") { e.preventDefault(); toggleRules(); }
    return;  // Escape closes the sheet by itself
  }
  if (e.target.closest(TYPING)) return;
  if (e.key === "?") { e.preventDefault(); toggleRules(); return; }
  if ((e.key === "r" || e.key === "R") && readAvailable()) { e.preventDefault(); toggleRead(); return; }
  if ((e.key === "f" || e.key === "F") && readAvailable() && isReadOpen()) { e.preventDefault(); toggleFollow(); return; }
  if (e.key === "Escape" && readAvailable() && isReadOpen() && !DOCKED.matches) { toggleRead(false); return; }
  if (mode === "replay" && rp && !$("#game").hidden) {
    const acts = e.shiftKey ? { ArrowRight: () => jump(1), ArrowLeft: () => jump(-1) }
      : { ArrowRight: () => { rp.playing = false; stepForward(); }, ArrowLeft: stepBack, " ": play, Home: () => seek(0), End: () => seek(rp.groups.length - 1, true) };
    if (acts[e.key]) {
      e.preventDefault();
      if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();  // or a focused button clicks too
      acts[e.key]();
    }
    return;
  }
  if (mode !== "play" || over) return;
  if (prompt && humans.includes(prompt.seat)) {
    if (playKey(e.key)) { e.preventDefault(); if (e.target.matches("button")) e.target.blur(); }
    return;
  }
  // The wheel is still turning, or a letter is still landing, on a human's turn: keep the key for their controls.
  if (table && humans.includes(table.turn) && e.key.length === 1 && ALPHABET.includes(e.key.toUpperCase())) {
    earlyKey = { key: e.key, at: Date.now() };
    e.preventDefault();
  }
});

// A key on the human's controls: what it does in this phase, or false when it does nothing.
function playKey(key) {
  const p = prompt, legal = new Set(p.legal), c = key.toUpperCase();
  if (p.phase === "bonus_picks") {
    if (key === "Enter") { const go = $("[data-picks-go]"); if (go && !go.disabled) { go.click(); return true; } return false; }
    const b = c.length === 1 && document.querySelector(`[data-pick="${c}"]`);
    if (b) { b.click(); return true; }
    return false;
  }
  if (c.length !== 1 || !ALPHABET.includes(c) || (table && table.used.includes(c))) return false;
  const vowel = VOWELS.has(c);
  switch (p.phase) {
    case "call_consonant":
    case "wild_consonant":
      if (vowel) return false;
      send(c);
      return true;
    case "free_play":
      send(c);
      return true;
    case "express":
      if (!vowel && legal.has("call_consonant")) { send(c); return true; }
      if (vowel && legal.has("buy_vowel")) { send(`v ${c}`); return true; }
      return false;
    case "turn":
      if (c === "S" && legal.has("spin")) { send("s"); return true; }
      if (vowel && legal.has("buy_vowel")) { send(`v ${c}`); return true; }
      return false;
  }
  return false;
}

// The human's controls are up: a key pressed while they were on their way plays now, if it's still fresh.
function playEarlyKey() {
  const k = earlyKey;
  earlyKey = null;
  if (k && Date.now() - k.at < EARLY_MS && prompt && humans.includes(prompt.seat)) playKey(k.key);
}

// ---------- The result ----------

function renderOver(ev) {
  show("over");
  const box = $("#over");
  const totals = ev.totals, best = Math.max(...totals);
  const b = ev.bonus;
  const rows = b ? b.rows.map((row) => `<div class="row">${row.map((ch) => (ch === " " ? `<div class="tile gap"></div>` : `<div class="tile shown">${ch}</div>`)).join("")}</div>`).join("") : "";
  const replayButtons = mode === "replay" ? `<button data-o="back">Back to the game</button><button data-o="list">All replays</button>` : "";
  box.innerHTML = `
    <h1>${winnerLine(totals)}</h1>
    ${b ? `<div class="board-wrap"><div class="round-line">Bonus round · ${escapeHtml(b.category)}</div><div class="board">${rows}</div>
      <div class="category">${escapeHtml(seatName(b.seat))} ${b.solved ? "solved it" : "missed it"}. The envelope held ${b.envelope_text}.</div></div>` : ""}
    <table class="totals"><thead><tr><th>Seat</th><th class="num">Before the bonus</th><th class="num">Final total</th></tr></thead>
      <tbody>${totals.map((t, i) => `<tr class="${t === best ? "winner" : ""}"><td>Seat ${i + 1} · ${escapeHtml(nameOf(i) || (isYou(i) ? "You" : short(seats[i] ? seats[i].label : "")))}</td>
        <td class="num">${money(ev.before_bonus[i])}</td><td class="num">${money(t)}</td></tr>`).join("")}</tbody></table>
    ${ev.usage.length ? `<div class="usage">${ev.usage.map((u) => `${escapeHtml(u.model)}: ${u.calls} calls, ${Number(u.tokens).toLocaleString()} tokens (${Number(u.cached).toLocaleString()} from cache), $${Number(u.cost).toFixed(4)}`).join("<br>")}</div>` : ""}
    <div class="usage">Log: <code>${escapeHtml(ev.log)}</code></div>
    <div class="actions"><button class="spin-btn" data-o="new">New game</button>${replayButtons}</div>`;
  box.querySelector('[data-o="new"]').onclick = newGame;
  if (mode === "replay") {
    box.querySelector('[data-o="back"]').onclick = () => seek(rp.groups.length - 1 - 1 >= 0 ? rp.groups.length - 2 : 0);
    box.querySelector('[data-o="list"]').onclick = () => { setHash("replays"); showReplays(); };
  } else {
    $("#status").textContent = "Game over";
  }
}

function winnerLine(totals) {
  const best = Math.max(...totals);
  const winners = totals.map((t, i) => (t === best ? i : -1)).filter((i) => i >= 0);
  if (winners.length > 1) return `A tie at ${money(best)}`;
  return isYou(winners[0]) ? `You won with ${money(best)}!` : `${escapeHtml(seatName(winners[0]))} wins with ${money(best)}!`;
}

function newGame() {
  if (gameId && mode === "play") fetch(`/api/games/${gameId}`, { method: "DELETE" }).catch(() => {});
  gameId = null; rp = null; mode = "play";
  history.replaceState(null, "", location.pathname);
  routed = "";
  showSetup();
}

// ---------- Start ----------

$("#start").onclick = startGame;
$("#brand").onclick = (e) => { e.preventDefault(); newGame(); };
$("#nav-play").onclick = newGame;
$("#nav-replays").onclick = () => { setHash("replays"); showReplays(); };
document.querySelectorAll("[data-preset]").forEach((b) => { b.onclick = () => drawPickers(b.dataset.preset.split(",")); });

// The address after # says what's on screen: g=<game>, r=<log>, or replays. Changes the page makes itself are
// remembered, so only the back and forward buttons, or a typed address, route again.
let routed = null;
function setHash(h) {
  routed = h;
  if (location.hash.slice(1) !== h) location.hash = h;
}

function route() {
  const h = location.hash.slice(1);
  if (h === routed) return;
  routed = h;
  if (h.startsWith("g=")) connect(h.slice(2));
  else if (h.startsWith("r=")) openReplay(decodeURIComponent(h.slice(2)));
  else if (h === "replays") showReplays();
  else showSetup();
}
window.addEventListener("hashchange", route);
route();
