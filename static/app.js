const uploadForm = document.getElementById("uploadForm");
const pdfInput = document.getElementById("pdfInput");
const imageGrid = document.getElementById("imageGrid");
const statusEl = document.getElementById("status");
const uploadMetaEl = document.getElementById("uploadMeta");
const sessionLabel = document.getElementById("sessionLabel");
const extractionLog = document.getElementById("extractionLog");
const processIndicator = document.getElementById("processIndicator");
const processText = document.getElementById("processText");
const imagePreviewModal = document.getElementById("imagePreviewModal");
const previewCloseButton = document.getElementById("previewCloseButton");
const previewImage = document.getElementById("previewImage");
const previewMeta = document.getElementById("previewMeta");
const uploadButton = uploadForm.querySelector("button");
const stopButton = document.getElementById("stopButton");

let sessionId = null;
let activeTasks = 0;
let processTimer = null;
let processStartedAt = 0;
let currentImages = [];
let imageById = new Map();
let descriptionNodeById = new Map();
let scoreNodeById = new Map();
let lastLogSignature = "";
let currentJobId = null;
let currentUploadController = null;
let currentDescribeController = null;
let currentPollController = null;
const MAX_VISIBLE_LOG_LINES = 300;

const formatBytes = (bytes) => {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  const decimals = value >= 10 || index === 0 ? 0 : 1;
  return `${value.toFixed(decimals)} ${units[index]}`;
};

const updateUploadMeta = (uploadData = null) => {
  if (!uploadMetaEl) return;
  if (!uploadData) {
    uploadMetaEl.textContent = "No PDF uploaded yet.";
    return;
  }
  const sizeLabel = formatBytes(uploadData.pdf_size_bytes || 0);
  uploadMetaEl.textContent =
    `Uploaded PDF size: ${sizeLabel} | Adaptive DPI profile: ${uploadData.dpi_profile} ` +
    `(image=${uploadData.image_dpi}, fallback=${uploadData.fallback_dpi})`;
};

const openImagePreview = (image) => {
  if (!imagePreviewModal || !previewImage || !previewMeta) return;
  previewImage.src = image.data_url;
  previewMeta.textContent = `Page ${image.page}${image.rendered ? " (rendered page)" : ""} - full resolution`;
  imagePreviewModal.classList.remove("hidden");
};

const closeImagePreview = () => {
  if (!imagePreviewModal || !previewImage) return;
  imagePreviewModal.classList.add("hidden");
  previewImage.src = "";
};

