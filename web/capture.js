// Borrower capture flow: welcome, live guided recording, upload, result.
const token = location.pathname.split("/").filter(Boolean).pop();
const $ = (id) => document.getElementById(id);

const T = {
  hi: {
    title: (n) => `नमस्ते ${n}!`,
    sub: (s) => `आपके बैंक को आपके घर का "${s}" चरण देखना है। अब किसी के आने का इंतज़ार नहीं, बस अपने फ़ोन से घर दिखाइए।`,
    step1: "एक आवाज़ आपको हर कदम बताएगी",
    step2: "घर के चारों ओर धीरे धीरे चलिए",
    step3: "वीडियो सीधे आपके बैंक को जाएगा",
    consent: "मैं अपने घर का वीडियो, लोकेशन और आवाज़ अपने बैंक को घर की जाँच के लिए भेजने की अनुमति देता/देती हूँ।",
    start: "शुरू करें",
    upload_instead: "पहले से बना वीडियो भेजें",
    privacy: "आपका वीडियो सिर्फ़ आपके बैंक के लिए है और भारत में सुरक्षित रखा जाता है।",
    mute: "आवाज़ बंद",
    unmute: "आवाज़ चालू",
    finish: "वीडियो भेजें",
    uploading: "वीडियो भेजा जा रहा है",
    manual_title: "वीडियो चुनिए",
    manual_body: "वीडियो में यह कोड कागज़ पर लिखकर दीवार पर दिखाइए, फिर ये हिस्से रिकॉर्ड कीजिए:",
    pick_video: "वीडियो चुनें",
    waiting: "जाँच हो रही है",
    waiting_msg: "इसमें कुछ मिनट लग सकते हैं। आप यह पेज बंद कर सकते हैं, बैंक आपको बताएगा।",
    done: "हो गया!",
    error_title: "कुछ गड़बड़ हुई",
    retry: "फिर से कोशिश करें",
    no_camera: "कैमरा या माइक नहीं खुल पाया। आप पहले से बना वीडियो भेज सकते हैं।",
    too_dark: "बहुत अंधेरा है, रोशनी में जाइए",
    shaky: "फ़ोन थोड़ा स्थिर रखिए",
    views: { code: "कोड", front: "सामने", sides: "साइड", top: "छत", inside_ceiling: "अंदर", landmark: "गेट / सड़क" },
  },
  bn: {
    title: (n) => `নমস্কার ${n}!`,
    sub: (s) => `আপনার ব্যাঙ্ক আপনার বাড়ির "${s}" ধাপটি দেখতে চায়। কারও আসার অপেক্ষা নয়, শুধু ফোনে বাড়িটা দেখান।`,
    step1: "একটি কণ্ঠ আপনাকে প্রতিটি ধাপ বলে দেবে",
    step2: "বাড়ির চারপাশে ধীরে ধীরে হাঁটুন",
    step3: "ভিডিওটি সরাসরি আপনার ব্যাঙ্কে যাবে",
    consent: "আমি বাড়ি যাচাইয়ের জন্য আমার বাড়ির ভিডিও, লোকেশন ও কণ্ঠস্বর আমার ব্যাঙ্ককে পাঠানোর অনুমতি দিচ্ছি।",
    start: "শুরু করুন",
    upload_instead: "আগে তোলা ভিডিও পাঠান",
    privacy: "আপনার ভিডিও শুধু আপনার ব্যাঙ্কের জন্য এবং ভারতে নিরাপদে রাখা হয়।",
    mute: "শব্দ বন্ধ",
    unmute: "শব্দ চালু",
    finish: "ভিডিও পাঠান",
    uploading: "ভিডিও পাঠানো হচ্ছে",
    manual_title: "ভিডিও বেছে নিন",
    manual_body: "এই কোডটি কাগজে লিখে দেওয়ালে ধরে ভিডিওতে দেখান, তারপর এই অংশগুলো রেকর্ড করুন:",
    pick_video: "ভিডিও বেছে নিন",
    waiting: "ভিডিও যাচাই হচ্ছে",
    waiting_msg: "এতে কয়েক মিনিট লাগতে পারে। আপনি পেজটি বন্ধ করতে পারেন, ব্যাঙ্ক আপনাকে জানাবে।",
    done: "হয়ে গেছে!",
    error_title: "কিছু একটা সমস্যা হয়েছে",
    retry: "আবার চেষ্টা করুন",
    no_camera: "ক্যামেরা বা মাইক খোলা গেল না। আপনি আগে তোলা ভিডিও পাঠাতে পারেন।",
    too_dark: "খুব অন্ধকার, আলোর দিকে যান",
    shaky: "ফোনটা একটু স্থির রাখুন",
    views: { code: "কোড", front: "সামনে", sides: "পাশ", top: "ছাদ", inside_ceiling: "ভেতরে", landmark: "গেট / রাস্তা" },
  },
  en: {
    title: (n) => `Hello ${n}!`,
    sub: (s) => `Your lender needs to see the "${s}" stage of your house. No waiting for a visit. Just show it with your phone.`,
    step1: "A voice will guide you step by step",
    step2: "Walk slowly around the house",
    step3: "The video goes straight to your lender",
    consent: "I allow my lender to receive this video, my location and my voice to verify my house.",
    start: "Start",
    upload_instead: "Send a video I already recorded",
    privacy: "Your video is only for your lender and is stored securely in India.",
    mute: "Mute",
    unmute: "Unmute",
    finish: "Send video",
    uploading: "Sending your video",
    manual_title: "Choose your video",
    manual_body: "Write this code on paper and show it against a wall in the video, then record these parts:",
    pick_video: "Choose video",
    waiting: "Checking your video",
    waiting_msg: "This can take a few minutes. You can close this page. Your lender will update you.",
    done: "All done!",
    error_title: "Something went wrong",
    retry: "Try again",
    no_camera: "We could not open the camera or microphone. You can send a video you already recorded.",
    too_dark: "Too dark, move into the light",
    shaky: "Hold the phone a little steadier",
    views: { code: "Code", front: "Front", sides: "Sides", top: "Roof", inside_ceiling: "Inside", landmark: "Gate or road" },
  },
};
let L = T.hi;
let info = null;
let geo = null;

