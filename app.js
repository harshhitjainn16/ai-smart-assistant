const DEFAULT_API_BASE = "http://127.0.0.1:8000";
let apiBase = window.location.protocol.startsWith("http") && window.location.port === "8000"
  ? window.location.origin
  : DEFAULT_API_BASE;

const state = {
  analysis: JSON.parse(sessionStorage.getItem("studyAnalysis") || "null"),
  attempts: JSON.parse(sessionStorage.getItem("studyAttempts") || "[]"),
  page: "dashboard",
};

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
}[char]));
const saveState = () => {
  sessionStorage.setItem("studyAnalysis", JSON.stringify(state.analysis));
  sessionStorage.setItem("studyAttempts", JSON.stringify(state.attempts));
};
const toast = (message) => {
  const element = $("#toast"); element.textContent = message; element.classList.add("show");
  setTimeout(() => element.classList.remove("show"), 2600);
};

function setConnectionStatus(connected) {
  const statusEl = $("#connectionStatus");
  if (!statusEl) return;
  if (connected) {
    statusEl.textContent = "Python backend connected";
    statusEl.style.color = "var(--teal)";
  } else {
    statusEl.textContent = "Start FastAPI on port 8000";
    statusEl.style.color = "#64748B";
  }
}

async function resolveApiBase() {
  const candidates = [];
  if (window.location.protocol.startsWith("http")) {
    candidates.push(window.location.origin);
  }
  if (!candidates.includes(DEFAULT_API_BASE)) candidates.push(DEFAULT_API_BASE);
  if (!candidates.includes("http://localhost:8000")) candidates.push("http://localhost:8000");

  for (const candidate of candidates) {
    try {
      const response = await fetch(`${candidate}/api/health`);
      if (response.ok) {
        apiBase = candidate;
        setConnectionStatus(true);
        return true;
      }
    } catch {
      // Try next candidate
    }
  }
  setConnectionStatus(false);
  return false;
}

function showSidebar(open) {
  $("#sidebar").classList.toggle("open", open);
  $("#sidebarOverlay").classList.toggle("open", open);
}

function metric(icon, label, value, detail) {
  return `<div class="metric"><div class="metric-icon">${icon}</div><div><div class="metric-label">${escapeHtml(label)}</div><div class="metric-value">${escapeHtml(value)}</div><div class="metric-detail">${escapeHtml(detail)}</div></div></div>`;
}

function renderDashboard() {
  const docs = state.analysis ? 1 : 0;
  const attempts = state.attempts.length;
  const average = attempts ? state.attempts.reduce((sum, item) => sum + item.score / Math.max(item.total, 1), 0) / attempts : 0;
  const max = Math.max(docs, attempts, 1);
  const quickLinks = [
    { icon: "📤", title: "Upload material", page: "upload", desc: "Add a TXT, PDF, DOCX, or paste notes." },
    { icon: "📝", title: "Read summary", page: "summary", desc: "Review structured revision notes." },
    { icon: "🎯", title: "Explore topics", page: "topics", desc: "See key topics and keyword frequency." },
    { icon: "🧠", title: "Take a quiz", page: "quiz", desc: "Practice MCQs and track your score." },
  ];
  $("#pageContent").innerHTML = `
    <div class="hero"><div><div class="eyebrow">YOUR LEARNING COMMAND CENTER</div><h1>Welcome back, learner</h1><p>Turn study time into measurable progress.</p></div><div class="hero-art">🧠✦</div></div>
    <div class="metric-grid">${metric("📚", "Uploaded documents", docs, "Current session")}${metric("✅", "Quizzes completed", attempts, "Actual attempts")}${metric("⚡", "Average quiz score", `${Math.round(average * 100)}%`, "Across attempts")}</div>
    <div class="chart-grid"><div class="card"><h3>Learning activity</h3><div class="chart"><div class="bar-wrap"><div class="bar" style="height:${Math.max(8, docs / max * 150)}px"></div>Documents<br>${docs}</div><div class="bar-wrap"><div class="bar" style="height:${Math.max(8, attempts / max * 150)}px;background:var(--accent)"></div>Quizzes<br>${attempts}</div></div></div>
    <div class="card"><h3>Quiz performance</h3>${attempts ? state.attempts.map((item, index) => `<p>Attempt ${index + 1}: <strong>${item.score}/${item.total}</strong> (${Math.round((item.score / Math.max(item.total, 1)) * 100)}%)</p>`).join("") : '<div class="empty">Complete a quiz to see performance.</div>'}</div></div>
    <h2 class="section-title">Quick access</h2><div class="quick-grid">${quickLinks.map(item => `<button type="button" class="card quick-card" data-nav="${item.page}"><span class="quick-icon">${item.icon}</span><strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.desc)}</span></button>`).join("")}</div>`;
  document.querySelectorAll(".quick-card[data-nav]").forEach((card) => {
    card.addEventListener("click", () => renderPage(card.dataset.nav));
  });
}

