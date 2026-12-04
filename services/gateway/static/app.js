let authToken = "";
let currentUser = null;
let mediaRecorder = null;
let recordedChunks = [];

const userSelect = document.getElementById("userSelect");
const langSelect = document.getElementById("langSelect");
const userBanner = document.getElementById("userBanner");
const micBtn = document.getElementById("micBtn");
const micLabel = document.getElementById("micLabel");
const askForm = document.getElementById("askForm");
const questionInput = document.getElementById("questionInput");
const imageInput = document.getElementById("imageInput");
const imageName = document.getElementById("imageName");
const ttsToggle = document.getElementById("ttsToggle");
const sendBtn = document.getElementById("sendBtn");
const conversation = document.getElementById("conversation");

async function init() {
  const res = await fetch("/api/auth/demo-users");
  const data = await res.json();
  userSelect.innerHTML = "";

  const fGroup = document.createElement("optgroup");
  fGroup.label = "Farmers";
  data.farmers.forEach(f => {
    const opt = document.createElement("option");
    opt.value = f.farmer_id;
    opt.textContent = `${f.farmer_id} · ${f.name} (${f.district}, ${f.preferred_language})`;
    fGroup.appendChild(opt);
  });
  userSelect.appendChild(fGroup);

  const sGroup = document.createElement("optgroup");
  sGroup.label = "Staff (Officers / Experts / Admin)";
  data.staff.forEach(s => {
    const opt = document.createElement("option");
    opt.value = s.staff_id;
    opt.textContent = `${s.staff_id} · ${s.name} [${s.role}]`;
    sGroup.appendChild(opt);
  });
  userSelect.appendChild(sGroup);

  await loginAs("F0001");
}

async function loginAs(userId) {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId }),
  });
  const data = await res.json();
  authToken = data.access_token;
  currentUser = data.user;
  userBanner.textContent = `Logged in as ${currentUser.name} (${currentUser.user_id}) · Role: ${currentUser.role} · District: ${currentUser.district || "ALL"} · Language: ${currentUser.preferred_language}`;
  refreshConsole();
}

userSelect.addEventListener("change", () => loginAs(userSelect.value));

imageInput.addEventListener("change", () => {
  imageName.textContent = imageInput.files[0] ? imageInput.files[0].name : "";
});

document.querySelectorAll(".pill").forEach(btn => {
  btn.addEventListener("click", () => {
    questionInput.value = btn.dataset.q;
    askForm.dispatchEvent(new Event("submit"));
  });
});

document.querySelectorAll(".tab").forEach(tab => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
    document.querySelectorAll(".panel").forEach(p => p.classList.remove("active"));
    tab.classList.add("active");
    document.getElementById(`tab-${tab.dataset.tab}`).classList.add("active");
    if (tab.dataset.tab === "console") refreshConsole();
    if (tab.dataset.tab === "quality") refreshQualityAndDocs();
  });
});

askForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = questionInput.value.trim();
  const imgFile = imageInput.files[0];
  if (!q && !imgFile) return;

  sendBtn.disabled = true;
  try {
    const fd = new FormData();
    fd.append("question", q);
    if (langSelect.value) fd.append("language", langSelect.value);
    fd.append("want_tts", ttsToggle.checked ? "true" : "false");
    if (imgFile) fd.append("image", imgFile);

    const res = await fetch("/api/ask/multimodal", {
      method: "POST",
      headers: { Authorization: `Bearer ${authToken}` },
      body: fd,
    });
    const data = await res.json();
    renderExchange(q || "[Leaf photo]", data);
    questionInput.value = "";
    imageInput.value = "";
    imageName.textContent = "";
  } finally {
    sendBtn.disabled = false;
  }
});

micBtn.addEventListener("click", async () => {
  if (mediaRecorder && mediaRecorder.state === "recording") {
    mediaRecorder.stop();
    micBtn.classList.remove("recording");
    micLabel.textContent = "Processing...";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordedChunks = [];
    mediaRecorder = new MediaRecorder(stream);
    mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) recordedChunks.push(e.data); };
    mediaRecorder.onstop = async () => {
      stream.getTracks().forEach(t => t.stop());
      const blob = new Blob(recordedChunks, { type: "audio/webm" });
      const fd = new FormData();
      fd.append("audio", blob, "voice.webm");
      if (langSelect.value) fd.append("language", langSelect.value);
      fd.append("want_tts", ttsToggle.checked ? "true" : "false");
      if (imageInput.files[0]) fd.append("image", imageInput.files[0]);

      try {
        const res = await fetch("/api/ask/multimodal", {
          method: "POST",
          headers: { Authorization: `Bearer ${authToken}` },
          body: fd,
        });
        const data = await res.json();
        renderExchange(data.transcript || "[Voice question]", data);
      } finally {
        micLabel.textContent = "Tap to Speak";
      }
    };
    mediaRecorder.start();
    micBtn.classList.add("recording");
    micLabel.textContent = "Listening... Tap to Stop";
  } catch (err) {
    alert("Microphone access denied or unavailable: " + err.message);
  }
});

