(() => {
  const $ = (id) => document.getElementById(id);

  const urlInput = $("url");
  const parseBtn = $("parse-btn");
  const pasteBtn = $("paste-btn");
  const formError = $("form-error");
  const result = $("result");
  const thumb = $("thumb");
  const titleEl = $("title");
  const uploaderEl = $("uploader");
  const durationEl = $("duration");
  const badge = $("platform-badge");
  const dlBtn = $("dl-btn");
  const dlError = $("dl-error");
  const clipBox = $("clip-box");
  const clipList = $("clip-list");
  const clipAll = $("clip-all");
  const queueBox = $("queue");
  const queueList = $("queue-list");
  const queueClear = $("queue-clear");
  const themeSwitch = document.querySelector(".theme-switch");

  let currentUrl = "";
  let currentTitle = "";
  let currentClips = [];
  const jobs = new Map();
  let pollTimer = null;

  function theme() {
    return document.documentElement.dataset.theme === "light" ? "light" : "dark";
  }

  function applyTheme(mode) {
    const next = mode === "light" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("lumen-theme", next);
    if (themeSwitch) {
      themeSwitch.querySelectorAll("button").forEach((btn) => {
        const on = btn.dataset.theme === next;
        btn.classList.toggle("is-on", on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }
  }

  applyTheme(localStorage.getItem("lumen-theme") || "dark");

  function showError(el, msg) {
    el.hidden = !msg;
    el.textContent = msg || "";
  }

  function detailFrom(data, fallback) {
    if (!data) return fallback;
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail) && data.detail[0]?.msg) return data.detail[0].msg;
    return fallback;
  }

  async function readJson(res) {
    const text = await res.text();
    try {
      return JSON.parse(text);
    } catch {
      return null;
    }
  }



  const cookieFileInput = document.getElementById("cookie-file");
  const cookieFileBtn = document.getElementById("cookie-file-btn");
  const cookieFileClear = document.getElementById("cookie-file-clear");
  const cookieFileCheck = document.getElementById("cookie-file-check");
  const cookieFileTime = document.getElementById("cookie-file-time");
  const cookieFileSites = document.getElementById("cookie-file-sites");

  async function refreshCookieFile() {
    try {
      const res = await fetch("/api/cookies");
      const data = await readJson(res);
      const on = !!(data && data.ok);
      if (cookieFileCheck) cookieFileCheck.hidden = !on;
      if (cookieFileTime) {
        cookieFileTime.hidden = !on;
        cookieFileTime.textContent = on && data.imported_at ? data.imported_at : "";
      }
      if (cookieFileClear) cookieFileClear.hidden = !on;
      if (cookieFileSites) {
        const sites = on && Array.isArray(data.sites) ? data.sites : [];
        cookieFileSites.hidden = sites.length === 0;
        cookieFileSites.textContent = sites.length ? ("含：" + sites.join("、")) : "";
      }
    } catch {
      if (cookieFileCheck) cookieFileCheck.hidden = true;
      if (cookieFileTime) cookieFileTime.hidden = true;
      if (cookieFileClear) cookieFileClear.hidden = true;
      if (cookieFileSites) cookieFileSites.hidden = true;
    }
  }

  if (cookieFileBtn && cookieFileInput) {
    cookieFileBtn.addEventListener("click", () => cookieFileInput.click());
    cookieFileInput.addEventListener("change", async () => {
      const file = cookieFileInput.files && cookieFileInput.files[0];
      cookieFileInput.value = "";
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await fetch("/api/cookies", { method: "POST", body: fd });
        const data = await readJson(res);
        if (!res.ok) {
          showError(formError, detailFrom(data, "Cookie 檔上傳失敗。"));
          return;
        }
        showError(formError, "");
        refreshCookieFile();
      } catch {
        showError(formError, "無法上傳 Cookie 檔。");
      }
    });
  }
  if (cookieFileClear) {
    cookieFileClear.addEventListener("click", async () => {
      try {
        await fetch("/api/cookies", { method: "DELETE" });
      } catch {}
      refreshCookieFile();
    });
  }
  refreshCookieFile();

  function selectedCookies() {
    const el = document.querySelector('input[name="cookies"]:checked');
    const v = el && el.value;
    if (v === "none" || v === "safari" || v === "edge" || v === "firefox" || v === "chrome") return v;
    return "chrome";
  }

  function applyCookies(name) {
    const next = (name === "safari" || name === "none" || name === "edge" || name === "firefox") ? name : "chrome";
    localStorage.setItem("lumen-cookies-browser", next);
    document.querySelectorAll('input[name="cookies"]').forEach((el) => {
      el.checked = el.value === next;
    });
  }

  function extractUrl(text) {
    const raw = (text || "").trim();
    const trail = /[)。】』"'',，.]+$/;
    const hits = raw.match(/https?:\/\/\S+/gi) || [];
    if (/^https?:\/\//i.test(raw)) hits.unshift(raw.split(/\s+/)[0]);
    for (const hit of hits) {
      const url = hit.replace(trail, "");
      if (/bilibili\.com|b23\.tv|youtube\.com|youtu\.be|threads\.(com|net)|instagram\.com|tiktok\.com|twitter\.com|x\.com|xiaohongshu\.com|xhslink\.com|rednote\.com|facebook\.com|fb\.watch|fb\.com|douyin\.com|iesdouyin\.com/i.test(url)) {
        return url;
      }
    }
    return "";
  }

  function clipCountLabel(data) {
    const clips = Array.isArray(data.clips) ? data.clips : [];
    const imgN = data.image_count ?? clips.filter((c) => c.kind === "image").length;
    const vidN = data.video_count ?? clips.filter((c) => c.kind && c.kind !== "image").length;
    const n = data.clip_count || clips.length || 0;
    if (n > 1) {
      if (imgN && !vidN) return `${imgN} 張圖片`;
      if (imgN && vidN) return `${vidN} 支影片 · ${imgN} 張圖片`;
      return `${data.duration_text || "—"} · ${n} 支影片`;
    }
    return data.duration_text || "—";
  }

  function selectedQuality() {
    const el = document.querySelector('input[name="quality"]:checked');
    return el ? el.value : "best";
  }

  function selectedItems() {
    if (!currentClips.length || currentClips.length < 2) return null;
    return [...clipList.querySelectorAll('input[name="clip"]:checked')]
      .map((el) => Number(el.value))
      .filter((n) => n >= 1);
  }

  function renderClips(clips) {
    currentClips = Array.isArray(clips) ? clips : [];
    clipList.innerHTML = "";
    if (currentClips.length < 2) {
      clipBox.hidden = true;
      return;
    }
    clipBox.hidden = false;
    currentClips.forEach((clip) => {
      const li = document.createElement("li");
      const id = `clip-${clip.index}`;
      const box = document.createElement("input");
      box.type = "checkbox";
      box.name = "clip";
      box.id = id;
      box.value = String(clip.index);
      box.checked = true;
      const img = document.createElement("img");
      img.alt = "";
      if (clip.thumbnail) img.src = clip.thumbnail;
      const label = document.createElement("label");
      label.className = "clip-meta";
      label.htmlFor = id;
      const title = document.createElement("span");
      title.className = "clip-title";
      const isImage = clip.kind === "image";
      title.textContent = clip.title || (isImage ? `第 ${clip.index} 張` : `第 ${clip.index} 支`);
      const dur = document.createElement("span");
      dur.className = "clip-dur";
      dur.textContent = `#${clip.index} · ${clip.duration_text || (isImage ? "圖片" : "—")}`;
      label.append(title, dur);
      li.append(box, img, label);
      clipList.appendChild(li);
    });
  }

  function setParseBusy(busy) {
    parseBtn.disabled = busy;
    parseBtn.textContent = busy ? "解析中…" : "解析";
    urlInput.disabled = busy;
    if (pasteBtn) pasteBtn.disabled = busy;
  }

  async function pasteFromClipboard() {
    showError(formError, "");
    try {
      const text = (await navigator.clipboard.readText() || "").trim();
      if (!text) {
        showError(formError, "剪貼簿是空的。");
        return;
      }
      urlInput.value = text;
      urlInput.focus();
    } catch {
      showError(formError, "無法讀取剪貼簿。請按 ⌘V，或允許此頁讀取剪貼簿。");
      urlInput.focus();
    }
  }

  const STATUS_LABEL = {
    queued: "排隊中",
    downloading: "下載中",
    processing: "轉檔中",
    retrying: "重試中",
    done: "完成",
    error: "失敗",
    cancelled: "已取消",
  };

  const LIVE = new Set(["queued", "downloading", "processing", "retrying"]);

  function ensurePoll() {
    const active = [...jobs.values()].some((j) => LIVE.has(j.status));
    if (active && !pollTimer) {
      pollTimer = setInterval(pollAll, 450);
    }
    if (!active && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function clearSettled() {
    for (const [id, job] of [...jobs.entries()]) {
      if (!LIVE.has(job.status)) jobs.delete(id);
    }
    renderQueue();
    ensurePoll();
  }

  function renderQueue() {
    queueBox.hidden = jobs.size === 0;
    const settled = [...jobs.values()].some((j) => !LIVE.has(j.status));
    if (queueClear) queueClear.hidden = !settled;
    queueList.innerHTML = "";
    [...jobs.values()].reverse().forEach((job) => {
      const li = document.createElement("li");
      li.className = `job glass is-${job.status || "queued"}`;
      const pct = Math.max(0, Math.min(100, job.progress || 0));
      const bits = [];
      if (job.platform) bits.push(job.platform);
      bits.push(STATUS_LABEL[job.status] || "處理中");
      const retries = Number(job.retries) || 0;
      const maxRetries = Number(job.max_retries) || 2;
      if (retries > 0 || job.status === "retrying") {
        bits.push(`重試 ${Math.max(retries, 1)}/${maxRetries}`);
      }
      if (job.status === "retrying" && job.eta) bits.push(job.eta);
      else if (job.speed) bits.push(job.speed);
      else if (job.eta) bits.push(`剩餘 ${job.eta}`);
      if (job.status === "done" && job.filename) bits.push(job.filename);

      const top = document.createElement("div");
      top.className = "job-top";
      const meta = document.createElement("div");
      const h = document.createElement("p");
      h.className = "job-title";
      h.textContent = job.title || "未命名";
      const sub = document.createElement("p");
      sub.className = "job-sub";
      sub.textContent = bits.join(" · ");
      meta.append(h, sub);

      const actions = document.createElement("div");
      actions.className = "job-actions";
      const live = LIVE.has(job.status);
      if (live) {
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "ghost-btn";
        cancel.textContent = "取消";
        cancel.addEventListener("click", () => cancelJob(job.job_id));
        actions.append(cancel);
      } else if (job.status === "done" && job.reveal_url) {
        const reveal = document.createElement("button");
        reveal.type = "button";
        reveal.className = "file-btn";
        reveal.textContent = "在資料夾顯示";
        reveal.addEventListener("click", () => revealInFinder(job));
        actions.append(reveal);
      }
      top.append(meta, actions);

      const bar = document.createElement("div");
      bar.className = "bar";
      bar.setAttribute("role", "progressbar");
      bar.setAttribute("aria-valuemin", "0");
      bar.setAttribute("aria-valuemax", "100");
      bar.setAttribute("aria-valuenow", String(Math.round(pct)));
      const fill = document.createElement("span");
      fill.className = "bar-fill";
      fill.style.width = `${pct}%`;
      bar.append(fill);

      li.append(top, bar);
      if (job.status === "error" && job.error) {
        const msg = document.createElement("p");
        msg.className = "job-msg error";
        msg.textContent = job.error;
        li.append(msg);
      } else if (job.status === "cancelled") {
        const msg = document.createElement("p");
        msg.className = "job-msg mute";
        msg.textContent = "已取消。";
        li.append(msg);
      } else if (job.status === "done") {
        const msg = document.createElement("p");
        msg.className = "job-msg ok";
        msg.textContent = "下載完成。";
        li.append(msg);
        const pathLine = document.createElement("p");
        pathLine.className = "job-msg path";
        const folder = (job.folder || "~/LumenBox-DL").replace(/\/$/, "");
        pathLine.textContent = `已存到 ${folder}/`;
        li.append(pathLine);
        if (job.reveal_error) {
          const err = document.createElement("p");
          err.className = "job-msg error";
          err.textContent = job.reveal_error;
          li.append(err);
        }
        const media = job.media || {};
        const specs = [
          media.duration_text,
          media.size_text,
          media.container,
          media.video_text,
          media.audio_text,
        ].filter(Boolean);
        if (specs.length) {
          const line = document.createElement("p");
          line.className = "job-msg specs";
          line.textContent = specs.join(" · ");
          li.append(line);
        }
        if (job.no_audio || media.no_audio) {
          const warn = document.createElement("p");
          warn.className = "job-msg warn";
          warn.textContent = "此影片未偵測到音軌。";
          li.append(warn);
        }
      }
      queueList.appendChild(li);
    });
  }

  function upsertJob(job) {
    const prev = jobs.get(job.job_id) || {};
    jobs.set(job.job_id, { ...prev, ...job, title: job.title || prev.title });
    renderQueue();
    ensurePoll();
  }

  async function pollAll() {
    const ids = [...jobs.keys()];
    await Promise.all(ids.map(async (id) => {
      const cur = jobs.get(id);
      if (!cur || !LIVE.has(cur.status)) return;
      try {
        const res = await fetch(`/api/jobs/${id}`);
        const data = await readJson(res);
        if (res.ok && data) upsertJob(data);
      } catch {
        // keep polling
      }
    }));
    ensurePoll();
  }

  async function cancelJob(jobId) {
    try {
      const res = await fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" });
      const data = await readJson(res);
      if (res.ok && data) upsertJob(data);
    } catch {
      // ignore
    }
  }

  async function revealInFinder(job) {
    if (!job.reveal_url) return;
    try {
      const res = await fetch(job.reveal_url, { method: "POST" });
      if (res.ok) {
        if (job.reveal_error) {
          job.reveal_error = "";
          renderQueue();
        }
        return;
      }
      job.reveal_error = "無法在資料夾顯示。";
      renderQueue();
    } catch {
      job.reveal_error = "無法在資料夾顯示。";
      renderQueue();
    }
  }

  async function parse() {
    const extracted = extractUrl(urlInput.value);
    const url = extracted || urlInput.value.trim();
    showError(formError, "");
    result.hidden = true;
    showError(dlError, "");

    if (!url) {
      showError(formError, "請貼上媒體網址，或整段含連結的分享文字。");
      urlInput.focus();
      return;
    }
    if (!/^https?:\/\//i.test(url)) {
      showError(formError, "找不到可用連結。請貼上網址，或 Bilibili / Threads 的分享文字。");
      return;
    }
    if (extracted && extracted !== urlInput.value.trim()) {
      urlInput.value = extracted;
    }

    setParseBusy(true);
    try {
      const res = await fetch("/api/parse", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, cookies_browser: selectedCookies() }),
      });
      const data = await readJson(res);
      if (!res.ok) {
        showError(formError, detailFrom(data, "解析失敗，請稍後再試。"));
        return;
      }
      currentUrl = url;
      currentTitle = data.title || "未命名";
      titleEl.textContent = currentTitle;
      uploaderEl.textContent = data.uploader || "未知";
      durationEl.textContent = clipCountLabel(data);
      badge.textContent = data.platform_label || data.platform || "";
      if (data.thumbnail) {
        thumb.src = data.thumbnail;
        thumb.alt = data.title || "";
        thumb.hidden = false;
      } else {
        thumb.removeAttribute("src");
        thumb.alt = "";
        thumb.hidden = true;
      }
      renderClips(data.clips);
      if (data.is_live) {
        showError(formError, "偵測到直播內容，目前無法下載。");
        return;
      }
      result.hidden = false;
      result.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch {
      showError(formError, "無法連線到本機伺服器，請確認服務已啟動。");
    } finally {
      setParseBusy(false);
    }
  }

  async function startDownload() {
    if (!currentUrl) {
      showError(dlError, "請先解析網址。");
      return;
    }
    showError(dlError, "");
    const items = selectedItems();
    if (items && items.length === 0) {
      showError(dlError, "請至少選一項。");
      return;
    }

    dlBtn.disabled = true;
    dlBtn.textContent = "加入中…";
    try {
      const payload = {
        url: currentUrl,
        quality: selectedQuality(),
        title: currentTitle,
        cookies_browser: selectedCookies(),
      };
      if (items) payload.items = items;
      const res = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await readJson(res);
      if (!res.ok) {
        showError(dlError, detailFrom(data, "無法開始下載。"));
        if (res.status === 400) checkDownloadDir();
        return;
      }
      upsertJob({
        job_id: data.job_id,
        status: "queued",
        progress: 0,
        title: currentTitle,
      });
      queueBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch {
      showError(dlError, "無法連線到本機伺服器。");
    } finally {
      dlBtn.disabled = false;
      dlBtn.textContent = "加入佇列";
    }
  }

  parseBtn.addEventListener("click", parse);
  if (pasteBtn) pasteBtn.addEventListener("click", pasteFromClipboard);
  urlInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      parse();
    }
  });
  dlBtn.addEventListener("click", startDownload);
  if (queueClear) queueClear.addEventListener("click", clearSettled);
  if (themeSwitch) {
    themeSwitch.addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-theme]");
      if (btn) applyTheme(btn.dataset.theme);
    });
  }
  const folderPrompt = $("folder-prompt");
  const folderCreateBtn = $("folder-create-btn");
  const folderError = $("folder-error");
  const folderPromptText = $("folder-prompt-text");

  function hideFolderPrompt() {
    if (folderPrompt) folderPrompt.hidden = true;
    if (folderError) showError(folderError, "");
  }

  function showFolderPrompt(folder) {
    if (!folderPrompt) return;
    if (folderPromptText) {
      folderPromptText.textContent = `還沒有下載資料夾 ${folder || "~/LumenBox-DL"}，要現在建立嗎？`;
    }
    folderPrompt.hidden = false;
  }

  async function checkDownloadDir() {
    try {
      const res = await fetch("/api/download-dir");
      const data = await readJson(res);
      if (res.ok && data && data.exists === false) {
        showFolderPrompt(data.folder);
      } else {
        hideFolderPrompt();
      }
    } catch {
      // keep the page usable if health is down
    }
  }

  async function createDownloadDir() {
    if (!folderCreateBtn) return;
    showError(folderError, "");
    folderCreateBtn.disabled = true;
    folderCreateBtn.textContent = "建立中…";
    try {
      const res = await fetch("/api/download-dir/create", { method: "POST" });
      const data = await readJson(res);
      if (!res.ok) {
        showError(folderError, detailFrom(data, "無法建立資料夾。"));
        return;
      }
      hideFolderPrompt();
    } catch {
      showError(folderError, "無法連線到本機伺服器。");
    } finally {
      folderCreateBtn.disabled = false;
      folderCreateBtn.textContent = "建立";
    }
  }

  if (folderCreateBtn) folderCreateBtn.addEventListener("click", createDownloadDir);
  applyCookies(localStorage.getItem("lumen-cookies-browser") || "chrome");
  document.querySelectorAll('input[name="cookies"]').forEach((el) => {
    el.addEventListener("change", () => applyCookies(selectedCookies()));
  });
  checkDownloadDir();

  if (clipAll) {
    clipAll.addEventListener("click", () => {
      const boxes = [...clipList.querySelectorAll('input[name="clip"]')];
      const allOn = boxes.every((b) => b.checked);
      boxes.forEach((b) => { b.checked = !allOn; });
      clipAll.textContent = allOn ? "全選" : "取消全選";
    });
  }
})();