const renderImages = (images = []) => {
  currentImages = images.map((image) => ({ ...image }));
  imageById = new Map();
  descriptionNodeById = new Map();
  scoreNodeById = new Map();

  const table = document.createElement("table");
  table.className = "image-table";
  const thead = document.createElement("thead");
  const headerRow = document.createElement("tr");
  ["Image ID", "Image", "Image Description", "judge_score"].forEach((label) => {
    const th = document.createElement("th");
    th.textContent = label;
    headerRow.appendChild(th);
  });
  thead.appendChild(headerRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");

  currentImages.forEach((image) => {
    imageById.set(image.id, image);

    const row = document.createElement("tr");

    const img = document.createElement("img");
    img.src = image.data_url;
    img.alt = `Page ${image.page}`;
    img.loading = "lazy";
    img.decoding = "async";
    img.className = "table-thumb";
    img.title = "Click to view full resolution";
    img.addEventListener("click", () => openImagePreview(image));

    const page = document.createElement("div");
    page.className = "meta";
    page.textContent = `Page ${image.page}${image.rendered ? " (rendered page)" : ""}`;

    const description = document.createElement("div");
    description.className = "image-description";
    description.textContent = image.description || "Description unavailable.";
    descriptionNodeById.set(image.id, description);

    const score = document.createElement("div");
    score.className = "image-score";
    score.textContent = image.judge_score ?? "null";
    scoreNodeById.set(image.id, score);

    const idCell = document.createElement("td");
    idCell.textContent = image.id;
    const imageCell = document.createElement("td");
    imageCell.appendChild(img);
    const descriptionCell = document.createElement("td");
    descriptionCell.appendChild(page);
    descriptionCell.appendChild(description);
    const scoreCell = document.createElement("td");
    scoreCell.appendChild(score);

    row.appendChild(idCell);
    row.appendChild(imageCell);
    row.appendChild(descriptionCell);
    row.appendChild(scoreCell);
    tbody.appendChild(row);
  });

  table.appendChild(tbody);
  imageGrid.replaceChildren(table);
};

const applyDescriptionUpdates = (updates = []) => {
  if (!updates.length || !currentImages.length) return false;
  let changed = false;

  updates.forEach((entry) => {
    if (!entry || !entry.id) return;
    const image = imageById.get(entry.id);
    if (!image) return;

    const hasDescription = Object.prototype.hasOwnProperty.call(entry, "description");
    const hasScore = Object.prototype.hasOwnProperty.call(entry, "judge_score");

    if (hasDescription) {
      const nextDescription = entry.description ?? null;
      if (image.description !== nextDescription) {
        changed = true;
        image.description = nextDescription;
      }
      const node = descriptionNodeById.get(entry.id);
      if (node) {
        node.textContent = nextDescription || "Description unavailable.";
      }
    }

    if (hasScore) {
      const nextScore = entry.judge_score ?? null;
      if ((image.judge_score ?? null) !== nextScore) {
        changed = true;
        image.judge_score = nextScore;
      }
      const scoreNode = scoreNodeById.get(entry.id);
      if (scoreNode) {
        scoreNode.textContent = nextScore ?? "null";
      }
    }
  });
  return changed;
};

const setStatus = (message, isError = false) => {
  statusEl.textContent = message;
  statusEl.style.color = isError ? "#b91c1c" : "#475569";
};

const updateSession = (id) => {
  sessionId = id;
  sessionLabel.textContent = sessionId ? `Session: ${sessionId}` : "Session: not started";
};

const renderExtractionLog = (entries = []) => {
  const capped =
    entries.length > MAX_VISIBLE_LOG_LINES
      ? [
          `Showing last ${MAX_VISIBLE_LOG_LINES} log lines (${entries.length} total).`,
          ...entries.slice(-MAX_VISIBLE_LOG_LINES),
        ]
      : entries;
  const lines = capped.length ? capped : ["No extraction run yet."];
  const signature = `${lines.length}|${lines[lines.length - 1] || ""}`;
  if (signature === lastLogSignature) return;
  lastLogSignature = signature;

  extractionLog.innerHTML = "";
  lines.forEach((entry) => {
    const item = document.createElement("li");
    item.textContent = entry;
    extractionLog.appendChild(item);
  });
};

const setUiDisabled = (disabled) => {
  pdfInput.disabled = disabled;
  uploadButton.disabled = disabled;
  stopButton.disabled = !disabled;
};

const startProcess = (label) => {
  activeTasks += 1;
  if (activeTasks > 1) return;

  processStartedAt = Date.now();
  processIndicator.classList.remove("hidden");
  setUiDisabled(true);

  const tick = () => {
    const elapsed = Math.max(0, Math.floor((Date.now() - processStartedAt) / 1000));
    processText.textContent = `${label} (${elapsed}s)`;
  };

  tick();
  processTimer = setInterval(tick, 1000);
};

const stopProcess = () => {
  activeTasks = Math.max(0, activeTasks - 1);
  if (activeTasks !== 0) return;

  if (processTimer) {
    clearInterval(processTimer);
    processTimer = null;
  }
  processIndicator.classList.add("hidden");
  setUiDisabled(false);
};

const forceStopProcess = () => {
  activeTasks = 0;
  if (processTimer) {
    clearInterval(processTimer);
    processTimer = null;
  }
  processIndicator.classList.add("hidden");
  setUiDisabled(false);
};

const parseJsonResponse = async (response, context) => {
  const raw = await response.text();
  if (!raw || !raw.trim()) {
    throw new Error(
      `${context} failed: server returned an empty response. Try again or reduce PDF size/DPI.`,
    );
  }
  try {
    return JSON.parse(raw);
  } catch {
    throw new Error(`${context} failed: server returned invalid JSON.`);
  }
};

const uploadPdf = async (file, signal) => {
  const form = new FormData();
  form.append("pdf", file);
  if (sessionId) {
    form.append("session_id", sessionId);
  }

  const response = await fetch("/chat/upload", {
    method: "POST",
    body: form,
    signal,
  });

  const payload = await parseJsonResponse(response, "Upload");
  if (!response.ok) {
    throw new Error(payload.detail || `Upload failed: ${response.status}`);
  }
  return payload;
};

const startDescriptionJob = async (id, signal) => {
  const response = await fetch("/chat/describe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: id }),
    signal,
  });

  const payload = await parseJsonResponse(response, "Description start");
  if (!response.ok) {
    throw new Error(payload.detail || `Description step failed: ${response.status}`);
  }
  return payload;
};

const getDescriptionJobStatus = async (jobId, signal) => {
  const response = await fetch(`/chat/describe/${jobId}`, { signal });
  const payload = await parseJsonResponse(response, "Description status");
  if (!response.ok) {
    throw new Error(payload.detail || `Description status failed: ${response.status}`);
  }
  return payload;
};

const cancelDescriptionJob = async (jobId) => {
  const response = await fetch(`/chat/describe/${jobId}/cancel`, { method: "POST" });
  const payload = await parseJsonResponse(response, "Cancel");
  if (!response.ok) {
    throw new Error(payload.detail || `Cancel request failed: ${response.status}`);
  }
  return payload;
};