function renderExchange(question, data) {
  const card = document.createElement("div");
  card.className = "msg-card";

  const beh = data.behaviour || "answer";
  const badgeClass =
    beh.includes("block") || beh === "refuse" ? "danger" :
    beh.includes("escalate") || beh.includes("caveat") || beh === "ask_retake" ? "warn" : "";

  const sourcesHtml = (data.sources || []).map(s => `<span class="badge">${s}</span>`).join(" ");
  const agentsHtml = (data.agents_invoked || []).join(" → ");

  card.innerHTML = `
    <div class="msg-q">🗣️ ${escapeHtml(question)}</div>
    <div class="msg-a">${escapeHtml(data.answer || data.detail || "No response")}</div>
    <div class="meta-row">
      <span class="badge ${badgeClass}">${beh}</span>
      <span>Lang: ${data.language || "-"}</span>
      <span>Agents: ${agentsHtml}</span>
      <span>Est. Cost: $${data.estimated_cost_usd ?? 0}</span>
      ${sourcesHtml}
    </div>
  `;

  if (data.audio_base64) {
    const audioDiv = document.createElement("div");
    audioDiv.className = "audio-row";
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.src = "data:audio/wav;base64," + data.audio_base64;
    audioDiv.appendChild(audio);
    card.appendChild(audioDiv);
    audio.play().catch(() => {});
  }

  conversation.prepend(card);
}

async function refreshConsole() {
  if (!authToken) return;
  const tRes = await fetch("/api/escalations", { headers: { Authorization: `Bearer ${authToken}` } });
  const tData = await tRes.json();
  const ticketsBox = document.getElementById("ticketsList");
  ticketsBox.innerHTML = (tData.tickets || []).length
    ? tData.tickets.map(t => `<div class="list-item"><strong>${t.ticket_id}</strong> [${t.domain}] → <b>${t.assigned_staff_id || "Staff"}</b><br/>${escapeHtml(t.question || "")}<br/><small>${escapeHtml(t.reason || "")}</small></div>`).join("")
    : "<p>No escalated tickets visible for your role.</p>";

  const fRes = await fetch("/api/farmers", { headers: { Authorization: `Bearer ${authToken}` } });
  const farmersBox = document.getElementById("farmersList");
  if (!fRes.ok) {
    const err = await fRes.json();
    farmersBox.innerHTML = `<p style="color:#b42318">Access restricted: ${escapeHtml(err.detail)}</p>`;
  } else {
    const fData = await fRes.json();
    farmersBox.innerHTML = (fData.farmers || []).map(f => `<div class="list-item"><b>${f.farmer_id}</b> · ${escapeHtml(f.name)} (${f.district}, ${f.land_acres} ac, ${f.crops})</div>`).join("");
  }
}

async function refreshQualityAndDocs() {
  const [dRes, dqRes] = await Promise.all([
    fetch("/api/knowledge/documents"),
    fetch("/api/data/quality-report"),
  ]);
  const dData = await dRes.json();
  const dqData = await dqRes.json();
  document.getElementById("docsList").innerHTML = (dData.documents || []).map(d =>
    `<div class="list-item"><b>${d.filename}</b> (${d.language}, v${d.version}) · ${d.is_current ? "✅ Current" : "⚠️ Superseded"} ${d.ocr_used ? "· 🔍 OCR" : ""}</div>`
  ).join("");
  document.getElementById("dqList").innerHTML = (dqData.findings || []).map(f =>
    `<div class="list-item"><b>[${f.id}] ${f.table}</b> (${f.severity})<br/>${escapeHtml(f.issue)}<br/><small>Fix: ${escapeHtml(f.handling)}</small></div>`
  ).join("");
}

document.getElementById("refreshTicketsBtn").addEventListener("click", refreshConsole);
document.getElementById("refreshFarmersBtn").addEventListener("click", refreshConsole);

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

init();