function show(id) {
  document.querySelectorAll(".screen").forEach((s) => (s.hidden = s.id !== id));
}
function fail(msg) {
  $("err-msg").textContent = msg;
  show("s-error");
}
async function api(path, opts = {}) {
  const r = await fetch(`/api/capture/${token}${path}`, {
    headers: { "Content-Type": "application/json" }, ...opts,
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || `Error ${r.status}`);
  return body;
}

function applyText() {
  document.documentElement.lang = info.language;
  document.querySelectorAll("[data-t]").forEach((el) => {
    const v = L[el.dataset.t];
    if (typeof v === "string") el.textContent = v;
  });
  $("w-title").textContent = L.title(info.first_name);
  $("w-sub").textContent = L.sub(info.stage_name);
}

function askLocation() {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(
    (p) => (geo = { lat: p.coords.latitude, lng: p.coords.longitude, accuracy_m: p.coords.accuracy }),
    () => {}, { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 });
}

// ------------------------------------------------------------------ init
async function init() {
  try {
    info = await api("");
  } catch (e) {
    return fail(e.message);
  }
  L = T[info.language] || T.en;
  applyText();
  if (["decided", "reviewed"].includes(info.status)) return showResult(info.borrower_message);
  if (["uploaded", "analyzing"].includes(info.status)) return waitForResult();
  $("consent").addEventListener("change", (e) => ($("btn-start").disabled = !e.target.checked));
  $("btn-start").addEventListener("click", startLive);
  $("btn-file").addEventListener("click", startManual);
  show("s-welcome");
}

// ------------------------------------------------------------------ live capture
const VIEWS = ["code", "front", "sides", "top", "inside_ceiling", "landmark"];
let stream, recorder, chunks = [], ws, micCtx, playCtx, playAt = 0, sources = [], muted = false;
// The guide's audio arrives faster than it plays, so it queues. Captions and ticks wait for the voice:
// a caption shows when its audio starts, a view ticks when the guide has finished saying it.
let lastAudioStart = 0, syncTimers = [];
let frameTimer, clock, t0, mime = "";

async function startLive() {
  $("btn-start").disabled = true;
  askLocation();
  let code;
  try {
    ({ challenge_code: code } = await api("/start", { method: "POST" }));
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (e) {
    if (code) return startManual(code, L.no_camera);
    return fail(e.message);
  }
  $("preview").srcObject = stream;
  $("code-chip").textContent = code;
  $("views").innerHTML = VIEWS.map((v) => `<li data-v="${v}">${L.views[v]}</li>`).join("");
  show("s-live");

  // record the whole walkaround
  mime = ["video/webm;codecs=vp8,opus", "video/webm", "video/mp4"].find((m) => MediaRecorder.isTypeSupported(m)) || "";
  recorder = new MediaRecorder(stream, mime ? { mimeType: mime, videoBitsPerSecond: 2_500_000 } : undefined);
  recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  recorder.start(1000);
  t0 = Date.now();
  clock = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    $("timer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    if (s >= 25) $("btn-finish").disabled = false;
  }, 500);

  $("btn-finish").addEventListener("click", finishLive);
  $("btn-mute").addEventListener("click", () => {
    muted = !muted;
    $("btn-mute").textContent = muted ? L.unmute : L.mute;
    if (muted) stopPlayback();
  });
  await connectGuide();
}

async function connectGuide() {
  // On Firebase Hosting the page and the WebSocket live on different origins (Hosting cannot proxy WebSockets).
  const origin = info.live_ws_origin || location.origin;
  ws = new WebSocket(`${origin.replace(/^http/, "ws")}/api/capture/${token}/live`);
  ws.binaryType = "arraybuffer";

  playCtx = new AudioContext({ sampleRate: 24000 });
  micCtx = new AudioContext();
  await micCtx.audioWorklet.addModule("/static/pcm-worklet.js");
  const src = micCtx.createMediaStreamSource(new MediaStream(stream.getAudioTracks()));
  const node = new AudioWorkletNode(micCtx, "pcm-capture");
  node.port.onmessage = (e) => send(1, new Uint8Array(e.data));
  src.connect(node);

  const canvas = document.createElement("canvas");
  ws.onopen = () => {
    frameTimer = setInterval(() => {
      const v = $("preview");
      if (!v.videoWidth) return;
      canvas.width = 640;
      canvas.height = Math.round((640 * v.videoHeight) / v.videoWidth);
      const ctx2 = canvas.getContext("2d", { willReadFrequently: true });
      ctx2.drawImage(v, 0, 0, canvas.width, canvas.height);
      qualityHint(ctx2, canvas.width, canvas.height);
      canvas.toBlob(async (b) => b && send(2, new Uint8Array(await b.arrayBuffer())), "image/jpeg", 0.6);
    }, 1000);
  };
  ws.onmessage = (e) => {
    if (e.data instanceof ArrayBuffer) {
      const bytes = new Uint8Array(e.data);
      if (bytes[0] === 1) playPcm(bytes.slice(1).buffer);
      return;
    }
    const m = JSON.parse(e.data);
    if (m.type === "caption" && m.who === "guide") atVoice(lastAudioStart, () => setCaption(m.text));
    else if (m.type === "say") speak(m.text, m.lang);
    else if (m.type === "view") atVoice(playAt, () => tick(m.view));
    else if (m.type === "interrupted") stopPlayback();
    else if (m.type === "done") {
      atVoice(playAt, () => {
        $("btn-finish").disabled = false;
        $("btn-finish").classList.add("pulse");
      });
    } else if (m.type === "error") setCaption("⚠ " + m.message);
  };
}

function atVoice(when, fn) {
  // Run fn when the queued voice reaches `when` (AudioContext time), or now if nothing is queued or muted.
  const wait = muted || !playCtx ? 0 : Math.max(0, (when - playCtx.currentTime) * 1000);
  if (wait < 30) return fn();
  syncTimers.push(setTimeout(fn, wait));
}

function send(tag, payload) {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  const out = new Uint8Array(payload.length + 1);
  out[0] = tag;
  out.set(payload, 1);
  ws.send(out);
}

let capTimer;
function setCaption(text) {
  const el = $("caption");
  // Live transcription arrives in pieces, so join pieces that come close together
  if (capTimer && Date.now() - capTimer < 1800) el.textContent += text;
  else el.textContent = text;
  capTimer = Date.now();
}
function tick(view) {
  const li = document.querySelector(`#views li[data-v="${view}"]`);
  if (li) li.classList.add("ok");
  if (navigator.vibrate) navigator.vibrate(60);
}
function playPcm(buf) {
  if (muted) return;
  const pcm = new Int16Array(buf);
  const f = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i++) f[i] = pcm[i] / 0x8000;
  const ab = playCtx.createBuffer(1, f.length, 24000);
  ab.copyToChannel(f, 0);
  const s = playCtx.createBufferSource();
  s.buffer = ab;
  s.connect(playCtx.destination);
  playAt = Math.max(playAt, playCtx.currentTime + 0.03);
  lastAudioStart = playAt;
  s.start(playAt);
  playAt += ab.duration;
  sources.push(s);
  s.onended = () => (sources = sources.filter((x) => x !== s));
}
function stopPlayback() {
  sources.forEach((s) => { try { s.stop(); } catch {} });
  sources = [];
  playAt = 0;
  lastAudioStart = 0;
  speechSynthesis.cancel();
}
function speak(text, lang) {
  // Mock mode only: the phone reads the scripted guide with its own voice
  if (muted || !("speechSynthesis" in window)) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang;
  u.rate = 0.95;
  speechSynthesis.cancel();
  speechSynthesis.speak(u);
}

