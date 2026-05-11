const form = document.querySelector("#redactionForm");
const fileInput = document.querySelector("#audioFile");
const fileSummary = document.querySelector("#fileSummary");
const dropzone = document.querySelector("#dropzone");
const submitButton = document.querySelector("#submitButton");
const resultMeta = document.querySelector("#resultMeta");
const progressBar = document.querySelector("#progressBar");
const emptyState = document.querySelector("#emptyState");
const resultContent = document.querySelector("#resultContent");
const errorBox = document.querySelector("#errorBox");
const redactionCount = document.querySelector("#redactionCount");
const processingTime = document.querySelector("#processingTime");
const downloadLink = document.querySelector("#downloadLink");
const reportLink = document.querySelector("#reportLink");
const detectedItems = document.querySelector("#detectedItems");
const timeline = document.querySelector("#timeline");
const transcript = document.querySelector("#transcript");
const sourcePlayer = document.querySelector("#sourcePlayer");
const redactedPlayer = document.querySelector("#redactedPlayer");

let stageTimer = null;
let currentRedactions = [];
let currentReplacement = "beep";
let currentTranscript = "";
let currentPiiFound = [];

const stages = [
  { label: "Uploading", width: 18 },
  { label: "Transcribing", width: 42 },
  { label: "Detecting PII", width: 68 },
  { label: "Redacting audio", width: 86 },
];

function showEmptyState() {
  emptyState.hidden = false;
  resultContent.hidden = true;
  emptyState.style.display = "grid";
  resultContent.style.display = "none";
}

function showResultState() {
  emptyState.hidden = true;
  resultContent.hidden = false;
  emptyState.style.display = "none";
  resultContent.style.display = "block";
}

function showWorkingState() {
  emptyState.hidden = true;
  resultContent.hidden = true;
  emptyState.style.display = "none";
  resultContent.style.display = "none";
}

function updateFileSummary() {
  const file = fileInput.files[0];
  if (!file) {
    fileSummary.textContent = "No file selected";
    return;
  }
  fileSummary.textContent = `${file.name} (${(file.size / 1024 / 1024).toFixed(2)} MB)`;
}

function setBusy(isBusy) {
  submitButton.disabled = isBusy;
  submitButton.textContent = isBusy ? "Redacting..." : "Redact Audio";
  if (stageTimer) {
    clearInterval(stageTimer);
    stageTimer = null;
  }

  if (!isBusy) {
    progressBar.style.width = "0%";
    resultMeta.textContent = "Waiting";
    return;
  }

  let stageIndex = 0;
  resultMeta.textContent = stages[stageIndex].label;
  progressBar.style.width = `${stages[stageIndex].width}%`;
  stageTimer = setInterval(() => {
    stageIndex = Math.min(stageIndex + 1, stages.length - 1);
    resultMeta.textContent = stages[stageIndex].label;
    progressBar.style.width = `${stages[stageIndex].width}%`;
  }, 1800);
}

function showError(message) {
  if (stageTimer) {
    clearInterval(stageTimer);
    stageTimer = null;
  }
  errorBox.hidden = false;
  errorBox.textContent = message;
  showWorkingState();
  progressBar.style.width = "100%";
  resultMeta.textContent = "Error";
}

function renderResult(data) {
  if (stageTimer) {
    clearInterval(stageTimer);
    stageTimer = null;
  }

  errorBox.hidden = true;
  showResultState();
  progressBar.style.width = "100%";
  resultMeta.textContent = "Complete";
  redactionCount.textContent = data.redaction_count;
  processingTime.textContent = `${data.processing_time}s`;
  downloadLink.href = data.download_url;
  reportLink.href = data.report_url;
  sourcePlayer.src = data.source_url;
  redactedPlayer.src = data.download_url;
  currentRedactions = (data.redactions || []).map((item) => ({ ...item }));
  currentTranscript = data.transcript || currentTranscript || "";
  currentPiiFound = data.pii_found || currentPiiFound || [];
  detectedItems.innerHTML = "";

  renderDetectedItems(data.pii_found || [], data.redactions || []);
  renderTimeline();

  transcript.innerHTML = highlightTranscript(currentTranscript || "", currentPiiFound || []);
}

function renderDetectedItems(piiFound, redactions) {
  detectedItems.innerHTML = "";
  const cueItems = (redactions || [])
    .filter((item) => item.kind.includes("_cue"))
    .map((item) => ({ kind: item.kind, text: item.text }));
  const visibleItems = [...piiFound, ...cueItems];

  if (visibleItems.length === 0) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.textContent = "No sensitive patterns found";
    detectedItems.appendChild(chip);
  } else {
    visibleItems.forEach((item) => {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = `${item.kind}: ${item.text}`;
      detectedItems.appendChild(chip);
    });
  }
}

function renderTimeline() {
  timeline.innerHTML = "";

  if (currentRedactions.length === 0) {
    const row = document.createElement("div");
    row.className = "timeline-row empty";
    row.innerHTML = "<strong>No audio ranges redacted</strong><span>No timestamped sensitive speech was found.</span>";
    timeline.appendChild(row);
  } else {
    currentRedactions.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "timeline-row";
      row.innerHTML = `
        <strong>${formatTime(item.start)} - ${formatTime(item.end)}</strong>
        <span>${escapeHtml(item.kind)}: ${escapeHtml(item.text)}</span>
      `;
      timeline.appendChild(row);
    });
  }
  redactionCount.textContent = currentRedactions.length;
}

function formatTime(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const minutes = Math.floor(total / 60).toString().padStart(2, "0");
  const secs = (total % 60).toFixed(1).padStart(4, "0");
  return `${minutes}:${secs}`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function highlightTranscript(text, matches) {
  if (!text) {
    return "No transcript returned.";
  }

  const sorted = [...matches].sort((a, b) => a.start_char - b.start_char);
  let cursor = 0;
  let html = "";

  sorted.forEach((match) => {
    if (match.start_char < cursor) {
      return;
    }
    html += escapeHtml(text.slice(cursor, match.start_char));
    html += `<mark title="${escapeHtml(match.kind)}">${escapeHtml(text.slice(match.start_char, match.end_char))}</mark>`;
    cursor = match.end_char;
  });

  html += escapeHtml(text.slice(cursor));
  return html;
}

fileInput.addEventListener("change", updateFileSummary);

["dragenter", "dragover"].forEach((eventName) => {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.add("dragging");
  });
});

["dragleave", "drop"].forEach((eventName) => {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragging");
  });
});

dropzone.addEventListener("drop", (event) => {
  if (event.dataTransfer.files.length > 0) {
    fileInput.files = event.dataTransfer.files;
    updateFileSummary();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = fileInput.files[0];
  if (!file) {
    showError("Choose an audio file first.");
    return;
  }

  const body = new FormData(form);
  currentReplacement = body.get("replacement") || "beep";
  setBusy(true);
  showWorkingState();
  errorBox.hidden = true;

  try {
    const response = await fetch("/api/redact", {
      method: "POST",
      body,
    });

    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "Redaction failed.");
    }

    renderResult(data);
  } catch (error) {
    showError(error.message);
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Redact Audio";
  }
});

showEmptyState();
