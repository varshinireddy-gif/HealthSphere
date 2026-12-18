const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];

const API_BASE = (window.CARECONNECT_API_BASE || "").replace(/\/+$/, "");
const apiUrl = (path) => `${API_BASE}${path}`;

let currentSessionId = localStorage.getItem("cc_session_id") || `SES-${Math.random().toString(36).slice(2, 10).toUpperCase()}`;
let currentPatientId = localStorage.getItem("cc_patient_id") || "";
localStorage.setItem("cc_session_id", currentSessionId);

let cachedDashboard = { summary: {}, recent_analyses: [], alerts: [], patients: [], services: {}, storage_mode: "unknown" };
let cachedHistory = { messages: [], analyses: [], patients: [] };
let latestHealth = null;
let toastTimer;

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2800);
}

function icons() {
  if (window.lucide) lucide.createIcons();
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));
}

function formatDate(iso) {
  if (!iso) return "Just now";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

function initialsOf(name) {
  const parts = String(name || "PT").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "PT";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function applyActivePatientUI(patient) {
  if (!patient || !patient.patient_id) return;
  currentPatientId = patient.patient_id;
  localStorage.setItem("cc_patient_id", currentPatientId);

  const name = patient.full_name || "Registered Patient";
  const init = initialsOf(name);
  $("#profileName").textContent = name;
  $("#profileSub").textContent = patient.patient_id;
  $("#profileAvatar").textContent = init;
  $("#topAvatar").textContent = init;
  $("#welcomePatientName").textContent = `${name.split(" ")[0]}.`;
  $("#activePatientBadge").textContent = `Active Patient ID: ${patient.patient_id}`;

  if ($("#patientName") && !$("#patientName").value) $("#patientName").value = name !== "Anonymous Patient" ? name : "";
  if ($("#patientAge") && !$("#patientAge").value && patient.age && patient.age !== "Not specified") $("#patientAge").value = patient.age;
  if ($("#patientGender") && patient.gender && patient.gender !== "Not specified") $("#patientGender").value = patient.gender;
  if ($("#patientContact") && !$("#patientContact").value && patient.contact && patient.contact !== "Not provided") $("#patientContact").value = patient.contact;
  if ($("#patientConditions") && !$("#patientConditions").value && patient.known_conditions && patient.known_conditions !== "None reported") {
    $("#patientConditions").value = patient.known_conditions;
  }
}

function getPatientFormPayload() {
  return {
    patient_id: currentPatientId || undefined,
    full_name: ($("#patientName")?.value || "").trim() || "Guest Patient",
    age: ($("#patientAge")?.value || "").trim(),
    gender: $("#patientGender")?.value || "Not specified",
    contact: ($("#patientContact")?.value || "").trim(),
    known_conditions: ($("#patientConditions")?.value || "").trim(),
  };
}

async function apiFetch(path, options = {}) {
  const res = await fetch(apiUrl(path), {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function go(page) {
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${page}`));
  $$(".nav-link").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  const active = $(`.nav-link[data-page="${page}"]`);
  $("#breadcrumbCurrent").textContent = active
    ? active.textContent.replace(/Live|Demo/gi, "").trim()
    : ({
        overview: "Overview",
        triage: "Symptom triage",
        assistant: "AI assistant",
        records: "Patient records",
        doctors: "Care team",
        alerts: "Emergency alerts",
      }[page] || "Overview");
  $("#sidebar").classList.remove("open");

  if (page === "overview") refreshAllData();
  if (page === "records") loadHistoryData();
  if (page === "doctors") refreshAllData();
  if (page === "alerts") refreshAllData();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

$$("[data-page]").forEach((b) => b.addEventListener("click", () => go(b.dataset.page)));
$$("[data-go]").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));
$("#mobileMenu").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
$("#topAlert").addEventListener("click", () => go("alerts"));
$("#profileButton").addEventListener("click", () => {
  go("triage");
  toast(currentPatientId ? `Active patient: ${currentPatientId}` : "Register patient details in Module 01.");
});

async function checkHealth() {
  const dot = $("#backendStatusDot");
  const text = $("#backendStatusText");
  const chatDot = $("#chatOnlineDot");
  const chatStatus = $("#chatStatusText");
  try {
    const health = await apiFetch("/api/health");
    latestHealth = health;
    const isDynamo = health.dynamodb_verified === true;
    const isSns = health.sns_verified === true;

    dot.className = isDynamo ? "" : "status-dot-fallback";
    text.textContent = isDynamo ? "AWS DYNAMODB CONNECTED" : "BACKEND CONNECTED (LOCAL FALLBACK)";

    if (chatDot && chatStatus) {
      chatDot.className = "online-dot";
      chatStatus.textContent = health.bedrock_configured
        ? `Connected • Amazon Bedrock + ${isDynamo ? "DynamoDB" : "Local Store"}`
        : `Connected • NLP Triage + ${isDynamo ? "DynamoDB" : "Local Store"}`;
    }

    $("#sidebarHealthNote").textContent = isDynamo
      ? `Connected to DynamoDB (${health.aws_region}). SNS: ${isSns ? "Verified" : "Not configured"}.`
      : "Backend online in local fallback mode. Configure AWS IAM/DynamoDB/SNS to enable cloud persistence.";

    $("#overviewStorageLabel").textContent = isDynamo ? "AWS DYNAMODB ACTIVE" : "LOCAL FALLBACK MODE";
    $("#recordsStorageNotice").textContent = isDynamo
      ? `Connected to Amazon DynamoDB (${health.aws_region}): HealthSphere_Patients, HealthSphere_SymptomAnalyses, HealthSphere_EmergencyAlerts, HealthSphere_ConversationHistory.`
      : "Backend is currently running in local in-memory fallback mode (DynamoDB tables not yet verified).";

    $("#snsStatusNotice").textContent = isSns
      ? `AWS SNS emergency topic is verified and active in ${health.aws_region}. Triggering an alert publishes directly to subscribed staff emails.`
      : `AWS SNS is not verified yet (${health.sns_error || "SNS_TOPIC_ARN or AWS IAM credentials missing"}). Alerts still save to the backend alert log.`;

    $("#overviewServiceSummary").textContent =
      `Backend: Healthy | Storage: ${isDynamo ? "Amazon DynamoDB (Verified)" : "In-Memory Fallback"} | ` +
      `AWS SNS: ${isSns ? "Verified" : "Not configured"} | Bedrock AI: ${health.bedrock_configured ? "Configured" : "NLP Fallback"}.`;
  } catch (err) {
    dot.className = "status-dot-offline";
    text.textContent = "BACKEND OFFLINE";
    if (chatDot && chatStatus) {
      chatDot.className = "online-dot status-dot-offline";
      chatStatus.textContent = "Backend unreachable — start Flask app.py";
    }
    $("#sidebarHealthNote").textContent = "Could not reach backend API. Verify Flask server & CORS/proxy config.";
  }
}

async function refreshAllData() {
  try {
    const data = await apiFetch("/api/dashboard");
    cachedDashboard = data;
    renderOverview(data);
    renderDoctorDashboard(data);
    renderAlerts(data.alerts || []);
  } catch (err) {
    console.warn("Dashboard load error:", err.message);
  }
}

async function loadHistoryData() {
  try {
    const data = await apiFetch("/api/history");
    cachedHistory = data;
    renderRecords(data);
  } catch (err) {
    console.warn("History load error:", err.message);
  }
}

function renderOverview(data) {
  const summary = data.summary || {};
  $("#triageCount").textContent = String(summary.total_assessments || 0).padStart(2, "0");
  $("#recordCount").textContent = String(summary.total_patients || 0).padStart(2, "0");
  $("#alertCount").textContent = String(summary.total_alerts || 0).padStart(2, "0");

  const analyses = (data.recent_analyses || []).map((x) => ({
    kind: `Triage (${x.severity || "Low"}) • ${x.patient_name || "Patient"}`,
    detail: (x.identified_symptoms || []).join(", ") || x.raw_message,
    date: formatDate(x.timestamp),
    ts: x.timestamp || "",
    tag: x.severity || "Low",
  }));

  const alerts = (data.alerts || []).map((a) => ({
    kind: `Emergency alert (${a.alert_id})`,
    detail: `${a.patient_name || "Patient"} — ${(a.symptoms || []).join(", ") || a.summary}`,
    date: formatDate(a.timestamp),
    ts: a.timestamp || "",
    tag: "Critical",
  }));

  const combined = [...analyses, ...alerts].sort((a, b) => b.ts.localeCompare(a.ts)).slice(0, 5);

  $("#recentActivity").innerHTML = combined.length
    ? combined
        .map(
          (a) => `
          <div class="record-row">
            <b>${escapeHtml(a.kind)}<small>${escapeHtml(a.date)}</small></b>
            <span>${escapeHtml(a.detail)}</span>
            <span class="sev-pill sev-${escapeHtml(a.tag)}">${escapeHtml(a.tag)}</span>
          </div>`
        )
        .join("")
    : `<div class="empty-state"><span><i data-lucide="clipboard-list"></i></span><b>No activity yet</b><p>Register a patient or submit a symptom check to see live activity here.</p></div>`;
  icons();
}

function renderRecords(data) {
  const patients = data.patients || [];
  const analyses = data.analyses || [];
  const modeLabel = data.storage_mode === "dynamodb" ? "Amazon DynamoDB" : "Local Fallback";

  $("#recordSubtitle").textContent = `${patients.length} registered patient${patients.length === 1 ? "" : "s"} & ${analyses.length} triage record${analyses.length === 1 ? "" : "s"} (${modeLabel}).`;

  const rows = [
    ...analyses.map((r) => ({
      title: `${r.patient_name || "Patient"} (${r.patient_id || "—"})`,
      sub: `${formatDate(r.timestamp)} • ${r.ai_source || "Triage"}`,
      detail: `${(r.identified_symptoms || []).join(", ") || r.raw_message}${r.recommended_action ? ` — ${r.recommended_action}` : ""}`,
      badge: r.severity || "Low",
      ts: r.timestamp || "",
    })),
    ...patients.map((p) => ({
      title: `Registered: ${p.full_name} (${p.patient_id})`,
      sub: `${formatDate(p.updated_at)} • Age ${p.age}, ${p.gender}`,
      detail: `Contact: ${p.contact} | Conditions: ${p.known_conditions}`,
      badge: "Low",
      ts: p.updated_at || "",
    })),
  ].sort((a, b) => b.ts.localeCompare(a.ts));

  $("#recordsTable").innerHTML = rows.length
    ? rows
        .map(
          (row) => `
          <div class="record-row">
            <b>${escapeHtml(row.title)}<small>${escapeHtml(row.sub)}</small></b>
            <span>${escapeHtml(row.detail)}</span>
            <span class="sev-pill sev-${escapeHtml(row.badge)}">${escapeHtml(row.badge)}</span>
          </div>`
        )
        .join("")
    : `<div class="empty-state"><span><i data-lucide="folder-open"></i></span><b>No records found</b><p>Registered patients and symptom triage entries will appear here.</p></div>`;
  icons();
}

function renderDoctorDashboard(data) {
  const analyses = data.recent_analyses || [];
  const patients = data.patients || [];
  const alerts = data.alerts || [];
  const query = ($("#doctorSearch")?.value || "").trim().toLowerCase();
  const sevFilter = $("#doctorSeverityFilter")?.value || "ALL";

  const alertMap = new Map();
  alerts.forEach((al) => {
    if (al.analysis_id) alertMap.set(al.analysis_id, al);
  });

  const filtered = analyses.filter((item) => {
    if (sevFilter !== "ALL" && item.severity !== sevFilter) return false;
    if (!query) return true;
    const text = [item.patient_name, item.patient_id, item.raw_message, ...(item.identified_symptoms || [])]
      .join(" ")
      .toLowerCase();
    return text.includes(query);
  });

  const modeLabel = data.storage_mode === "dynamodb" ? "Amazon DynamoDB" : "Local Fallback";
  $("#doctorDashboardSubtitle").textContent = `${patients.length} patients • ${analyses.length} triage records • ${data.summary?.unacknowledged_alerts || 0} unacknowledged alerts (${modeLabel}).`;

  const container = $("#doctorRecordsList");
  if (!filtered.length && !patients.length) {
    container.innerHTML = `<div class="empty-state"><span><i data-lucide="stethoscope"></i></span><b>No patient records yet</b><p>Submit a patient registration or symptom triage to view records in the doctor dashboard.</p></div>`;
    icons();
    return;
  }

  const analysisRowsHtml = filtered
    .map((item) => {
      const linkedAlert = alertMap.get(item.analysis_id);
      const ackBtn =
        linkedAlert && !linkedAlert.acknowledged
          ? `<button class="button button-danger button-small" type="button" data-ack-id="${escapeHtml(linkedAlert.alert_id)}">Acknowledge</button>`
          : linkedAlert && linkedAlert.acknowledged
          ? `<span class="tag">Alert Acked</span>`
          : "";
      return `
        <div class="record-row">
          <b>${escapeHtml(item.patient_name || "Patient")} (${escapeHtml(item.patient_id || "—")})<small>${escapeHtml(formatDate(item.timestamp))}</small></b>
          <span>
            <strong>${escapeHtml((item.identified_symptoms || []).join(", ") || item.raw_message)}</strong>
            <small>${escapeHtml(item.recommended_action || "")}</small>
          </span>
          <div class="record-actions">
            <span class="sev-pill sev-${escapeHtml(item.severity || "Low")}">${escapeHtml(item.severity || "Low")}</span>
            ${ackBtn}
          </div>
        </div>
      `;
    })
    .join("");

  const patientOnlyRows =
    !filtered.length && patients.length
      ? patients
          .map(
            (p) => `
          <div class="record-row">
            <b>${escapeHtml(p.full_name)} (${escapeHtml(p.patient_id)})<small>Age ${escapeHtml(p.age)} • ${escapeHtml(p.gender)}</small></b>
            <span>Contact: ${escapeHtml(p.contact)} | Known conditions: ${escapeHtml(p.known_conditions)}</span>
            <span class="tag">Registered</span>
          </div>`
          )
          .join("")
      : "";

  container.innerHTML = analysisRowsHtml || patientOnlyRows;
  $$("[data-ack-id]", container).forEach((btn) =>
    btn.addEventListener("click", () => acknowledgeAlert(btn.getAttribute("data-ack-id")))
  );
  icons();
}

function renderAlerts(alerts) {
  const listEl = $("#alertsList");
  listEl.innerHTML = alerts.length
    ? alerts
        .map(
          (a) => `
          <div class="record-row">
            <b>${escapeHtml(a.alert_id)} • ${escapeHtml(a.patient_name || "Patient")}<small>${escapeHtml(formatDate(a.timestamp))}</small></b>
            <span>
              ${escapeHtml((a.symptoms || []).join(", ") || a.summary)}
              <small>AWS SNS: <strong>${escapeHtml(a.sns_status)}</strong> | SMTP Email: <strong>${escapeHtml(a.email_status)}</strong></small>
            </span>
            <div class="record-actions">
              ${
                a.acknowledged
                  ? `<span class="tag">Acknowledged</span>`
                  : `<button class="button button-primary button-small" type="button" data-alert-ack="${escapeHtml(a.alert_id)}">Acknowledge</button>`
              }
            </div>
          </div>`
        )
        .join("")
    : `<div class="empty-state"><span><i data-lucide="bell"></i></span><b>No alerts recorded</b><p>Critical triage assessments and manual alerts appear here.</p></div>`;

  $$("[data-alert-ack]", listEl).forEach((btn) =>
    btn.addEventListener("click", () => acknowledgeAlert(btn.getAttribute("data-alert-ack")))
  );
  icons();
}

async function acknowledgeAlert(alertId) {
  if (!alertId) return;
  try {
    await apiFetch(`/api/alerts/${encodeURIComponent(alertId)}/acknowledge`, { method: "POST" });
    toast(`Alert ${alertId} acknowledged.`);
    await refreshAllData();
  } catch (err) {
    toast(err.message);
  }
}

// 1. Patient Registration Form -> POST /api/patients
$("#patientRegistrationForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("#registerPatientBtn");
  const resultEl = $("#patientResult");
  btn.disabled = true;

  try {
    const data = await apiFetch("/api/patients", {
      method: "POST",
      body: JSON.stringify(getPatientFormPayload()),
    });
    applyActivePatientUI(data.patient);
    const dbLabel = data.storage_mode === "dynamodb" ? "Amazon DynamoDB (HealthSphere_Patients)" : "Local Fallback Store";
    resultEl.className = "result-box";
    resultEl.innerHTML = `<strong>Patient registered (${escapeHtml(data.patient.patient_id)}):</strong> ${escapeHtml(data.patient.full_name)} saved to <strong>${escapeHtml(dbLabel)}</strong>.`;
    resultEl.classList.remove("hidden");
    toast("Patient profile saved.");
    await refreshAllData();
  } catch (err) {
    resultEl.className = "result-box result-critical";
    resultEl.textContent = `Could not register patient: ${err.message}`;
    resultEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
  }
});

// 2. Symptom Triage Form -> POST /api/chat
$("#triageForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const symptoms = $$('input[type="checkbox"]:checked', $("#symptomChoices")).map((x) => x.value);
  const duration = $("#duration").value;
  const notes = $("#triageNotes").value.trim();
  const result = $("#triageResult");
  const btn = $("#triageSubmitBtn");

  if (!symptoms.length && !notes) {
    result.className = "result-box result-medium";
    result.textContent = "Please select at least one symptom or describe your symptoms in the notes.";
    result.classList.remove("hidden");
    return;
  }

  const parts = [];
  if (symptoms.length) parts.push(`Symptoms: ${symptoms.join(", ")}.`);
  if (duration) parts.push(`Duration: ${duration}.`);
  if (notes) parts.push(`Notes: ${notes}`);
  const combinedMessage = parts.join(" ");

  btn.disabled = true;
  try {
    const data = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        session_id: currentSessionId,
        patient_id: currentPatientId || undefined,
        patient_info: getPatientFormPayload(),
        message: combinedMessage,
      }),
    });

    if (data.patient) applyActivePatientUI(data.patient);
    const a = data.analysis;
    const sev = a.severity || "Low";
    const sevClass = sev === "Critical" ? "result-critical" : sev === "High" ? "result-high" : sev === "Medium" ? "result-medium" : "";
    const guidanceHtml = (a.health_guidance || []).map((g) => `<li>${escapeHtml(g)}</li>`).join("");
    const alertNote = data.alert
      ? `<p style="margin:8px 0 0;"><strong>Emergency Alert (${escapeHtml(data.alert.alert_id)}):</strong> AWS SNS: <strong>${escapeHtml(data.alert.sns_status)}</strong> | SMTP: <strong>${escapeHtml(data.alert.email_status)}</strong></p>`
      : "";

    result.className = `result-box ${sevClass}`;
    result.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
        <span class="sev-pill sev-${escapeHtml(sev)}">Severity: ${escapeHtml(sev)} (${escapeHtml(a.confidence_score)}%)</span>
        <span class="tag">${escapeHtml(a.ai_source)} • ${escapeHtml(data.storage_mode === "dynamodb" ? "DynamoDB" : "Local Store")}</span>
      </div>
      <p style="margin:4px 0;">${escapeHtml(a.triage_summary)}</p>
      ${guidanceHtml ? `<ul class="guidance-list">${guidanceHtml}</ul>` : ""}
      <p style="margin:8px 0 0;"><strong>Recommended action:</strong> ${escapeHtml(a.recommended_action)}</p>
      ${alertNote}
    `;
    result.classList.remove("hidden");

    addMessage(combinedMessage, "You");
    addBotAnalysisMessage(a, data.alert);
    $("#triageForm").reset();
    toast(`Triage saved (${sev}).`);
    await refreshAllData();
  } catch (err) {
    result.className = "result-box result-critical";
    result.textContent = `Triage request failed: ${err.message}`;
    result.classList.remove("hidden");
  } finally {
    btn.disabled = false;
  }
});

// 3. AI Chatbot -> POST /api/chat
function addMessage(text, who, metaText = "Just now") {
  const wrap = document.createElement("div");
  wrap.className = `message ${who === "You" ? "user-message" : "bot-message"}`;
  const avatar = document.createElement("span");
  avatar.className = "message-avatar";
  avatar.innerHTML = who === "You" ? "<i data-lucide='user-round'></i>" : "<i data-lucide='sparkles'></i>";
  const content = document.createElement("div");
  const b = document.createElement("b");
  b.textContent = who;
  const p = document.createElement("p");
  p.textContent = text;
  const small = document.createElement("small");
  small.textContent = metaText;
  content.append(b, p, small);
  wrap.append(avatar, content);
  $("#chatMessages").append(wrap);
  icons();
  $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
}

function addBotAnalysisMessage(analysis, alertObj) {
  const wrap = document.createElement("div");
  wrap.className = "message bot-message";
  const sev = analysis.severity || "Low";
  const guidance = (analysis.health_guidance || []).map((g) => `<li>${escapeHtml(g)}</li>`).join("");
  const alertLine = alertObj
    ? `<p style="color:#b82c36;font-weight:700;">Emergency Alert ${escapeHtml(alertObj.alert_id)} triggered • AWS SNS: ${escapeHtml(alertObj.sns_status)}</p>`
    : "";

  wrap.innerHTML = `
    <span class="message-avatar"><i data-lucide="sparkles"></i></span>
    <div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
        <b>CareConnect AI</b>
        <span class="sev-pill sev-${escapeHtml(sev)}">${escapeHtml(sev)}</span>
      </div>
      <p>${escapeHtml(analysis.triage_summary)}</p>
      ${guidance ? `<ul class="guidance-list">${guidance}</ul>` : ""}
      <p><strong>Next step:</strong> ${escapeHtml(analysis.recommended_action)}</p>
      ${alertLine}
      <small>${escapeHtml(analysis.ai_source || "Triage Engine")} • ${escapeHtml(formatDate(analysis.timestamp))}</small>
    </div>
  `;
  $("#chatMessages").append(wrap);
  icons();
  $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
}

async function sendChat(text) {
  const q = text.trim();
  if (!q) return;
  addMessage(q, "You");

  try {
    const data = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        session_id: currentSessionId,
        patient_id: currentPatientId || undefined,
        patient_info: getPatientFormPayload(),
        message: q,
      }),
    });
    if (data.patient) applyActivePatientUI(data.patient);
    addBotAnalysisMessage(data.analysis, data.alert);
    if (data.alert_triggered) {
      toast("Critical symptoms detected — emergency alert logged!");
    }
    await refreshAllData();
  } catch (err) {
    addMessage(`Backend error: ${err.message}. Check that app.py is running.`, "CareConnect", "Connection error");
  }
}