async function finishLive() {
  $("btn-finish").disabled = true;
  clearInterval(frameTimer);
  clearInterval(clock);
  try { ws && ws.send(JSON.stringify({ type: "stop" })); ws && ws.close(); } catch {}
  stopPlayback();
  const blob = await new Promise((res) => {
    recorder.onstop = () => res(new Blob(chunks, { type: recorder.mimeType || "video/webm" }));
    recorder.stop();
  });
  stream.getTracks().forEach((t) => t.stop());
  micCtx && micCtx.close();
  await upload(blob, (recorder.mimeType || "video/webm").split(";")[0], "live-capture");
}

// ------------------------------------------------------------------ manual upload
async function startManual(code, note) {
  askLocation();
  try {
    const challenge_code = typeof code === "string" ? code : (await api("/start", { method: "POST" })).challenge_code;
    $("manual-code").textContent = challenge_code;
  } catch (e) {
    return fail(e.message);
  }
  if (note) document.querySelector('#s-manual [data-t="manual_body"]').textContent = note + " " + L.manual_body;
  $("manual-views").innerHTML = VIEWS.slice(1).map((v) => `<li>${L.views[v]}</li>`).join("");
  $("btn-pick").onclick = () => $("file").click();
  $("file").onchange = (e) => {
    const f = e.target.files[0];
    if (f) upload(f, f.type || "video/mp4", f.name);
  };
  show("s-manual");
}

