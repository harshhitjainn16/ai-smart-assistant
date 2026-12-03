const API_BASE = "http://localhost:8000";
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
const setLoading = (message) => { $("#pageContent").innerHTML = `<div class="empty">${escapeHtml(message)}</div>`; };

function showSidebar(open) {
  $("#sidebar").classList.toggle("open", open);
  $("#sidebarOverlay").classList.toggle("open", open);
}

function metric(icon, label, value, detail) {
  return `<div class="metric"><div class="metric-icon">${icon}</div><div><div class="metric-label">${label}</div><div class="metric-value">${value}</div><div class="metric-detail">${detail}</div></div></div>`;
}

function renderDashboard() {
  const docs = state.analysis ? 1 : 0;
  const attempts = state.attempts.length;
  const average = attempts ? state.attempts.reduce((sum, item) => sum + item.score / item.total, 0) / attempts : 0;
  const max = Math.max(docs, attempts, 1);
  $("#pageContent").innerHTML = `
    <div class="hero"><div><div class="eyebrow">YOUR LEARNING COMMAND CENTER</div><h1>Welcome back, learner</h1><p>Turn study time into measurable progress.</p></div><div class="hero-art">🧠✦</div></div>
    <div class="metric-grid">${metric("📚", "Uploaded documents", docs, "Current session")}${metric("✅", "Quizzes completed", attempts, "Actual attempts")}${metric("⚡", "Average quiz score", `${Math.round(average * 100)}%`, "Across attempts")}</div>
    <div class="chart-grid"><div class="card"><h3>Learning activity</h3><div class="chart"><div class="bar-wrap"><div class="bar" style="height:${Math.max(8, docs / max * 150)}px"></div>Documents<br>${docs}</div><div class="bar-wrap"><div class="bar" style="height:${Math.max(8, attempts / max * 150)}px;background:var(--accent)"></div>Quizzes<br>${attempts}</div></div></div>
    <div class="card"><h3>Quiz performance</h3>${attempts ? state.attempts.map((item, index) => `<p>Attempt ${index + 1}: <strong>${item.score}/${item.total}</strong></p>`).join("") : '<div class="empty">Complete a quiz to see performance.</div>'}</div></div>
    <h2 class="section-title">Quick access</h2><div class="quick-grid">${["📤 Upload material", "📝 Read summary", "🎯 Explore topics", "🧠 Take a quiz"].map(item => `<div class="card quick-card"><span class="hero-art">${item.split(" ")[0]}</span><strong>${escapeHtml(item.substring(2))}</strong><span>Use the sidebar to open this feature.</span></div>`).join("")}</div>`;
}

function renderUpload() {
  $("#pageContent").innerHTML = `<h1>📤 Upload Study Material</h1><p>Upload a TXT, PDF, or DOCX file, or paste your notes.</p><div class="card form-card"><div class="hero-art">📄 + 🧠</div><input id="studyFile" type="file" accept=".txt,.pdf,.docx"><p>Or paste notes</p><textarea id="notesText" placeholder="Paste your study material here..."></textarea><div class="button-row"><button class="button" id="analyzeButton">✨ Analyze study material</button></div><div id="uploadStatus"></div></div>`;
  $("#analyzeButton").addEventListener("click", analyzeMaterial);
}

async function analyzeMaterial() {
  const file = $("#studyFile").files[0];
  const text = $("#notesText").value.trim();
  if (!file && !text) { toast("Upload a file or paste notes first."); return; }
  const form = new FormData();
  if (file) form.append("file", file); else form.append("text", text);
  $("#uploadStatus").innerHTML = '<div class="empty">Reading and analyzing your study material...</div>';
  try {
    const response = await fetch(`${API_BASE}/api/analyze`, { method: "POST", body: form });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "The Python backend could not read this material.");
    state.analysis = data; saveState(); toast("Study material analyzed successfully."); renderPage("summary");
  } catch (error) {
    const message = error instanceof TypeError
      ? "Could not connect to the Python backend on http://localhost:8000. Start it with: python -m uvicorn api:api --host 127.0.0.1 --port 8000"
      : error.message;
    $("#uploadStatus").innerHTML = `<div class="result">${escapeHtml(message)}</div>`;
  }
}

function renderSummary() {
  if (!state.analysis) { $("#pageContent").innerHTML = '<div class="empty">Upload study material first.</div>'; return; }
  const summary = state.analysis.summary;
  $("#pageContent").innerHTML = `<h1>📝 AI Notes Summary</h1><p>${escapeHtml(summary.source_note)}</p><div class="button-row"><button class="button" id="copySummary">📋 Copy summary</button><button class="button secondary" id="downloadSummary">⬇️ Download summary</button></div><div class="summary-block"><h2>A. Chapter Introduction</h2><p>${escapeHtml(summary.chapter_introduction)}</p></div><h2>B. Topic-wise Detailed Explanation</h2>${summary.topics.map(topic => `<details class="summary-block" open><summary><strong>${escapeHtml(topic.title)}</strong></summary><h3>Definition</h3><p>${escapeHtml(topic.definition || "No explicit definition found.")}</p><h3>Detailed explanation</h3>${topic.explanation.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}${topic.process.length ? `<h3>Working or process</h3>${topic.process.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}` : ""}${topic.examples.length ? `<h3>Examples</h3>${topic.examples.map(item => `<p>• ${escapeHtml(item)}</p>`).join("")}` : ""}</details>`).join("")}<div class="summary-block"><h2>C. Important Definitions</h2>${summary.definitions.length ? summary.definitions.map(item => `<p>📌 ${escapeHtml(item)}</p>`).join("") : "<p>No explicit definitions found.</p>"}</div><div class="summary-block"><h2>F. Key Takeaways</h2>${summary.key_takeaways.map(item => `<p>✅ ${escapeHtml(item)}</p>`).join("")}</div>`;
  const full = buildSummaryText(summary);
  $("#copySummary").addEventListener("click", async () => { await navigator.clipboard.writeText(full); toast("Summary copied."); });
  $("#downloadSummary").addEventListener("click", () => downloadText("study-summary.txt", full));
}

