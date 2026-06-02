const form = document.querySelector("#downloadForm");
const urlInput = document.querySelector("#url");
const pasteButton = document.querySelector("#pasteButton");
const previewButton = document.querySelector("#previewButton");
const downloadButton = document.querySelector("#downloadButton");
const qualitySelect = document.querySelector("#quality");
const browserSelect = document.querySelector("#browser");
const preview = document.querySelector("#preview");
const thumbnail = document.querySelector("#thumbnail");
const videoTitle = document.querySelector("#videoTitle");
const videoMeta = document.querySelector("#videoMeta");
const statusText = document.querySelector("#statusText");
const progressText = document.querySelector("#progressText");
const meterFill = document.querySelector("#meterFill");
const fileLink = document.querySelector("#fileLink");
const historyList = document.querySelector("#historyList");
const historyEmpty = document.querySelector("#historyEmpty");

let pollTimer = null;

function setStatus(message, progress = null) {
  statusText.textContent = message;
  progressText.textContent = progress === null ? "" : `${progress}%`;
  meterFill.style.width = progress === null ? "0%" : `${progress}%`;
}

function setBusy(isBusy) {
  previewButton.disabled = isBusy;
  downloadButton.disabled = isBusy;
}

function selectedQuality() {
  return qualitySelect.value || "compatible";
}

function selectedMode() {
  return selectedQuality() === "audio" ? "audio" : "video";
}

function selectedBrowser() {
  return browserSelect.value || "none";
}

function formatDuration(seconds) {
  if (!seconds) return "";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60).toString().padStart(2, "0");
  return `${mins}:${secs}`;
}

function formatHistoryDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

async function postJson(path, data) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.error || "Something went wrong.");
  }
  return payload;
}

function updateDownloadLabel() {
  downloadButton.textContent = selectedQuality() === "audio" ? "Download MP3" : "Download MP4";
}

qualitySelect.addEventListener("change", updateDownloadLabel);
updateDownloadLabel();

pasteButton.addEventListener("click", async () => {
  try {
    urlInput.value = await navigator.clipboard.readText();
    urlInput.focus();
  } catch {
    setStatus("Clipboard access was blocked by the browser");
  }
});

function renderHistory(items) {
  const history = Array.isArray(items) ? items.slice(0, 5) : [];
  historyList.textContent = "";
  historyList.hidden = history.length === 0;
  historyEmpty.hidden = history.length > 0;

  history.forEach((item) => {
    const row = document.createElement("li");
    const link = document.createElement("a");
    const meta = document.createElement("span");
    const title = item.title || item.filename || "Downloaded video";
    const details = [item.filename, formatHistoryDate(item.downloaded_at)].filter(Boolean).join(" · ");

    link.href = item.download_url || "#";
    link.textContent = title;
    if (item.filename) {
      link.download = item.filename;
    }
    meta.textContent = details;

    row.append(link, meta);
    historyList.append(row);
  });
}

async function loadHistory() {
  try {
    const response = await fetch("/api/history");
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "Could not load history.");
    }
    renderHistory(payload.history);
  } catch {
    renderHistory([]);
  }
}

previewButton.addEventListener("click", async () => {
  const url = urlInput.value.trim();
  if (!url) {
    setStatus("Paste a video URL first");
    return;
  }

  setBusy(true);
  setStatus("Checking video");
  fileLink.classList.add("hidden");

  try {
    const { video } = await postJson("/api/info", { url, browser: selectedBrowser() });
    preview.classList.remove("hidden");
    thumbnail.src = video.thumbnail || "";
    thumbnail.hidden = !video.thumbnail;
    videoTitle.textContent = video.title;
    videoMeta.textContent = [video.uploader, formatDuration(video.duration)].filter(Boolean).join(" · ");
    setStatus("Video found", 100);
  } catch (error) {
    setStatus(error.message);
    meterFill.style.width = "0%";
  } finally {
    setBusy(false);
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = urlInput.value.trim();
  if (!url) {
    setStatus("Paste a video URL first");
    return;
  }

  clearInterval(pollTimer);
  setBusy(true);
  setStatus("Starting download", 0);
  fileLink.classList.add("hidden");

  try {
    const { job_id: jobId, job } = await postJson("/api/download", {
      url,
      mode: selectedMode(),
      quality: selectedQuality(),
      browser: selectedBrowser(),
    });
    if (job) {
      renderJob(job);
    }
    if (!job || !["complete", "error"].includes(job.status)) {
      pollTimer = setInterval(() => pollJob(jobId), 1000);
      pollJob(jobId);
    }
  } catch (error) {
    setStatus(error.message);
    setBusy(false);
  }
});

function renderJob(job) {
  const progress = typeof job.progress === "number" ? Math.max(0, Math.min(100, job.progress)) : null;
  setStatus(job.message || job.status, progress);

  if (job.status === "complete") {
    clearInterval(pollTimer);
    setBusy(false);
    if (job.download_url) {
      fileLink.href = job.download_url;
      fileLink.download = job.filename || "";
      fileLink.classList.remove("hidden");
    }
    loadHistory();
  }

  if (job.status === "error") {
    clearInterval(pollTimer);
    setBusy(false);
    meterFill.style.width = "0%";
  }
}

async function pollJob(jobId) {
  try {
    const response = await fetch(`/api/jobs/${jobId}`);
    const job = await response.json();
    if (!response.ok) {
      throw new Error(job.error || "Could not read download status.");
    }
    renderJob(job);
  } catch (error) {
    clearInterval(pollTimer);
    setStatus(error.message);
    setBusy(false);
  }
}

loadHistory();