$("#chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const val = $("#chatInput").value;
  $("#chatInput").value = "";
  sendChat(val);
});

$$("[data-prompt]").forEach((b) => b.addEventListener("click", () => sendChat(b.dataset.prompt)));

// 4. Emergency Alert Form -> POST /api/alerts (DynamoDB + AWS SNS)
$("#alertForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const message = $("#alertMessage").value.trim();
  const resultEl = $("#alertResult");
  const btn = $("#alertSubmitBtn");

  if (!message) {
    resultEl.className = "result-box result-medium";
    resultEl.textContent = "Please enter an emergency alert message.";
    resultEl.classList.remove("hidden");
    return;
  }

  btn.disabled = true;
  try {
    const data = await apiFetch("/api/alerts", {
      method: "POST",
      body: JSON.stringify({
        session_id: currentSessionId,
        patient_id: currentPatientId || undefined,
        patient_info: getPatientFormPayload(),
        message,
      }),
    });

    if (data.patient) applyActivePatientUI(data.patient);
    const al = data.alert;
    $("#alertMessage").value = "";
    resultEl.className = "result-box result-critical";
    resultEl.innerHTML = `
      <strong>Alert ${escapeHtml(al.alert_id)} recorded</strong> (${escapeHtml(data.storage_mode === "dynamodb" ? "Amazon DynamoDB" : "Local Fallback")}).<br />
      AWS SNS Status: <strong>${escapeHtml(al.sns_status)}</strong>${al.sns_message_id ? ` (MessageId: ${escapeHtml(al.sns_message_id)})` : ""} |
      SMTP Status: <strong>${escapeHtml(al.email_status)}</strong>
    `;
    resultEl.classList.remove("hidden");
    toast("Emergency alert processed.");
    await refreshAllData();
  } catch (err) {
    resultEl.className = "result-box result-critical";
    resultEl.textContent = `Could not send alert: ${err.message}`;
    resultEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
  }
});

