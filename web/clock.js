/* The page for when nothing plays. index.html calls startClock, showClock and setInfo. */
let weather = null, clockOn = false, skyName = "";
const HOUR = 3600;
const hhmm = t => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const deg = x => `${Math.round(x) || 0}°`.replace("-", "−");
const make = (tag, cls, text) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
};

/* ---------- weather words and pictures ---------- */
const WORDS = {
  0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Cloudy", 45: "Fog", 48: "Freezing fog",
  51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
  61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
  71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
  80: "Light showers", 81: "Showers", 82: "Heavy showers", 85: "Snow showers", 86: "Heavy snow showers",
  95: "Thunderstorm", 96: "Thunderstorm, hail", 97: "Heavy thunderstorm", 99: "Thunderstorm, hail",
};
const kind = c => c <= 1 ? "clear" : c === 2 ? "partly" : c === 3 ? "cloud" : c <= 48 ? "fog"
  : c >= 95 ? "storm" : (c >= 71 && c <= 77) || c === 85 || c === 86 ? "snow" : "rain";
const wet = c => c >= 51;

const CLOUD = "M10.5 24a5.5 5.5 0 0 1-.6-10.97 7.6 7.6 0 0 1 14.7-1.2A6.2 6.2 0 0 1 24.3 24Z";
function icon(code, day) {
  const k = kind(code), g = [];
  const sun = (x, y, r) => {
    let s = `<circle cx="${x}" cy="${y}" r="${r}" fill="#ffd66b"/>`;
    for (let i = 0; i < 8; i++) {
      const a = i * Math.PI / 4, p = d => `${(x + Math.cos(a) * d).toFixed(1)} ${(y + Math.sin(a) * d).toFixed(1)}`;
      s += `<path d="M${p(r + 2.4)}L${p(r + 4.8)}" stroke="#ffd66b" stroke-width="2" stroke-linecap="round"/>`;
    }
    return s;
  };
  const moon = (x, y, r) => `<path transform="translate(${x} ${y}) scale(${r / 8})" d="M2.5-8A8.2 8.2 0 1 0 8 3.4 6.8 6.8 0 0 1 2.5-8Z" fill="#fff3cf"/>`;
  if (k === "clear") g.push(day ? sun(16, 16, 6.4) : moon(16, 16, 10));
  else {
    if (k === "partly") g.push(day ? sun(21.5, 10.5, 4.6) : moon(22.5, 9.5, 6));
    const up = k === "partly" ? 2.5 : k === "cloud" ? -1 : -4;
    g.push(`<path d="${CLOUD}" transform="translate(-1 ${up})" fill="#fff" ${k === "partly" ? "" : 'fill-opacity=".92"'}/>`);
    const line = (x1, y1, x2, y2, c) => `<path d="M${x1} ${y1}L${x2} ${y2}" stroke="${c}" stroke-width="2.1" stroke-linecap="round"/>`;
    if (k === "rain") for (const x of [10.5, 16, 21.5]) g.push(line(x, 23.5, x - 1.8, 28, "#8fd0ff"));
    if (k === "snow") for (const [x, y] of [[10, 24], [16, 27.5], [22, 24]]) g.push(`<circle cx="${x}" cy="${y}" r="1.7" fill="#fff"/>`);
    if (k === "fog") g.push(line(8, 24, 23, 24, "#ffffffb8"), line(11, 28, 26, 28, "#ffffff80"));
    if (k === "storm") g.push('<path d="M17.5 20.5 13 26.4h3.4L15 31l5.4-6.6h-3.5l1.8-3.9Z" fill="#ffd66b"/>');
  }
  return `<svg viewBox="0 0 32 32" aria-hidden="true">${g.join("")}</svg>`;
}
// The words beside the temperature: rain or snow on its way matters more than "Cloudy".
function sayWeather(w, now) {
  if (!wet(w.code)) {
    const h = w.hours.find(h => h.t > now && h.t < now + 8 * HOUR && wet(h.code) && h.rain >= 45);
    if (h) return `${{ snow: "Snow", storm: "Storms" }[kind(h.code)] || "Rain"} from ${hhmm(h.t)}`;
  }
  return WORDS[w.code] || "";
}