function renderUpload() {
  $("#pageContent").innerHTML = `<h1>📤 Upload Study Material</h1><p>Upload a TXT, MD, PDF, DOCX, or DOC file, or paste your notes.</p><div class="card form-card"><div class="upload-art">📄 + 🧠</div><input id="studyFile" type="file" accept=".txt,.md,.pdf,.docx,.doc"><p>Or paste notes</p><textarea id="notesText" placeholder="Paste your study material here..."></textarea><div class="button-row"><button class="button" id="analyzeButton">✨ Analyze study material</button></div><div id="uploadStatus"></div></div>`;
  $("#studyFile").addEventListener("change", () => {
    const file = $("#studyFile").files[0];
    if (file) {
      $("#uploadStatus").innerHTML = `<div class="result">📎 Selected: <strong>${escapeHtml(file.name)}</strong> (${(file.size / 1024).toFixed(1)} KB). Click <strong>Analyze study material</strong> to generate your study guide.</div>`;
    }
  });
  $("#analyzeButton").addEventListener("click", analyzeMaterial);
}

async function analyzeMaterial() {
  const file = $("#studyFile").files[0];
  const text = $("#notesText").value.trim();
  if (!file && !text) { toast("Upload a file or paste notes first."); return; }
  const button = $("#analyzeButton");
  const form = new FormData();
  if (file) form.append("file", file); else form.append("text", text);
  button.disabled = true;
  button.textContent = "⏳ Analyzing...";
  $("#uploadStatus").innerHTML = '<div class="empty">Reading and analyzing your study material...</div>';
  try {
    const response = await fetch(`${apiBase}/api/analyze`, { method: "POST", body: form });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "The Python backend could not read this material.");
    setConnectionStatus(true);
    state.analysis = data; saveState(); toast("Study material analyzed successfully."); renderPage("summary");
  } catch (error) {
    if (error instanceof TypeError) setConnectionStatus(false);
    const message = error instanceof TypeError
      ? "Could not connect to the Python backend on http://127.0.0.1:8000. Start it with: python -m uvicorn api:api --host 127.0.0.1 --port 8000"
      : error.message;
    $("#uploadStatus").innerHTML = `<div class="result error">${escapeHtml(message)}</div>`;
  } finally {
    if ($("#analyzeButton")) {
      $("#analyzeButton").disabled = false;
      $("#analyzeButton").textContent = "✨ Analyze study material";
    }
  }
}

