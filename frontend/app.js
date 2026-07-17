/* GroupChat Karaoke — frontend SPA */
(() => {
  "use strict";

  const MAX_SINGERS = 6;
  const MIN_SINGERS = 2;

  // ---- View switching -----------------------------------------------------
  const views = {
    upload: document.getElementById("upload-view"),
    progress: document.getElementById("progress-view"),
    result: document.getElementById("result-view"),
  };
  function show(name) {
    for (const [key, el] of Object.entries(views)) el.hidden = key !== name;
  }

  // ---- Singer rows --------------------------------------------------------
  const singersEl = document.getElementById("singers");
  let singerCount = 0;

  function addSingerRow(defaultName) {
    if (singerCount >= MAX_SINGERS) return;
    singerCount++;
    const row = document.createElement("div");
    row.className = "singer-row";
    row.innerHTML = `
      <input type="text" class="s-name" placeholder="Name" value="${defaultName || ""}" />
      <input type="file" class="s-rec" accept="audio/*" title="Voice recording" />
      <label class="photo-btn"><span class="photo-text">📷 photo</span>
        <input type="file" class="s-photo" accept="image/*" hidden />
      </label>
      <button type="button" class="remove" title="Remove">×</button>`;
    row.querySelector(".remove").addEventListener("click", () => {
      row.remove();
      singerCount--;
      updateAddState();
    });
    const photoInput = row.querySelector(".s-photo");
    const photoText = row.querySelector(".photo-text");
    photoInput.addEventListener("change", () => {
      photoText.textContent = photoInput.files.length ? "✅ photo" : "📷 photo";
    });
    singersEl.appendChild(row);
    updateAddState();
  }

  function updateAddState() {
    document.getElementById("add-singer").disabled = singerCount >= MAX_SINGERS;
  }

  document.getElementById("add-singer").addEventListener("click", () => addSingerRow());
  addSingerRow("Singer 1");
  addSingerRow("Singer 2");

  // ---- Submit -------------------------------------------------------------
  const form = document.getElementById("upload-form");
  const formError = document.getElementById("form-error");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    formError.hidden = true;

    const rows = [...singersEl.querySelectorAll(".singer-row")];
    if (rows.length < MIN_SINGERS) return fail(`Add at least ${MIN_SINGERS} singers.`);

    const fd = new FormData();
    const instrumental = document.getElementById("instrumental").files[0];
    const fullSong = document.getElementById("full-song").files[0];
    if (!instrumental || !fullSong) return fail("Instrumental and full song are required.");
    fd.append("instrumental", instrumental);
    fd.append("full_song", fullSong);
    fd.append("skip_demucs", document.getElementById("skip-demucs").checked ? "true" : "false");

    for (const row of rows) {
      const name = row.querySelector(".s-name").value.trim();
      const rec = row.querySelector(".s-rec").files[0];
      const photo = row.querySelector(".s-photo").files[0];
      if (!rec) return fail(`Missing recording for "${name || "a singer"}".`);
      fd.append("names", name || "Singer");
      fd.append("recordings", rec);
      // Always append a photo slot (empty Blob keeps index alignment).
      fd.append("photos", photo || new Blob([]), photo ? photo.name : "");
    }

    const btn = document.getElementById("submit-btn");
    btn.disabled = true;
    try {
      const res = await fetch("/api/jobs", { method: "POST", body: fd });
      if (!res.ok) throw new Error((await safeJson(res))?.detail || res.statusText);
      const { id } = await res.json();
      show("progress");
      pollJob(id);
    } catch (err) {
      fail(err.message || String(err));
    } finally {
      btn.disabled = false;
    }
  });

  function fail(msg) {
    formError.textContent = msg;
    formError.hidden = false;
  }
  async function safeJson(res) { try { return await res.json(); } catch { return null; } }

  // ---- Polling ------------------------------------------------------------
  function pollJob(id) {
    const bar = document.getElementById("progress-bar");
    const msg = document.getElementById("progress-msg");
    const pct = document.getElementById("progress-pct");

    const tick = async () => {
      let data;
      try {
        data = await (await fetch(`/api/jobs/${id}`)).json();
      } catch {
        setTimeout(tick, 1500);
        return;
      }
      const p = Math.round((data.progress || 0) * 100);
      bar.style.width = p + "%";
      pct.textContent = p + "%";
      msg.textContent = data.message || "Processing…";

      if (data.status === "done") return loadResult(id);
      if (data.status === "error") {
        show("upload");
        fail("Processing failed: " + (data.error || "unknown error"));
        return;
      }
      setTimeout(tick, 1200);
    };
    tick();
  }

  // ---- Result / DAW -------------------------------------------------------
  const audio = document.getElementById("audio");
  const baseCanvas = document.getElementById("daw-canvas");
  const headCanvas = document.getElementById("playhead-canvas");
  let timeline = null;
  let layout = null;
  const photoImages = {};

  async function loadResult(id) {
    timeline = await (await fetch(`/api/jobs/${id}/timeline`)).json();
    audio.src = `/api/jobs/${id}/mix.mp3`;
    document.getElementById("download-link").href = `/api/jobs/${id}/mix.mp3`;

    // Preload singer photos, then draw.
    const loads = timeline.singers
      .filter((s) => s.photo_url)
      .map((s) => new Promise((resolve) => {
        const img = new Image();
        img.onload = () => { photoImages[s.name] = img; resolve(); };
        img.onerror = resolve;
        img.src = s.photo_url;
      }));
    await Promise.all(loads);

    show("result");
    computeLayout();
    drawBase();
    drawPlayhead();
  }

  // Geometry -----------------------------------------------------------------
  const GUTTER = 104;         // left column for photos/names
  const RULER_H = 30;
  const LANE_H = 74;
  const LANE_GAP = 6;

  function computeLayout() {
    const lanes = 1 + timeline.singers.length;   // instrumental + singers
    const cssHeight = RULER_H + lanes * (LANE_H + LANE_GAP);
    const cssWidth = baseCanvas.parentElement.clientWidth;
    const dpr = window.devicePixelRatio || 1;

    for (const c of [baseCanvas, headCanvas]) {
      c.style.height = cssHeight + "px";
      c.width = Math.round(cssWidth * dpr);
      c.height = Math.round(cssHeight * dpr);
      c.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    layout = { cssWidth, cssHeight, plotW: cssWidth - GUTTER, dpr };
  }

  const timeToX = (t) => GUTTER + (t / timeline.duration) * layout.plotW;
  const xToTime = (x) => ((x - GUTTER) / layout.plotW) * timeline.duration;
  const laneTop = (i) => RULER_H + i * (LANE_H + LANE_GAP);

  // Draw waveform peaks into a band [y, y+h] within a given x-range.
  function drawPeaks(ctx, peaks, color, y, h, x0, x1, alpha = 1) {
    const mid = y + h / 2;
    const n = peaks.length;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.fillStyle = color;
    const span = x1 - x0;
    const barW = Math.max(1, span / n);
    for (let i = 0; i < n; i++) {
      const px = x0 + (i / n) * span;
      if (px < x0 - 1 || px > x1) continue;
      const amp = peaks[i] * (h / 2) * 0.92;
      ctx.fillRect(px, mid - amp, Math.max(1, barW - 0.4), amp * 2);
    }
    ctx.restore();
  }

  function drawBase() {
    const ctx = baseCanvas.getContext("2d");
    const { cssWidth, cssHeight, plotW } = layout;
    ctx.clearRect(0, 0, cssWidth, cssHeight);

    // Background lanes
    ctx.fillStyle = "#11161d";
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    // ---- Ruler ----
    drawRuler(ctx);

    // ---- Instrumental lane ----
    const instTop = laneTop(0);
    laneBackground(ctx, instTop, "Instrumental", null, "#3ddc84");
    drawPeaks(ctx, timeline.instrumental.peaks, timeline.instrumental.color,
      instTop, LANE_H, GUTTER, GUTTER + plotW, 0.9);

    // ---- Singer lanes ----
    timeline.singers.forEach((singer, si) => {
      const top = laneTop(si + 1);
      laneBackground(ctx, top, singer.name, singer, singer.color);

      // Colored blocks + waveform only during assigned segments.
      for (const seg of timeline.segments) {
        if (!seg.singers.includes(singer.name)) continue;
        const x0 = timeToX(seg.start);
        const x1 = timeToX(seg.end);
        // translucent block
        ctx.fillStyle = singer.color;
        ctx.globalAlpha = 0.16;
        ctx.fillRect(x0, top + 3, Math.max(1, x1 - x0), LANE_H - 6);
        ctx.globalAlpha = 1;
        // waveform slice: pick the peaks that fall inside this segment
        drawSegmentPeaks(ctx, singer.peaks, singer.color, top, x0, x1, seg.start, seg.end);
      }
    });
  }

  function drawSegmentPeaks(ctx, peaks, color, top, x0, x1, tStart, tEnd) {
    const n = peaks.length;
    const i0 = Math.floor((tStart / timeline.duration) * n);
    const i1 = Math.ceil((tEnd / timeline.duration) * n);
    const slice = peaks.slice(i0, Math.max(i0 + 1, i1));
    drawPeaks(ctx, slice, color, top, LANE_H, x0, x1, 1);
  }

  function laneBackground(ctx, top, name, singer, color) {
    // lane panel
    ctx.fillStyle = "#161d26";
    ctx.fillRect(GUTTER, top, layout.plotW, LANE_H);
    ctx.strokeStyle = "#232c38";
    ctx.strokeRect(GUTTER + 0.5, top + 0.5, layout.plotW - 1, LANE_H - 1);

    // gutter label
    ctx.fillStyle = "#0e1319";
    ctx.fillRect(0, top, GUTTER, LANE_H);

    const cx = 28, cy = top + LANE_H / 2, r = 20;
    const img = singer && photoImages[name];
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.closePath();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.5;
    if (img) {
      ctx.clip();
      ctx.drawImage(img, cx - r, cy - r, r * 2, r * 2);
      ctx.restore();
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5;
      ctx.stroke();
    } else {
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.25;
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.font = "600 15px system-ui";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(initials(name), cx, cy);
      ctx.restore();
    }

    ctx.fillStyle = "#cdd6e0";
    ctx.font = "600 12px system-ui";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(trim(name, 11), 54, cy);
  }

  function drawRuler(ctx) {
    ctx.fillStyle = "#0e1319";
    ctx.fillRect(0, 0, layout.cssWidth, RULER_H);
    ctx.strokeStyle = "#232c38";
    ctx.beginPath();
    ctx.moveTo(0, RULER_H - 0.5);
    ctx.lineTo(layout.cssWidth, RULER_H - 0.5);
    ctx.stroke();

    const dur = timeline.duration;
    const step = niceStep(dur, layout.plotW);
    ctx.fillStyle = "#7d8896";
    ctx.font = "11px system-ui";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (let t = 0; t <= dur + 0.001; t += step) {
      const x = timeToX(t);
      ctx.strokeStyle = "#2a3340";
      ctx.beginPath();
      ctx.moveTo(x, RULER_H - 8);
      ctx.lineTo(x, RULER_H);
      ctx.stroke();
      ctx.fillText(fmtTime(t), x + 3, RULER_H / 2);
    }
  }

  // ---- Playhead (animated overlay) ----
  function drawPlayhead() {
    const ctx = headCanvas.getContext("2d");
    ctx.clearRect(0, 0, layout.cssWidth, layout.cssHeight);
    const x = timeToX(audio.currentTime || 0);
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x, RULER_H);
    ctx.lineTo(x, layout.cssHeight);
    ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.moveTo(x - 5, RULER_H);
    ctx.lineTo(x + 5, RULER_H);
    ctx.lineTo(x, RULER_H + 7);
    ctx.closePath();
    ctx.fill();

    updateReadout();
    if (!audio.paused && !audio.ended) requestAnimationFrame(drawPlayhead);
  }

  // ---- Controls -----------------------------------------------------------
  const playBtn = document.getElementById("play-btn");
  playBtn.addEventListener("click", () => (audio.paused ? audio.play() : audio.pause()));
  audio.addEventListener("play", () => { playBtn.textContent = "⏸ Pause"; drawPlayhead(); });
  audio.addEventListener("pause", () => { playBtn.textContent = "▶ Play"; drawPlayhead(); });
  audio.addEventListener("ended", () => { playBtn.textContent = "▶ Play"; drawPlayhead(); });
  audio.addEventListener("seeked", drawPlayhead);
  audio.addEventListener("timeupdate", () => { if (audio.paused) drawPlayhead(); });

  document.querySelector(".daw-stage").addEventListener("click", (e) => {
    if (!timeline) return;
    const rect = headCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    if (x < GUTTER) return;
    audio.currentTime = Math.max(0, Math.min(timeline.duration, xToTime(x)));
    drawPlayhead();
  });

  document.getElementById("restart-btn").addEventListener("click", () => {
    audio.pause();
    audio.src = "";
    show("upload");
  });

  window.addEventListener("resize", () => {
    if (!timeline || views.result.hidden) return;
    computeLayout();
    drawBase();
    drawPlayhead();
  });

  function updateReadout() {
    document.getElementById("time-readout").textContent =
      `${fmtTime(audio.currentTime || 0)} / ${fmtTime(timeline ? timeline.duration : 0)}`;
  }

  // ---- Helpers ------------------------------------------------------------
  function fmtTime(s) {
    s = Math.max(0, Math.floor(s));
    const m = Math.floor(s / 60);
    return `${m}:${String(s % 60).padStart(2, "0")}`;
  }
  function niceStep(dur, width) {
    const target = Math.max(4, width / 90);          // ~90px between labels
    const raw = dur / target;
    const steps = [1, 2, 5, 10, 15, 20, 30, 60, 120, 300];
    return steps.find((s) => s >= raw) || 600;
  }
  function initials(name) {
    return name.split(/\s+/).map((w) => w[0] || "").join("").slice(0, 2).toUpperCase();
  }
  function trim(s, n) { return s.length > n ? s.slice(0, n - 1) + "…" : s; }
})();
