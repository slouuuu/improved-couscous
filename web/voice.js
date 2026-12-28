/* The orb, the timers, and the ringing screen. index.html calls startVoice, setVoice and setTimers. */
let timerList = [], nextAlarm = null, talkTimer;
const tell = message => { if (socket && socket.readyState === 1) socket.send(JSON.stringify(message)); };

function startVoice() {
  const add = (html) => { document.body.insertAdjacentHTML("beforeend", html); return document.body.lastElementChild; };
  add('<div id="timers"></div>');
  add('<div id="talk" aria-live="polite"><p id="said"></p><p id="reply"></p><div id="orb"><i></i><i></i><i></i><i></i></div></div>');
  const mic = add('<button id="mic" type="button" aria-label="Talk"><svg viewBox="0 0 24 24"><path d="M12 15a3.500 3.500 0 0 0 3.500-3.500v-5a3.500 3.500 0 0 0-7 0v5A3.500 3.500 0 0 0 12 15Zm6.500-3.500a1 1 0 0 0-2 0 4.500 4.500 0 0 1-9 0 1 1 0 0 0-2 0 6.500 6.500 0 0 0 5.500 6.400V20.500a1 1 0 0 0 2 0v-2.600a6.500 6.500 0 0 0 5.500-6.400Z"/></svg></button>');
  const ring = add('<div id="ring" hidden><p id="ringname"></p><b id="ringtime"></b><div><button type="button" class="later">Snooze</button><button type="button" class="stop">Stop</button></div></div>');
  const press = (el, act) => {
    for (const t of ["pointerdown", "pointerup"]) el.addEventListener(t, e => e.stopPropagation());
    el.addEventListener("click", e => { e.stopPropagation(); act(e); });
  };
  press(mic, () => tell({ do: "listen" }));
  press(ring, e => {
    if (e.target.closest(".later")) tell({ do: "ring_snooze" });
    else if (e.target.closest(".stop")) tell({ do: "ring_stop" });
  });
  press($("timers"), e => { const b = e.target.closest("button"); if (b) tell({ do: "timer_cancel", id: +b.dataset.id }); });
  setInterval(paintTimers, 200);
}

function setVoice(m) {
  const talk = $("talk");
  clearTimeout(talkTimer);
  const hide = () => { talk.classList.remove("up"); document.body.classList.remove("talking", "words"); };
  if (m.state === "off") return hide();
  if (!talk.classList.contains("up") || m.state === "listening") $("said").textContent = $("reply").textContent = "";
  talk.classList.add("up");
  talk.classList.toggle("thinking", m.state === "thinking");
  talk.classList.toggle("answer", m.state === "answer");
  if (m.state === "listening") $("orb").style.setProperty("--s", (.72 + .5 * m.level).toFixed(2));
  document.body.classList.add("talking");
  if (m.heard) $("said").textContent = m.heard;
  if (m.state === "answer") $("reply").textContent = m.text;
  document.body.classList.toggle("words", !!($("said").textContent || $("reply").textContent));
  talkTimer = setTimeout(hide, 20000); // in case the PC goes quiet
}

const spell = s => {
  s = Math.max(Math.ceil(s), 0);
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), two = n => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
};
function setTimers(m) {
  const now = performance.now();
  timerList = m.timers.map(t => ({ ...t, end: now + t.left * 1000 }));
  nextAlarm = m.alarms.length ? Date.now() + m.alarms[0].left * 1000 : null;
  $("timers").replaceChildren(...timerList.slice(0, 3).map(t => {
    const el = document.createElement("div");
    el.className = "timer";
    el.innerHTML = '<svg viewBox="0 0 36 36"><circle cx="18" cy="18" r="15"/><circle cx="18" cy="18" r="15" pathLength="100" stroke-dasharray="100 100"/></svg>';
    if (t.name) { const n = document.createElement("span"); n.textContent = t.name; el.append(n); }
    t.text = document.createElement("div"); t.arc = el.querySelectorAll("circle")[1];
    const x = document.createElement("button"); x.type = "button"; x.dataset.id = t.id; x.textContent = "×"; x.setAttribute("aria-label", "Cancel timer");
    el.append(t.text, x);
    return el;
  }));
  const r = m.ringing, ring = $("ring");
  ring.hidden = !r;
  document.body.classList.toggle("ringing", !!r);
  if (r) {
    ring.classList.toggle("alarm", r.kind === "alarm");
    ring.querySelector(".later").hidden = r.kind !== "alarm";
    $("ringname").textContent = r.name || (r.kind === "alarm" ? "Good morning" : "Time's up");
    if (r.kind === "alarm" && new Date().getHours() >= 12) $("ringname").textContent = r.name || "Alarm";
    $("ringtime").textContent = r.kind === "alarm" ? hhmm(Date.now() / 1000) : spell(0);
  }
  paintTimers();
  fillWeather();
}
function paintTimers() {
  const now = performance.now();
  for (const t of timerList) {
    const left = (t.end - now) / 1000, text = spell(left);
    if (t.text.textContent !== text) t.text.textContent = text;
    t.arc.style.strokeDashoffset = 100 * (1 - Math.min(Math.max(left / t.total, 0), 1));
  }
}
// On the clock page, the next alarm within a day sits beside the weather.
function alarmBadge() {
  if (!nextAlarm || nextAlarm < Date.now() || nextAlarm - Date.now() > 864e5) return null;
  const el = make("span", "alarm");
  el.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 5a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm1 4v3.600l2.500 1.500-1 1.700L11 13.700V9ZM5.700 2.900 2.300 5.700l1.300 1.600L7 4.500ZM17 4.500l3.400 2.800 1.300-1.600-3.400-2.800Z"/></svg>';
  el.append(hhmm(nextAlarm / 1000));
  return el;
}