function renderSummary() {
  if (!state.analysis) { $("#pageContent").innerHTML = '<div class="empty">Upload study material first.</div>'; return; }
  const summary = state.analysis.summary;
  const comparisons = summary.comparisons || [];
  const formulas = summary.formulas || [];
  $("#pageContent").innerHTML = `<h1>📝 AI Notes Summary</h1><p>${escapeHtml(summary.source_note)}</p><div class="button-row"><button class="button" id="copySummary">📋 Copy summary</button><button class="button secondary" id="downloadSummary">⬇️ Download summary</button></div><div class="summary-block"><h2>A. Chapter Introduction</h2><p>${escapeHtml(summary.chapter_introduction)}</p></div><h2>B. Topic-wise Detailed Explanation</h2>${summary.topics.map(topic => `<details class="summary-block" open><summary><strong>${escapeHtml(topic.title)}</strong></summary><h3>Definition</h3><p>${escapeHtml(topic.definition || "No explicit definition found.")}</p><h3>Detailed explanation</h3>${topic.explanation.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}${topic.process?.length ? `<h3>Working or process</h3>${topic.process.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}` : ""}${topic.examples?.length ? `<h3>Examples</h3>${topic.examples.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}` : ""}${topic.applications?.length ? `<h3>Applications</h3>${topic.applications.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}` : ""}</details>`).join("")}<div class="summary-block"><h2>C. Important Definitions</h2>${summary.definitions.length ? summary.definitions.map(item => `<p>📌 ${escapeHtml(item)}</p>`).join("") : "<p>No explicit definitions found.</p>"}</div><div class="summary-block"><h2>D. Comparison Evidence</h2>${comparisons.length ? comparisons.map(item => `<p>⚖️ ${escapeHtml(item)}</p>`).join("") : "<p>No explicit comparison statements found.</p>"}</div><div class="summary-block"><h2>E. Formulas and Examples</h2>${formulas.length ? formulas.map(item => `<p><code>${escapeHtml(item)}</code></p>`).join("") : "<p>No formulas or calculation statements found.</p>"}</div><div class="summary-block"><h2>F. Key Takeaways</h2>${summary.key_takeaways.map(item => `<p>✅ ${escapeHtml(item)}</p>`).join("")}</div>`;
  const full = buildSummaryText(summary);
  $("#copySummary").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(full);
      toast("Summary copied.");
    } catch {
      toast("Clipboard access blocked. Use Download summary instead.");
    }
  });
  $("#downloadSummary").addEventListener("click", () => downloadText("study-summary.txt", full));
}

function buildSummaryText(summary) {
  return [
    "AI NOTES SUMMARY",
    "A. CHAPTER INTRODUCTION",
    summary.chapter_introduction,
    "B. TOPICS",
    ...summary.topics.flatMap(topic => [
      topic.title,
      topic.definition ? `Definition: ${topic.definition}` : "",
      ...topic.explanation,
      ...(topic.process || []),
      ...(topic.examples || []),
      ...(topic.applications || []),
    ].filter(Boolean)),
    "C. DEFINITIONS",
    ...(summary.definitions.length ? summary.definitions : ["None found."]),
    "D. COMPARISONS",
    ...(summary.comparisons?.length ? summary.comparisons : ["None found."]),
    "E. FORMULAS AND EXAMPLES",
    ...(summary.formulas?.length ? summary.formulas : ["None found."]),
    "F. KEY TAKEAWAYS",
    ...summary.key_takeaways,
  ].join("\n\n");
}
function downloadText(name, content) { const link = document.createElement("a"); link.href = URL.createObjectURL(new Blob([content], {type: "text/plain"})); link.download = name; link.click(); URL.revokeObjectURL(link.href); }

function renderTopics() {
  if (!state.analysis) { $("#pageContent").innerHTML = '<div class="empty">Upload study material first.</div>'; return; }
  const topics = state.analysis.topics || [];
  const keywords = state.analysis.keywords || [];
  $("#pageContent").innerHTML = `<h1>🎯 Important Topics</h1>${topics.length ? `<div class="topic-grid">${topics.map((topic, index) => `<div class="topic-card"><small>TOPIC ${String(index + 1).padStart(2, "0")}</small><h3>${escapeHtml(topic)}</h3><p>Detected from your uploaded material.</p></div>`).join("")}</div>` : '<div class="empty">No distinct topics were detected.</div>'}<h2 class="section-title">Keyword frequency</h2><div class="card">${keywords.length ? keywords.map((keyword, index) => `<div class="keyword"><strong>${escapeHtml(keyword)}</strong><div class="keyword-track"><div class="keyword-fill" style="width:${Math.max(12, 100 - index * 6)}%"></div></div></div>`).join("") : '<p>No keywords found.</p>'}</div>`;
}

