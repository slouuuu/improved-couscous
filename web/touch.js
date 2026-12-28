/* Touch, mouse and keyboard. index.html calls startTouch, setCan and showProgress. */
let socket = null, trustUntil = 0;      // ignore the player's position for a moment after a touch
let browsing = null, homeNow = 0;       // where the lyrics were dragged to, or null when they follow the song
let can = [], awakeAt = 0, sleepTimer, browseTimer, scrub = null;
const allowed = what => can.includes(what) && key !== null;
const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function setCan(list) {
  can = list;
  for (const n of ["play", "seek", "next", "prev"]) stage.classList.toggle("can-" + n, can.includes(n));
}
function wake() {
  if (!document.body.classList.contains("awake")) awakeAt = performance.now();
  document.body.classList.add("awake");
  clearTimeout(sleepTimer);
  sleepTimer = setTimeout(sleepNow, 3200);
}
function sleepNow() {
  clearTimeout(sleepTimer);
  if (scrub === null) document.body.classList.remove("awake"); else wake();
}

/* ---------- asking the player ---------- */
function ask(what, position) {
  if (!allowed(what === "pause" ? "play" : what) || !socket || socket.readyState !== 1) return;
  socket.send(JSON.stringify({ do: what, position }));
  // Show it at once; the player confirms a moment later.
  if (what === "play" || what === "pause" || what === "seek") {
    base = what === "seek" ? position : window.position();
    baseAt = performance.now();
    if (what !== "seek") playing = what === "play";
    stage.classList.toggle("paused", !playing);
    trustUntil = baseAt + 1300;
  }
}
const toggle = () => ask(playing ? "pause" : "play");
function seek(to) { ask("seek", clamp(to, 0, duration ? duration - .5 : to)); follow(); }

/* ---------- looking around in the lyrics ---------- */
function browse(home) {
  const last = rows.length - 1, mid = words.clientHeight * .42;
  browsing = clamp(home, mid - offsets[last] - heights[last] / 2, mid);
  roll.classList.add("browse");
  place(true);
  clearTimeout(browseTimer);
  browseTimer = setTimeout(follow, 4500);
}
function follow() {
  if (browsing === null) return;
  clearTimeout(browseTimer);
  browsing = null;
  roll.classList.remove("browse");
  place(false);
}

/* ---------- progress bar ---------- */
function showProgress(pos) {
  const at = scrub !== null ? scrub : duration ? clamp(pos, 0, duration) : 0;
  $("fill").style.transform = `scaleX(${duration ? at / duration : 0})`;
  if (!document.body.classList.contains("awake")) return;
  const a = mmss(at), b = "−" + mmss(Math.max(duration - at, 0));
  if ($("gone").textContent !== a) $("gone").textContent = a;
  if ($("left").textContent !== b) $("left").textContent = b;
}