function buildSummaryText(summary) {
  return ["AI NOTES SUMMARY", "A. CHAPTER INTRODUCTION", summary.chapter_introduction, "B. TOPICS", ...summary.topics.flatMap(topic => [topic.title, topic.definition, ...topic.explanation]), "C. DEFINITIONS", ...summary.definitions, "F. KEY TAKEAWAYS", ...summary.key_takeaways].join("\n\n");
}
function downloadText(name, content) { const link = document.createElement("a"); link.href = URL.createObjectURL(new Blob([content], {type: "text/plain"})); link.download = name; link.click(); URL.revokeObjectURL(link.href); }

function renderTopics() {
  if (!state.analysis) { $("#pageContent").innerHTML = '<div class="empty">Upload study material first.</div>'; return; }
  const keywords = state.analysis.keywords;
  $("#pageContent").innerHTML = `<h1>🎯 Important Topics</h1><div class="topic-grid">${state.analysis.topics.map((topic, index) => `<div class="topic-card"><small>TOPIC 0${index + 1}</small><h3>${escapeHtml(topic)}</h3><p>Detected from your uploaded material.</p></div>`).join("")}</div><h2 class="section-title">Keyword frequency</h2><div class="card">${keywords.map((keyword, index) => `<div class="keyword"><strong>${escapeHtml(keyword)}</strong><div class="keyword-track"><div class="keyword-fill" style="width:${Math.max(12, 100 - index * 6)}%"></div></div></div>`).join("")}</div>`;
}

function renderQuiz() {
  if (!state.analysis || !state.analysis.quiz.length) { $("#pageContent").innerHTML = '<div class="empty">Upload study material first to generate a quiz.</div>'; return; }
  $("#pageContent").innerHTML = `<h1>🧠 Quiz Generator</h1><p>Attempt the questions generated from your own study material.</p><form id="quizForm" class="card">${state.analysis.quiz.map((item, index) => `<div class="question"><h3>${index + 1}. ${escapeHtml(item.question)}</h3>${item.options.map(option => `<label class="option"><input required type="radio" name="question${index}" value="${escapeHtml(option)}"> ${escapeHtml(option)}</label>`).join("")}</div>`).join("")}<button class="button" type="submit">✅ Submit quiz</button></form><div id="quizResult"></div>`;
  $("#quizForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const answers = state.analysis.quiz.map((_, index) => new FormData(event.target).get(`question${index}`));
    try {
      const response = await fetch(`${API_BASE}/api/quiz/score`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({quiz: state.analysis.quiz, answers})});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "The quiz could not be scored.");
      state.attempts.push(result); saveState();
      $("#quizResult").innerHTML = `<div class="result"><strong>Score: ${result.score}/${result.total}</strong><p>Correct answers are shown in the generated quiz data.</p></div>`;
    } catch (error) {
      const message = error instanceof TypeError
        ? "Could not connect to the Python backend on http://localhost:8000."
        : error.message;
      $("#quizResult").innerHTML = `<div class="result">${escapeHtml(message)}</div>`;
    }
  });
}

function renderPerformance() {
  const attempts = state.attempts;
  $("#pageContent").innerHTML = `<h1>📈 My Performance</h1>${attempts.length ? `<div class="metric-grid">${metric("🔁", "Attempts", attempts.length, "Saved in this browser session")}${metric("🏆", "Best score", `${Math.max(...attempts.map(item => item.score))}/${attempts[0].total}`, "Personal best")}${metric("🎯", "Average", `${Math.round(attempts.reduce((sum, item) => sum + item.score / item.total, 0) / attempts.length * 100)}%`, "Actual quiz results")}</div><div class="card">${attempts.map((item, index) => `<p>Attempt ${index + 1}: <strong>${item.score}/${item.total}</strong></p>`).join("")}</div>` : '<div class="empty">Complete a quiz to see your performance.</div>'}`;
}
function renderAbout() { $("#pageContent").innerHTML = `<h1>ℹ️ About Project</h1><div class="card"><p>This frontend runs with Live Server and sends uploaded study material to the Python FastAPI backend. Summaries, topics, and quizzes are generated from your content with the existing Python processing functions.</p><h2>Objectives</h2><p>Convert study material into revision notes, important topics, practice questions, and measurable performance.</p></div>`; }

function renderPage(page) {
  state.page = page; document.querySelectorAll(".nav-item").forEach(item => item.classList.toggle("active", item.dataset.page === page));
  ({dashboard: renderDashboard, upload: renderUpload, summary: renderSummary, topics: renderTopics, quiz: renderQuiz, performance: renderPerformance, about: renderAbout}[page] || renderDashboard)();
  if (window.innerWidth <= 850) showSidebar(false);
}

document.querySelectorAll(".nav-item").forEach(item => item.addEventListener("click", () => renderPage(item.dataset.page)));
$("#sidebarOpen").addEventListener("click", () => showSidebar(true));
$("#sidebarClose").addEventListener("click", () => showSidebar(false));
$("#sidebarOverlay").addEventListener("click", () => showSidebar(false));
fetch(`${API_BASE}/api/health`).then(response => { if (!response.ok) throw new Error(); $("#connectionStatus").textContent = "Python backend connected"; $("#connectionStatus").style.color = "var(--teal)"; }).catch(() => { $("#connectionStatus").textContent = "Start FastAPI on port 8000"; });
renderPage("dashboard");
