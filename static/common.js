// Small helpers that every screen uses.

export const app = document.getElementById("app");
export const [, side, token] = location.pathname.split("/");
export const base = `/api/f/${token}`;

// Text always goes in as text, never as HTML, because names and stories come from people.
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.flat(Infinity).filter((c) => c != null && c !== false));
  return el;
}

const ICONS = {
  play: "M8 5v14l11-7z", pause: "M6 5h4v14H6zM14 5h4v14h-4z", stop: "M6 6h12v12H6z",
  mic: "M12 15a4 4 0 0 0 4-4V6a4 4 0 0 0-8 0v5a4 4 0 0 0 4 4zm7-4a7 7 0 0 1-6 6.9V21h-2v-3.1A7 7 0 0 1 5 11h2a5 5 0 0 0 10 0z",
  phone: "M6.600 10.800a15 15 0 0 0 6.600 6.600l2.200-2.200a1 1 0 0 1 1-.25 11.500 11.500 0 0 0 3.600.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.500a1 1 0 0 1 1 1c0 1.250.2 2.450.57 3.570a1 1 0 0 1-.25 1z",
  next: "M5 5v14l9-7zM16 5h3v14h-3z", send: "M3 20v-6l9-2-9-2V4l19 8z",
  again: "M12 5V1L6 6.500l6 5.500V8a5 5 0 1 1-5 5H4a8 8 0 1 0 8-8z",
  check: "m9.5 17.5-5-5L6 11l3.5 3.5L18 6l1.5 1.5z",
  mute: "M19 11h-1.700c0 .74-.16 1.430-.43 2.050l1.230 1.230c.56-.98.9-2.090.9-3.280zm-4.020.17c0-.06.020-.11.020-.17V5a3 3 0 0 0-6 0v.18zM4.270 3 3 4.270l6.010 6.010V11a3 3 0 0 0 3.640 2.920l1.660 1.660c-.71.33-1.500.52-2.310.52-2.760 0-5.300-2.100-5.300-5.100H5c0 3.410 2.720 6.230 6 6.720V21h2v-3.280c.91-.13 1.770-.45 2.540-.9L19.730 21 21 19.730z",
  cross: "m17.700 4.900 1.400 1.400L13.400 12l5.700 5.700-1.400 1.400L12 13.400l-5.700 5.700-1.400-1.400L10.600 12 4.900 6.300l1.400-1.400L12 10.600z",
};
export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

export async function api(path, options) {
  let response;
  try { response = await fetch(path, options); }
  catch { throw new Error("Could not reach Nani. Check your connection and try again."); }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const text = typeof body.detail === "string" ? body.detail : "Something went wrong. Please try again.";
    throw Object.assign(new Error(text), { status: response.status });
  }
  return body;
}
export const post = (path, data) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data ?? {}),
});
export const remove = (path) => api(path, { method: "DELETE" });
export function postAudio(path, blob, fields = {}) {
  const form = new FormData();
  form.append("audio", blob, "voice.wav");
  for (const [k, v] of Object.entries(fields)) if (v != null) form.append(k, v);
  return api(path, { method: "POST", body: form });
}

// Some hosts stop working once they have answered, so the page asks for the rest of the work in a request of its own.
// what is "stories" or "words". If this page closes too early, the grandchild's page asks again.
export const finish = (what, id) => fetch(`${base}/${what}/${id}/work`, { method: "POST", keepalive: true }).catch(() => {});

let noticeTimer;
export function notice(text) {
  const el = document.getElementById("notice");
  el.textContent = text;
  el.classList.add("show");
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => el.classList.remove("show"), 6000);
}

export const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
export const date = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
export const day = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
export const sampleBar = () => h("p", { class: "practice" },
  "A sample family, just for you. This Nani is a Sarvam computer voice, and the captions are what Sarvam wrote, mistakes included. Your own voice is not recorded unless you agree to it.");
// The bar scrolls away, so every card of the sample says it too.
export const sampleMark = (state) => state.sample && h("p", { class: "sample" }, "Sample, spoken by a computer");
export const practiceBar = () => h("p", { class: "practice" },
  "Practice mode: no Sarvam key found, so captions are samples and voices are a chime.");

// Asks before something is gone for good, or before anything is recorded. Resolves to true only if they press yes.
export function sure(question, yes, no = "Keep it", cls = "danger") {
  return new Promise((done) => {
    const finish = (answer) => { box.close(); box.remove(); done(answer); };
    const box = h("dialog", { oncancel: () => finish(false) }, [question].flat().map((text) => h("p", {}, text)),
      h("div", { class: "actions" }, h("button", { class: "secondary", onclick: () => finish(false) }, no),
        h("button", { class: cls, onclick: () => finish(true) }, yes)));
    document.body.append(box);
    box.showModal();
  });
}

// The grandchild is asked once before their own voice is recorded. The server refuses it until they have agreed.
export async function mayRecordMe(state) {
  if (state.kid_consent_at) return true;
  const yes = await sure([
    "Before your own voice is recorded:",
    `On a call, or when you record a message, your voice goes to Sarvam, an AI company in India, to be written down. The app does not keep the sound, except where you talk over ${state.elder_name}.`,
    `When you practise a word, the recording stays in this family for ${state.elder_name} to hear, and is not sent to Sarvam.`,
    "You can take this back at any time under Privacy.",
  ], "I agree", "Not now", "primary");
  if (!yes) return false;
  try { await post(`${base}/consent/mine`, { yes: true }); } catch (error) { notice(error.message); return false; }
  state.kid_consent_at = new Date().toISOString();
  return true;
}

// ---- Sound ----

// Keeps the screen on while somebody is talking, because a phone that locks itself would cut them off. Gives back how to end it.
export function stayAwake() {
  const lock = navigator.wakeLock?.request("screen").catch(() => null);
  return () => lock?.then((l) => l?.release());
}

// One audio element for all the short clips, because a phone keeps trusting an element that was once tapped.
const speaker = h("audio", { id: "speaker" });
document.body.append(speaker);
let playing = null, queue = [];

function next() {
  const url = queue.shift();
  if (!url) return hush();
  speaker.src = url;
  speaker.play().catch((e) => { if (e.name !== "AbortError") { hush(); notice("Could not play that recording."); } });
}
export function hush() {
  queue = [];
  speaker.pause();
  playing?.querySelector("svg").replaceWith(icon("play"));
  playing = null;
}
speaker.addEventListener("ended", next);
speaker.addEventListener("pause", () => { if (!speaker.ended && !queue.length) hush(); });
// Two recordings at once would be a muddle, so starting one stops the other.
document.addEventListener("play", (e) => {
  for (const other of document.querySelectorAll("audio")) if (other !== e.target) other.pause();
}, true);

// A button that plays one recording, or several one after another. Pressing it again stops them.
export function sound(label, urls, cls = "link") {
  const button = h("button", { class: cls, onclick: () => {
    if (playing === button) return hush();
    hush();
    playing = button;
    queue = [urls].flat();
    button.querySelector("svg").replaceWith(icon("stop"));
    next();
  } }, icon("play"), label);
  return button;
}
export const clip = (storyId, start, end) => `${base}/stories/${storyId}/clip?start=${start}&end=${end}`;
export const story = (id) => `${base}/audio/story/${id}`;