// 5. Records, Doctor Dashboard Filters, and Refresh Buttons
$("#refreshRecords").addEventListener("click", async () => {
  await loadHistoryData();
  toast("Records refreshed.");
});

$("#clearRecords").addEventListener("click", async () => {
  if (!confirm("Clear local test records? (DynamoDB cloud records are protected and will not be deleted.)")) return;
  try {
    const res = await apiFetch("/api/records/clear", { method: "POST" });
    if (res.cleared) {
      currentPatientId = "";
      localStorage.removeItem("cc_patient_id");
      $("#activePatientBadge").textContent = "Active Patient ID: Not registered yet";
    }
    toast(res.message);
    await loadHistoryData();
    await refreshAllData();
  } catch (err) {
    toast(err.message);
  }
});

$("#refreshDoctorDashboard").addEventListener("click", async () => {
  await refreshAllData();
  toast("Doctor dashboard updated.");
});
$("#doctorSearch").addEventListener("input", () => renderDoctorDashboard(cachedDashboard));
$("#doctorSeverityFilter").addEventListener("change", () => renderDoctorDashboard(cachedDashboard));
$("#refreshAlerts").addEventListener("click", async () => {
  await refreshAllData();
  toast("Alert log updated.");
});

async function restoreInitialState() {
  await checkHealth();
  if (currentPatientId) {
    try {
      const patData = await apiFetch(`/api/patients/${encodeURIComponent(currentPatientId)}`);
      if (patData.patient) applyActivePatientUI(patData.patient);
    } catch {
      currentPatientId = "";
      localStorage.removeItem("cc_patient_id");
    }
  }
  try {
    const hist = await apiFetch(`/api/history/${encodeURIComponent(currentSessionId)}`);
    if (hist.messages && hist.messages.length) {
      hist.messages.forEach((m) => {
        if (m.sender === "patient") {
          addMessage(m.message, "You", formatDate(m.timestamp));
        } else if (m.sender === "assistant") {
          const meta = m.metadata || {};
          addBotAnalysisMessage(
            {
              severity: m.severity || "Low",
              triage_summary: m.message,
              health_guidance: meta.health_guidance || [],
              recommended_action: meta.recommended_action || "Consult a healthcare provider if needed.",
              ai_source: m.ai_source || "Triage Engine",
              timestamp: m.timestamp,
            },
            null
          );
        }
      });
    }
  } catch {
    // Backend may be offline at initial page open
  }
  await refreshAllData();
}

restoreInitialState();
icons();