const POLL_INTERVAL_MS = 500;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!pdfInput.files.length) {
    setStatus("Choose a PDF first.", true);
    return;
  }

  const file = pdfInput.files[0];
  try {
    currentUploadController = new AbortController();
    startProcess("Uploading and extracting images");
    setStatus("Uploading PDF and extracting images...");
    lastLogSignature = "";
    renderExtractionLog(["Uploading PDF...", "Waiting for extraction logs from server..."]);

    const uploadData = await uploadPdf(file, currentUploadController.signal);
    currentUploadController = null;
    updateSession(uploadData.session_id);
    updateUploadMeta(uploadData);
    renderImages(uploadData.images);
    renderExtractionLog(uploadData.extraction_log || []);

    stopProcess();
    const longRunning = uploadData.images_extracted > 100;
    const phaseTwoLabel = longRunning
      ? "Long-running process: generating image descriptions"
      : "Generating image descriptions with agent";
    startProcess(phaseTwoLabel);
    setStatus(
      longRunning
        ? `Extraction complete (${uploadData.images_extracted} images). Description generation is running and may take several minutes.`
        : "Images extracted and displayed. Generating descriptions...",
    );
    renderExtractionLog([
      ...(uploadData.extraction_log || []),
      "--- Agent Description Step ---",
      longRunning
        ? "Description request started for a large set of images. This is a long-running process."
        : "Description request started.",
    ]);

    currentDescribeController = new AbortController();
    const startData = await startDescriptionJob(uploadData.session_id, currentDescribeController.signal);
    currentDescribeController = null;
    currentJobId = startData.job_id;
    let statusData = startData;
    while (statusData.status === "queued" || statusData.status === "running") {
      const didUpdate = applyDescriptionUpdates(statusData.image_descriptions || []);
      renderExtractionLog([
        ...(uploadData.extraction_log || []),
        "--- Agent Description Step ---",
        ...(statusData.description_log || []),
      ]);
      setStatus(
        didUpdate
          ? `Extracted ${uploadData.images_extracted} images. Updated descriptions: ${statusData.images_described}/${statusData.total_images}.`
          : `Extracted ${uploadData.images_extracted} images. Description progress: ${statusData.images_described}/${statusData.total_images}.`,
      );
      await sleep(POLL_INTERVAL_MS);
      currentPollController = new AbortController();
      statusData = await getDescriptionJobStatus(startData.job_id, currentPollController.signal);
      currentPollController = null;
    }

    applyDescriptionUpdates(statusData.image_descriptions || []);
    renderExtractionLog([
      ...(uploadData.extraction_log || []),
      "--- Agent Description Step ---",
      ...(statusData.description_log || []),
    ]);

    if (statusData.status === "failed") {
      throw new Error(statusData.error || "Description job failed.");
    }
    if (statusData.status === "cancelled") {
      setStatus("Process stopped.");
      return;
    }

    setStatus(
      `Extracted ${uploadData.images_extracted} images and generated ${statusData.images_described} descriptions.`,
    );
  } catch (error) {
    console.error(error);
    if (error.name === "AbortError") {
      renderExtractionLog(["Process stopped by user."]);
      setStatus("Process stopped.");
    } else {
      renderExtractionLog([`Process failed: ${error.message}`]);
      setStatus(error.message, true);
    }
  } finally {
    currentJobId = null;
    currentUploadController = null;
    currentDescribeController = null;
    currentPollController = null;
    uploadForm.reset();
    stopProcess();
  }
});

stopButton.addEventListener("click", async () => {
  stopButton.disabled = true;
  setStatus("Stopping process...");
  try {
    if (currentUploadController) {
      currentUploadController.abort();
    }
    if (currentDescribeController) {
      currentDescribeController.abort();
    }
    if (currentPollController) {
      currentPollController.abort();
    }
    if (currentJobId) {
      const cancelled = await cancelDescriptionJob(currentJobId);
      applyDescriptionUpdates(cancelled.image_descriptions || []);
      renderExtractionLog([
        "--- Agent Description Step ---",
        ...(cancelled.description_log || []),
      ]);
    }
    setStatus("Process stopped.");
  } catch (error) {
    setStatus(`Stop failed: ${error.message}`, true);
  } finally {
    forceStopProcess();
  }
});

if (previewCloseButton) {
  previewCloseButton.addEventListener("click", closeImagePreview);
}

if (imagePreviewModal) {
  imagePreviewModal.addEventListener("click", (event) => {
    if (event.target === imagePreviewModal) {
      closeImagePreview();
    }
  });
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && imagePreviewModal && !imagePreviewModal.classList.contains("hidden")) {
    closeImagePreview();
  }
});

updateUploadMeta(null);
renderExtractionLog();
setStatus("Ready. Upload a PDF to begin.");
