const form = document.querySelector("#downloadForm");
const urlInput = document.querySelector("#url");
const pasteButton = document.querySelector("#pasteButton");
const previewButton = document.querySelector("#previewButton");
const downloadButton = document.querySelector("#downloadButton");
const qualitySelect = document.querySelector("#quality");
const browserSelect = document.querySelector("#browser");
const cookiesText = document.querySelector("#cookiesText");
const cookiesFile = document.querySelector("#cookiesFile");
const cookiesClear = document.querySelector("#cookiesClear");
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
const imagePreview = document.querySelector("#imagePreview");
const imagePreviewImg = document.querySelector("#imagePreviewImg");
const imagePreviewTitle = document.querySelector("#imagePreviewTitle");
const imagePreviewMeta = document.querySelector("#imagePreviewMeta");

let pollTimer = null;
let resolved = null; // { type: "video" | "image", data, url }
let resolveTimer = null;
let resolveRequest = 0;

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

function pastedCookies() {
  return cookiesText.value.trim() ? cookiesText.value : "";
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

function historyPreviewType(item) {
  if (item.preview_type) return item.preview_type;
  const filename = (item.filename || "").toLowerCase();
  if (/\.(jpe?g|png|webp|gif|bmp|tiff?)$/.test(filename)) return "image";
  if (/\.(mp4|m4v|mov|webm)$/.test(filename)) return "video";
  return "";
}

function historyPreviewUrl(item) {
  return item.preview_url || item.thumbnail || item.download_url || "";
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
  if (resolved && resolved.type === "image") {
    downloadButton.textContent = "Download Image";
    return;
  }
  downloadButton.textContent = selectedQuality() === "audio" ? "Download MP3" : "Download MP4";
}

function clearResolved() {
  resolved = null;
  preview.classList.add("hidden");
  thumbnail.removeAttribute("src");
  videoTitle.textContent = "";
  videoMeta.textContent = "";
  imagePreview.classList.add("hidden");
  imagePreviewImg.removeAttribute("src");
  imagePreviewTitle.textContent = "";
  imagePreviewMeta.textContent = "";
  updateDownloadLabel();
}

function renderVideoPreview(video) {
  imagePreview.classList.add("hidden");
  thumbnail.src = video.thumbnail || "";
  thumbnail.hidden = !video.thumbnail;
  videoTitle.textContent = video.title;
  videoMeta.textContent = [video.uploader, formatDuration(video.duration)].filter(Boolean).join(" · ");
  preview.classList.remove("hidden");
}

function renderImagePreview(image) {
  preview.classList.add("hidden");
  imagePreviewImg.src = image.preview_url || image.source_url || "";
  imagePreviewTitle.textContent = image.title || "Image found";
  imagePreviewMeta.textContent = [image.filename, image.content_type].filter(Boolean).join(" · ");
  imagePreview.classList.remove("hidden");
}

function scheduleResolve(delay = 800) {
  clearTimeout(resolveTimer);
  resolveRequest += 1;
  clearResolved();
  const url = urlInput.value.trim();
  if (!/^https?:\/\/\S+\.\S+/i.test(url)) {
    setStatus("Ready");
    return;
  }
  const requestId = resolveRequest;
  resolveTimer = setTimeout(() => {
    findMedia(requestId);
  }, delay);
}

async function findMedia(requestId = ++resolveRequest) {
  const url = urlInput.value.trim();
  if (!url) {
    setStatus("Paste a video or image URL first");
    return null;
  }

  setBusy(true);
  setStatus("Checking link");
  fileLink.classList.add("hidden");

  try {
    const payload = await postJson("/api/resolve", {
      url,
      browser: selectedBrowser(),
      cookies: pastedCookies(),
    });
    if (requestId !== resolveRequest || urlInput.value.trim() !== url) {
      return null;
    }
    if (payload.type === "image") {
      resolved = { type: "image", data: payload.image, url };
      renderImagePreview(payload.image);
      setStatus("Image found", 100);
    } else {
      resolved = { type: "video", data: payload.video, url };
      renderVideoPreview(payload.video);
      setStatus("Video found", 100);
    }
    updateDownloadLabel();
    return resolved;
  } catch (error) {
    if (requestId === resolveRequest) {
      clearResolved();
      setStatus(error.message);
    }
    return null;
  } finally {
    if (requestId === resolveRequest) {
      setBusy(false);
    }
  }
}

async function downloadImage(media) {
  setBusy(true);
  setStatus("Saving image");
  fileLink.classList.add("hidden");

  try {
    const { image } = await postJson("/api/image-download", {
      url: media.url,
      image_url: media.data.source_url,
      title: media.data.title,
      browser: selectedBrowser(),
    });
    fileLink.href = image.download_url;
    fileLink.download = image.filename || "";
    fileLink.textContent = "Open saved image";
    fileLink.classList.remove("hidden");
    setStatus(image.filename ? `Saved: ${image.filename}` : "Saved", 100);
    loadHistory();
  } catch (error) {
    setStatus(error.message);
  } finally {
    setBusy(false);
  }
}

async function startVideoDownload(url) {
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
      cookies: pastedCookies(),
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
}

function renderJob(job) {
  const progress = typeof job.progress === "number" ? Math.max(0, Math.min(100, job.progress)) : null;
  setStatus(job.message || job.status, progress);

  if (job.status === "complete") {
    clearInterval(pollTimer);
    setBusy(false);
    if (job.download_url) {
      fileLink.href = job.download_url;
      fileLink.download = job.filename || "";
      fileLink.textContent = "Save downloaded file";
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

function renderHistory(items) {
  const history = Array.isArray(items) ? items.slice(0, 5) : [];
  historyList.textContent = "";
  historyList.hidden = history.length === 0;
  historyEmpty.hidden = history.length > 0;

  history.forEach((item) => {
    const row = document.createElement("li");
    const previewBox = document.createElement("div");
    const content = document.createElement("div");
    const link = document.createElement("a");
    const meta = document.createElement("span");
    const title = item.title || item.filename || "Downloaded video";
    const details = [item.filename, formatHistoryDate(item.downloaded_at)].filter(Boolean).join(" · ");
    const previewType = historyPreviewType(item);
    const previewUrl = historyPreviewUrl(item);

    previewBox.className = "history-preview";
    content.className = "history-content";

    if (previewType === "video" && previewUrl) {
      const video = document.createElement("video");
      video.src = previewUrl;
      video.muted = true;
      video.playsInline = true;
      video.preload = "metadata";
      video.setAttribute("aria-label", "Video preview");
      previewBox.append(video);
    } else if (previewType === "image" && previewUrl) {
      const image = document.createElement("img");
      image.src = previewUrl;
      image.alt = "";
      image.loading = "lazy";
      image.referrerPolicy = "no-referrer";
      previewBox.append(image);
    } else {
      previewBox.setAttribute("aria-hidden", "true");
    }

    link.href = item.download_url || "#";
    link.textContent = title;
    if (item.filename) {
      link.download = item.filename;
    }
    meta.textContent = details;

    content.append(link, meta);
    row.append(previewBox, content);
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

qualitySelect.addEventListener("change", updateDownloadLabel);

browserSelect.addEventListener("change", () => {
  if (urlInput.value.trim()) {
    scheduleResolve(0);
  }
});

urlInput.addEventListener("input", () => {
  scheduleResolve();
});

pasteButton.addEventListener("click", async () => {
  try {
    urlInput.value = await navigator.clipboard.readText();
    urlInput.focus();
    scheduleResolve(0);
  } catch {
    setStatus("Clipboard access was blocked by the browser");
  }
});

cookiesFile.addEventListener("change", async () => {
  const file = cookiesFile.files[0];
  if (!file) return;
  try {
    cookiesText.value = await file.text();
    setStatus("cookies.txt loaded");
  } catch {
    setStatus("Could not read that cookies file");
  } finally {
    cookiesFile.value = "";
  }
});

cookiesClear.addEventListener("click", () => {
  cookiesText.value = "";
  cookiesFile.value = "";
  setStatus("Cookies cleared");
});

previewButton.addEventListener("click", () => {
  clearTimeout(resolveTimer);
  findMedia();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = urlInput.value.trim();
  if (!url) {
    setStatus("Paste a video or image URL first");
    return;
  }

  clearTimeout(resolveTimer);
  const media = resolved && resolved.url === url ? resolved : await findMedia();
  if (!media) {
    return;
  }
  if (media.type === "image") {
    await downloadImage(media);
  } else {
    await startVideoDownload(url);
  }
});

updateDownloadLabel();
loadHistory();