// ------------------------------------------------------------------ upload and result
async function upload(blob, type, name) {
  show("s-upload");
  try {
    const target = await api("/upload-target", { method: "POST", body: JSON.stringify({ mime: type, file_name: name }) });
    await new Promise((res, rej) => {
      const x = new XMLHttpRequest();
      x.open(target.method, target.url);
      Object.entries(target.headers || {}).forEach(([k, v]) => x.setRequestHeader(k, v));
      x.upload.onprogress = (e) => {
        if (!e.lengthComputable) return;
        const p = Math.round((e.loaded / e.total) * 100);
        $("upbar").style.width = p + "%";
        $("uppct").textContent = p + "%";
        $("upbar-wrap").setAttribute("aria-valuenow", String(p));
      };
      x.onload = () => (x.status < 300 ? res() : rej(new Error(`Upload failed (${x.status})`)));
      x.onerror = () => rej(new Error("Network error during upload"));
      x.send(blob);
    });
    await api("/complete", { method: "POST", body: JSON.stringify({ geo }) });
    waitForResult();
  } catch (e) {
    fail(e.message);
  }
}

async function waitForResult() {
  $("done-icon").className = "tick wait";
  $("done-icon").textContent = "…";
  $("done-title").textContent = L.waiting;
  $("done-msg").textContent = L.waiting_msg;
  show("s-done");
  for (let i = 0; i < 200; i++) {
    await new Promise((r) => setTimeout(r, 3000));
    try {
      const s = await api("/status");
      if (s.borrower_message) return showResult(s.borrower_message);
      if (s.status === "failed") return showResult(L.waiting_msg);
    } catch {}
  }
}

function showResult(msg) {
  $("done-icon").className = "tick";
  $("done-icon").textContent = "✓";
  $("done-title").textContent = L.done;
  $("done-msg").textContent = msg || L.waiting_msg;
  show("s-done");
}

$("btn-retry")?.addEventListener("click", () => location.reload());
init();

// On device quality check: a cheap brightness and sharpness estimate every second, so the borrower fixes
// a dark or shaky shot before it reaches the lender. Runs entirely in the browser.
let badStreak = 0;
function qualityHint(ctx, w, h) {
  const { data } = ctx.getImageData(0, 0, w, h);
  let sum = 0, edge = 0, n = 0;
  for (let y = 4; y < h - 4; y += 8) {
    for (let x = 4; x < w - 4; x += 8) {
      const i = (y * w + x) * 4;
      const l = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
      const j = (y * w + x + 4) * 4;
      const r = 0.299 * data[j] + 0.587 * data[j + 1] + 0.114 * data[j + 2];
      sum += l; edge += Math.abs(l - r); n++;
    }
  }
  const bright = sum / n, sharp = edge / n;
  const msg = bright < 45 ? L.too_dark : sharp < 2.2 ? L.shaky : "";
  badStreak = msg ? badStreak + 1 : 0;
  const el = $("hint");
  el.textContent = msg;
  el.hidden = !(msg && badStreak >= 2);
}