function startTouch() {
  const icon = (d, cls = "") => `<svg viewBox="0 0 24 24" class="${cls}" aria-hidden="true"><path d="${d}"/></svg>`;
  const button = (id, label, inner) => {
    const b = document.createElement("button");
    b.id = id; b.type = "button"; b.setAttribute("aria-label", label); b.innerHTML = inner;
    return b;
  };
  stage.classList.add("stage");
  const ctl = document.createElement("div"); ctl.id = "ctl";
  const NEXT = "M4.2 6.1c0-1 1.1-1.600 2-1l7.300 4.900V6.100c0-1 1.100-1.600 2-1l7.200 4.900c1.300.9 1.300 2.900 0 3.900l-7.200 4.900c-.9.6-2 0-2-1V14l-7.300 4.900c-.9.600-2 0-2-1Z";
  ctl.append(
    button("prev", "Previous song", icon(NEXT).replace("<path", '<path transform="translate(25.500) scale(-1 1)"')),
    button("toggle", "Play or pause", icon("M7.500 4.500h2.200c.7 0 1.200.5 1.200 1.200v12.600c0 .7-.5 1.200-1.200 1.200H7.500c-.7 0-1.200-.5-1.200-1.200V5.700c0-.7.5-1.200 1.200-1.200Zm6.800 0h2.200c.7 0 1.200.5 1.200 1.200v12.600c0 .7-.5 1.200-1.200 1.200h-2.200c-.7 0-1.200-.5-1.200-1.200V5.700c0-.7.5-1.200 1.200-1.200Z", "halt")
      + icon("M7 5.300c0-1.100 1.200-1.800 2.200-1.200l10.700 6.600c.9.600.9 1.900 0 2.500L9.200 19.900c-1 .6-2.200-.1-2.200-1.200Z", "go")),
    button("next", "Next song", icon(NEXT)));
  $("cover").append(ctl);

  // Times sit beside the bar, not in it, because the bar itself is stretched.
  const holder = document.createElement("div"), clocks = document.createElement("div"), bar = $("bar");
  holder.id = "track"; clocks.id = "clocks";
  for (const id of ["gone", "left"]) { const s = document.createElement("span"); s.id = id; clocks.append(s); }
  bar.replaceWith(holder); holder.append(bar, clocks);

  const full = button("full", "Full screen", icon("M4 4h6v2H6v4H4Zm10 0h6v6h-2V6h-4ZM4 14h2v4h4v2H4Zm14 0h2v6h-6v-2h4Z"));
  if (document.fullscreenEnabled) document.body.append(full);
  const goFull = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {});

  /* One finger or the mouse: a tap, a swipe sideways, or a drag through the lyrics. */
  let down = null, moved = false;
  const onBar = e => { const r = bar.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1) * duration; };
  addEventListener("pointerdown", e => {
    if (!e.isPrimary || e.button) return;
    moved = false;
    down = { x: e.clientX, y: e.clientY, at: performance.now(), home: homeNow, way: "", lyrics: words.contains(e.target) && lines.length };
    if (bar.contains(e.target) && allowed("seek")) { scrub = onBar(e); down.way = "bar"; bar.classList.add("held"); wake(); }
  });
  addEventListener("pointermove", e => {
    if (!e.isPrimary) return;
    if (e.pointerType === "mouse" && Math.abs(e.movementX) + Math.abs(e.movementY) > 1) wake();
    if (!down) return;
    const dx = e.clientX - down.x, dy = e.clientY - down.y;
    if (!down.way && Math.hypot(dx, dy) > 12) { down.way = Math.abs(dx) > Math.abs(dy) ? "side" : "up"; moved = true; }
    if (down.way === "bar") { scrub = onBar(e); wake(); }
    if (down.way === "up" && down.lyrics) browse(down.home + dy);
  });
  const release = e => {
    if (!e.isPrimary || !down) return;
    const d = down, dx = e.clientX - d.x; down = null;
    if (d.way === "bar") {
      const to = scrub; scrub = null; moved = true; bar.classList.remove("held");
      if (e.type === "pointerup") seek(to);
    } else if (d.way === "side" && e.type === "pointerup" && Math.abs(dx) > Math.max(innerWidth * .07, 45) && performance.now() - d.at < 700) {
      ask(dx < 0 ? "next" : "prev"); wake();
    }
  };
  addEventListener("pointerup", release); addEventListener("pointercancel", release);

  addEventListener("click", e => {
    if (moved) { moved = false; return; }
    const b = e.target.closest("button"), row = e.target.closest(".line");
    if (b) {
      if (performance.now() - awakeAt < 300 && e.detail) return; // this tap only brought the buttons up
      if (b.id === "full") goFull(); else if (b.id === "toggle") toggle(); else ask(b.id);
      return wake();
    }
    const i = row ? rows.indexOf(row) : -1;
    if (i >= 0 && !lines[i].dots && allowed("seek")) return seek(lines[i].t);
    if (e.pointerType === "mouse") return wake();
    if (document.body.classList.contains("awake")) sleepNow(); else wake();
  });
  addEventListener("wheel", e => {
    if (words.contains(e.target) && rows.length && focus !== -2) browse(homeNow - e.deltaY * (e.deltaMode ? 30 : 1));
  }, { passive: true });
  addEventListener("keydown", e => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const k = e.key.toLowerCase();
    if (k === " ") { if (!e.repeat) toggle(); }
    else if (k === "arrowleft") seek(position() - 5);
    else if (k === "arrowright") seek(position() + 5);
    else if (k === "n" && !e.repeat) ask("next");
    else if (k === "p" && !e.repeat) ask("prev");
    else if (k === "f") goFull();
    else return;
    e.preventDefault(); wake();
  });
}
