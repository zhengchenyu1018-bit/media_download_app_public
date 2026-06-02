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
const runtimeNote = document.querySelector("#runtimeNote");
const publerButton = document.querySelector("#publerButton");
const publerStatus = document.querySelector("#publerStatus");

const PUBLER_URL = "https://publer.com/tools/youtube-video-downloader";
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "::1"];

let pollTimer = null;
let isHostedRuntime = !LOCAL_HOSTS.includes(window.location.hostname);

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

function applyHostedMode() {
  isHostedRuntime = true;
  qualitySelect.value = "compatible";
  qualitySelect.disabled = true;
  updateDownloadLabel();
  browserSelect.value = "none";
  browserSelect.disabled = true;
  previewButton.classList.add("hidden");
  runtimeNote.textContent = "iPhone hosted mode supports public Compatible MP4. If YouTube blocks Vercel, use the Publer fallback page.";
}

async function loadRuntime() {
  if (isHostedRuntime) {
    applyHostedMode();
  }

  try {
    const response = await fetch("/api/runtime");
    const runtime = await response.json();
    if (runtime.is_vercel) {
      applyHostedMode();
    }
  } catch {
    if (!isHostedRuntime) {
      runtimeNote.textContent = "";
    }
  }
}

loadRuntime();

async function copyUrlToClipboard(url) {
  if (!url) return false;
  try {
    await navigator.clipboard.writeText(url);
    return true;
  } catch {
    return false;
  }
}

pasteButton.addEventListener("click", async () => {
  try {
    urlInput.value = await navigator.clipboard.readText();
    urlInput.focus();
  } catch {
    setStatus("Clipboard access was blocked by the browser");
  }
});

publerButton.addEventListener("click", async () => {
  const url = urlInput.value.trim();
  const publerWindow = window.open(PUBLER_URL, "_blank", "noopener");
  const copied = await copyUrlToClipboard(url);

  if (!url) {
    publerStatus.textContent = "Publer opened.";
  } else if (copied) {
    publerStatus.textContent = "URL copied. Paste it into Publer.";
  } else if (!publerWindow) {
    publerStatus.textContent = "Open Publer below, then paste the URL manually.";
  } else {
    publerStatus.textContent = "Publer opened. Copy the URL manually if needed.";
  }
});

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

  if (isHostedRuntime) {
    const directUrl = `/api/direct-download?url=${encodeURIComponent(url)}&quality=compatible`;
    const opened = window.open(directUrl, "_blank", "noopener");
    if (!opened) {
      window.location.href = directUrl;
    }
    setStatus("Opening mobile download", 100);
    setBusy(false);
    return;
  }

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
      fileLink.textContent = "Open downloaded file";
      fileLink.classList.remove("hidden");
    }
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