function renderQuiz() {
  if (!state.analysis || !state.analysis.quiz.length) { $("#pageContent").innerHTML = '<div class="empty">Upload study material first to generate a quiz.</div>'; return; }
  $("#pageContent").innerHTML = `<h1>🧠 Quiz Generator</h1><p>Attempt the questions generated from your own study material.</p><form id="quizForm" class="card">${state.analysis.quiz.map((item, index) => `<div class="question"><h3>${index + 1}. ${escapeHtml(item.question)}</h3>${item.options.map(option => `<label class="option"><input required type="radio" name="question${index}" value="${escapeHtml(option)}"> ${escapeHtml(option)}</label>`).join("")}</div>`).join("")}<button class="button" type="submit">✅ Submit quiz</button></form><div id="quizResult"></div>`;
  $("#quizForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const formData = new FormData(event.target);
    const answers = state.analysis.quiz.map((_, index) => formData.get(`question${index}`));
    try {
      const response = await fetch(`${apiBase}/api/quiz/score`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({quiz: state.analysis.quiz, answers})});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "The quiz could not be scored.");
      setConnectionStatus(true);
      state.attempts.push({ score: result.score, total: result.total, answers: result.answers });
      saveState();
      const reviewItems = (result.results || state.analysis.quiz.map((q, idx) => ({
        question: q.question,
        selected: answers[idx],
        correct_answer: q.answer,
        is_correct: answers[idx] === q.answer,
      }))).map((item, idx) => `
        <div class="review-item ${item.is_correct ? "correct" : "wrong"}">
          <strong>${item.is_correct ? "✅" : "❌"} Question ${idx + 1}:</strong>
          <span>Correct answer: <strong>${escapeHtml(item.correct_answer)}</strong></span>
          <span> | Your answer: ${escapeHtml(item.selected)}</span>
        </div>
      `).join("");
      const pct = Math.round((result.score / Math.max(result.total, 1)) * 100);
      $("#quizResult").innerHTML = `<div class="result"><strong>Score: ${result.score}/${result.total} (${pct}%)</strong><div class="review-list">${reviewItems}</div></div>`;
    } catch (error) {
      if (error instanceof TypeError) setConnectionStatus(false);
      const message = error instanceof TypeError
        ? "Could not connect to the Python backend on http://127.0.0.1:8000."
        : error.message;
      $("#quizResult").innerHTML = `<div class="result error">${escapeHtml(message)}</div>`;
    }
  });
}

function renderPerformance() {
  const attempts = state.attempts;
  const best = attempts.length
    ? attempts.reduce((bestItem, item) => ((item.score / Math.max(item.total, 1)) >= (bestItem.score / Math.max(bestItem.total, 1)) ? item : bestItem), attempts[0])
    : null;
  $("#pageContent").innerHTML = `<h1>📈 My Performance</h1>${attempts.length ? `<div class="metric-grid">${metric("🔁", "Attempts", attempts.length, "Saved in this browser session")}${metric("🏆", "Best score", `${best.score}/${best.total}`, "Personal best")}${metric("🎯", "Average", `${Math.round(attempts.reduce((sum, item) => sum + item.score / Math.max(item.total, 1), 0) / attempts.length * 100)}%`, "Actual quiz results")}</div><div class="card">${attempts.map((item, index) => `<p>Attempt ${index + 1}: <strong>${item.score}/${item.total}</strong> (${Math.round((item.score / Math.max(item.total, 1)) * 100)}%)</p>`).join("")}</div>` : '<div class="empty">Complete a quiz to see your performance.</div>'}`;
}


function renderPage(page) {
  state.page = page; document.querySelectorAll(".nav-item").forEach(item => item.classList.toggle("active", item.dataset.page === page));
  ({dashboard: renderDashboard, upload: renderUpload, summary: renderSummary, topics: renderTopics, quiz: renderQuiz, performance: renderPerformance,}[page] || renderDashboard)();
  if (window.innerWidth <= 850) showSidebar(false);
}

document.querySelectorAll(".nav-item").forEach(item => item.addEventListener("click", () => renderPage(item.dataset.page)));
$("#sidebarOpen").addEventListener("click", () => showSidebar(true));
$("#sidebarClose").addEventListener("click", () => showSidebar(false));
$("#sidebarOverlay").addEventListener("click", () => showSidebar(false));
resolveApiBase();
renderPage("dashboard");