/* ---------- the sky behind it ---------- */
const SKIES = {
  night: ["#0a1038", "#2c3fa0", "#5a2f96", "#1d62a0"],
  twilight: ["#241f5c", "#c4527a", "#f0955a", "#5a3a86"],
  day: ["#1c62ad", "#4f9fd6", "#2b7cc4", "#79b9dc"],
  grey: ["#3d4f66", "#65798f", "#4a5d76", "#7f8fa0"],
  greynight: ["#141a3c", "#4a5c96", "#43306e", "#5f7aa8"],
  wet: ["#22394f", "#3f627d", "#2b4a63", "#4f6f86"],
  snow: ["#4a617f", "#7d95b0", "#5d7694", "#93a6bb"],
};
function pickSky(now) {
  const w = weather, h = new Date().getHours();
  let day = h >= 7 && h < 18, edge = false;
  if (w && w.sun.length) {
    day = w.sun.some(([up, down]) => now >= up && now < down);
    edge = w.sun.some(s => s.some(t => Math.abs(now - t) < 40 * 60));
  }
  const k = w ? kind(w.code) : "clear", dull = k !== "clear" && k !== "partly";
  if (edge && !wet(w.code)) return "twilight";
  if (!day) return dull ? "greynight" : "night";
  return k === "snow" ? "snow" : k === "rain" || k === "storm" ? "wet" : dull ? "grey" : "day";
}
function paintSky(force) {
  const name = pickSky(Date.now() / 1000);
  if (!force && name === skyName) return;
  skyName = name;
  const c = document.createElement("canvas"); c.width = c.height = 256;
  const g = c.getContext("2d"), [a, b, d, e] = SKIES[name];
  g.fillStyle = a; g.fillRect(0, 0, 256, 256);
  for (const [x, y, r, col] of [[205, 60, 150, b], [50, 205, 150, d], [215, 225, 110, e]]) {
    const q = g.createRadialGradient(x, y, 0, x, y, r);
    q.addColorStop(0, col); q.addColorStop(1, col + "00");
    g.fillStyle = q; g.fillRect(0, 0, 256, 256);
  }
  setBackdrop(c);
}

/* ---------- putting it together ---------- */
function startClock() {
  for (const id of ["date", "time", "air"]) { const el = make("div"); el.id = id; $("rest").append(el); }
  tickClock(); setInterval(tickClock, 1000);
}
let minute = "";
function tickClock() {
  const d = new Date(), t = hhmm(d / 1000);
  if (t === minute) return;
  const old = minute; minute = t;
  $("time").replaceChildren(...[...t].map((c, i) => make("span", c === ":" ? "colon" : old && old[i] !== c ? "new" : "", c)));
  $("date").textContent = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  // Creep a few pixels around, so nothing burns into the screen.
  const n = d.getHours() * 60 + d.getMinutes();
  $("rest").style.transform = `translate(${Math.round(4 * Math.sin(n / 7))}px,${Math.round(3 * Math.cos(n / 11))}px)`;
  if (weather && d / 1000 - weather.at > 3 * HOUR) weather = null; // too old to trust
  fillWeather();
}
function fillWeather() {
  const w = weather;
  $("air").innerHTML = w ? icon(w.code, w.day) : "";
  if (w) $("air").append(make("span", "", deg(w.temp)), make("span", "", sayWeather(w, Date.now() / 1000)));
  const alarm = alarmBadge();
  if (alarm) $("air").append(alarm);
  if (clockOn) paintSky();
}
function setInfo(m) { weather = m.weather; fillWeather(); }
function showClock(on) {
  const was = clockOn; clockOn = on;
  $("shade").classList.toggle("calm", on);
  if (on && !was) paintSky(true);
}
