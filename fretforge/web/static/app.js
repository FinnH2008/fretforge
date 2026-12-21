/* FretForge – Oberfläche. Reines JavaScript, keine Abhängigkeiten. */
(() => {
  "use strict";

  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const body = document.body;

  const state = {
    job: null,
    jobId: null,
    poll: null,
    chart: null,
    inst: "ghl",
    diff: "Expert",
    dirty: false,
    refetchLyrics: false,
    hasGuitarStem: false,
  };

  // ------------------------------------------------------------------ Helfer
  function screen(name) {
    body.dataset.screen = name;
    body.classList.toggle("busy", name === "work");
    if (name !== "done") stop();
  }

  let toastTimer;
  function toast(msg) {
    const t = $("#toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 3800);
  }

  const fmt = (s) => {
    s = Math.max(0, s || 0);
    return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  };

  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch (_) { /* egal */ }
      throw new Error(detail);
    }
    return res.json();
  }

  // ------------------------------------------------------------------ Motor-Status
  api("/api/health").then((h) => {
    const pill = $("#engine");
    pill.classList.add(h.demucs ? "ok" : "warn");
    const dev = h.device || {};
    const gpu = dev.device === "cuda" || dev.device === "mps";
    $(".label", pill).textContent = !h.demucs ? "Schnellmodus (ohne Stem-Trennung)"
      : gpu ? "Gitarren-Trennung · Grafikkarte" : "Gitarren-Trennung · Prozessor";
    pill.title = !h.demucs
      ? "Demucs ist nicht installiert: Charts werden aus dem Gesamtmix erzeugt (ungenauer)."
      : gpu ? `Demucs trennt Gitarre, Bass, Schlagzeug & Gesang auf ${dev.name} – schnell.`
      : dev.cuda_build ? "Keine NVIDIA-Grafikkarte gefunden – Trennung läuft auf dem Prozessor (1–3 Min. pro Song)."
      : "Demucs trennt Gitarre, Bass, Schlagzeug & Gesang auf dem Prozessor (1–3 Min. pro Song).";
  }).catch(() => { $("#engine .label").textContent = "Server nicht erreichbar"; });

  // ------------------------------------------------------------------ Idle-Highway (Startseite)
  const gemsEl = $("#drop-gems");
  const strikeKeys = $$(".strikebar .k");
  function spawnGem() {
    if (body.dataset.screen !== "drop" || document.hidden) return;
    const lane = Math.floor(Math.random() * 3);
    const black = Math.random() < 0.45;
    const g = document.createElement("i");
    const dur = 2.1;
    g.className = `gem ${black ? "b" : "w"}${Math.random() < 0.12 ? " sp" : ""}`;
    g.style.setProperty("--lane", lane);
    g.style.setProperty("--dur", `${dur}s`);
    gemsEl.appendChild(g);
    setTimeout(() => {
      const key = strikeKeys[lane * 2 + (black ? 0 : 1)];
      key.classList.add("flash");
      setTimeout(() => key.classList.remove("flash"), 140);
    }, dur * 1000 * 0.86);
    setTimeout(() => g.remove(), dur * 1000 + 50);
  }
  // Rhythmisch: Achtel bei ~112 BPM mit Pausen
  let beat = 0;
  setInterval(() => {
    beat++;
    const pattern = [1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 1, 1, 0];
    if (pattern[beat % 16]) spawnGem();
  }, 268);

  // ------------------------------------------------------------------ Datei ablegen
  const dz = $("#dropzone");
  const fileInput = $("#file");
  dz.addEventListener("click", () => fileInput.click());
  dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); } });
  fileInput.addEventListener("change", () => { handleFiles([...fileInput.files]); fileInput.value = ""; });

  let dragDepth = 0;
  window.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer || ![...e.dataTransfer.types].includes("Files")) return;
    dragDepth++;
    if (["drop", "error", "batch"].includes(body.dataset.screen)) body.classList.add("dragging");
    dz.classList.add("hot");
  });
  window.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) { body.classList.remove("dragging"); dz.classList.remove("hot"); }
  });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => {
    e.preventDefault();
    dragDepth = 0;
    body.classList.remove("dragging");
    dz.classList.remove("hot");
    const files = e.dataTransfer.files ? [...e.dataTransfer.files] : [];
    const f = files[0];
    if (!f) return;
    if (body.dataset.screen === "done" && f.type.startsWith("image/")) return uploadCover(f);
    if (["drop", "error", "batch"].includes(body.dataset.screen)) handleFiles(files);
  });
  window.addEventListener("keydown", (e) => {
    if (e.target.closest("input")) return;
    if (body.dataset.screen === "drop" && e.code === "Space") { e.preventDefault(); fileInput.click(); }
    if (body.dataset.screen === "done") {
      if (e.code === "Space") { e.preventDefault(); togglePlay(); }
      if (e.code === "ArrowRight") seek(now() + 5);
      if (e.code === "ArrowLeft") seek(now() - 5);
    }
  });

  function upload(file) {
    const mode = ($("input[name=mode]:checked") || {}).value || "auto";
    $("#work-file").textContent = file.name;
    resetSetlist();
    setWork(0, "Wird hochgeladen …", "read");
    screen("work");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", mode);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) setWork(0.08 * e.loaded / e.total, `Wird hochgeladen … ${Math.round(100 * e.loaded / e.total)} %`, "read");
    };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (_) { /* leer */ }
      if (xhr.status >= 300) return fail(data.detail || "Upload fehlgeschlagen");
      state.jobId = data.id;
      state.dirty = false;
      startPolling();
    };
    xhr.onerror = () => fail("Verbindung zum Server verloren.");
    xhr.send(fd);
  }

  function fail(msg, report) {
    clearInterval(state.poll);
    $("#error-text").textContent = msg;
    // Ohne Bericht vom Server (z. B. Verbindungsabbruch) einen kurzen eigenen bauen
    $("#report-text").textContent = report ||
      `FretForge-Fehlerbericht\nVersion:  ${state.buildLabel || "?"}\nBrowser:  ${navigator.userAgent}\nZeit:     ${new Date().toISOString()}\n\nMeldung:\n${msg}`;
    $("#error-report").open = false;
    screen("error");
  }
  $("#retry").addEventListener("click", () => screen("drop"));
  $("#home").addEventListener("click", (e) => { e.preventDefault(); state.batch ? backToBatch() : goHome(); });
  $("#again").addEventListener("click", () => (state.batch ? backToBatch() : goHome()));
  function goHome() {
    clearInterval(state.poll);
    if (state.jobId) fetch(`/api/jobs/${state.jobId}`, { method: "DELETE" }).catch(() => {});
    state.jobId = null;
    state.chart = null;
    screen("drop");
  }

  // ------------------------------------------------------------------ Fortschritt
  const STEPS = ["read", "split", "beat", "notes", "meta", "build"];
  function resetSetlist() {
    $$("#setlist li").forEach((li) => li.classList.remove("active", "done"));
    shownPct = 0;
    eta = { step: null, t0: 0, f0: 0 };
  }
  function stepFor(job) {
    const m = (job.message || "").toLowerCase();
    if (job.stage === "metadata") return "meta";
    if (job.stage === "building") return "build";
    if (m.includes("getrennt")) return "split";
    if (m.includes("takt")) return "beat";
    if (m.includes("noten") || m.includes("struktur") || m.includes("analyse fertig")) return "notes";
    return "read";
  }
  // Anteil der Schritte an der Gesamtzeit (die Trennung dauert mit Abstand am längsten)
  const STEP_WEIGHT = { read: 4, split: 50, beat: 6, notes: 18, meta: 8, build: 14 };
  const WEIGHT_SUM = Object.values(STEP_WEIGHT).reduce((a, b) => a + b, 0);
  let eta = { step: null, t0: 0, f0: 0 };
  let shownPct = 0;

  function fmtEta(sec) {
    if (!isFinite(sec) || sec <= 0) return "";
    if (sec < 60) return `noch ca. ${Math.max(5, Math.round(sec / 5) * 5)} Sek.`;
    const m = Math.floor(sec / 60), s = Math.round((sec % 60) / 10) * 10;
    return s >= 60 ? `noch ca. ${m + 1}:00 Min.` : `noch ca. ${m}:${String(s).padStart(2, "0")} Min.`;
  }

  function setWork(frac, msg, step) {
    const idx = STEPS.indexOf(step);
    frac = Math.max(0, Math.min(1, frac || 0));
    $$("#setlist li").forEach((li, i) => {
      li.classList.toggle("done", i < idx);
      li.classList.toggle("active", i === idx);
      $(".pct", li).textContent = i === idx ? `${Math.floor(frac * 100)} %` : "";
    });
    let before = 0;
    for (let i = 0; i < idx; i++) before += STEP_WEIGHT[STEPS[i]];
    const total = Math.min(1, (before + STEP_WEIGHT[step] * frac) / WEIGHT_SUM);
    // nie rückwärts springen (z. B. wenn ein Schritt seinen Fortschritt neu beginnt)
    const pct = Math.max(shownPct, Math.floor(total * 100));
    shownPct = pct;
    $("#work-fill").style.width = `${pct}%`;
    $("#work-glow").style.left = `calc(${pct}% - 30px)`;
    $("#work-pct").textContent = pct;
    $("#work-meter").setAttribute("aria-valuenow", pct);
    $("#work-msg").textContent = msg;
    // Restzeit der Trennung aus dem bisherigen Tempo schätzen
    const nowS = performance.now() / 1000;
    if (eta.step !== step) eta = { step, t0: nowS, f0: frac };
    const done = frac - eta.f0, spent = nowS - eta.t0;
    $("#work-eta").textContent = step === "split" && done > 0.04 && spent > 3 ? fmtEta(spent / done * (1 - frac)) : "";
  }

  function startPolling() {
    clearInterval(state.poll);
    const tick = async () => {
      try {
        const job = await api(`/api/jobs/${state.jobId}`);
        state.job = job;
        if (job.stage === "error") return fail(job.error || "Unbekannter Fehler", job.report);
        if (job.stage === "done") {
          clearInterval(state.poll);
          await showResult(job);
          return;
        }
        if (body.dataset.screen === "work") {
          const step = stepFor(job);
          // innerhalb der Analyse den Gesamtfortschritt auf die Schritte verteilen
          let frac = job.progress;
          if (job.stage === "analyzing") {
            const ranges = { read: [0, .1], split: [.1, .55], beat: [.55, .65], notes: [.65, 1] };
            const [a, b] = ranges[step] || [0, 1];
            frac = (job.progress - a) / (b - a);
          }
          setWork(frac, job.message, step);
        } else {
          const pct = Math.floor(100 * Math.max(0, Math.min(1, job.progress || 0)));
          $("#dl-sub").textContent = `${job.message} ${pct} %`;
          $("#dl-progress").style.width = `${pct}%`;
        }
      } catch (err) {
        fail(err.message);
      }
    };
    tick();
    state.poll = setInterval(tick, 700);
  }

  // ------------------------------------------------------------------ Ergebnis
  async function showResult(job) {
    const first = body.dataset.screen !== "done";
    const m = job.meta;
    for (const k of ["title", "artist", "album", "year", "genre"]) {
      const el = $(`#m-${k}`);
      if (first || document.activeElement !== el) el.value = m[k] || "";
    }
    const chip = $("#lyrics-chip");
    chip.className = `lyr ${m.lyrics}`;
    chip.textContent = { synced: "♪ Text synchron", plain: "♪ Text (ohne Timing)", none: "♪ kein Text" }[m.lyrics];

    const cover = $("#cover");
    if (m.cover) {
      const url = `/api/jobs/${job.id}/cover?ts=${Date.now()}`;
      $("#cover-img").src = url;
      $("#vinyl-label").style.backgroundImage = `url("${url}")`;
      cover.classList.add("has");
    } else {
      $("#cover-img").removeAttribute("src");
      $("#vinyl-label").style.backgroundImage = "";
      cover.classList.remove("has");
    }

    const a = job.analysis || {};
    const r = job.report || {};
    const src = r.sources || {};
    const srcName = { guitar: "Gitarre", lead: "Lead", groove: "Groove" };
    const srcText = Object.entries(src).sort((x, y) => y[1] - x[1]).filter(([, v]) => v > 0.05)
      .map(([k, v]) => `${srcName[k] || k} ${Math.round(v * 100)} %`).join(" · ");
    $("#facts").innerHTML = [
      `<span class="chip"><b>${a.bpm ?? "–"}</b> BPM</span>`,
      `<span class="chip"><b>${a.meter ?? 4}/4</b> Takt</span>`,
      `<span class="chip"><b>${fmt(a.duration)}</b> Länge</span>`,
      r.triplet_feel ? `<span class="chip"><b>Swing</b> Triolen</span>` : "",
      r.solos ? `<span class="chip solo"><b>${r.solos}</b> ${r.solos === 1 ? "Solo" : "Soli"}</span>` : "",
      srcText ? `<span class="chip">${srcText}</span>` : "",
      a.separated === false ? `<span class="chip">ohne Stem-Trennung</span>` : "",
    ].join("");

    const alts = (job.alternatives || []).filter((x) => x.title);
    $("#alts").hidden = alts.length < 2;
    $("#alts-list").innerHTML = "";
    alts.slice(0, 4).forEach((alt) => {
      const b = document.createElement("button");
      b.className = "alt";
      b.innerHTML = `${esc(alt.artist)} – ${esc(alt.title)}<small>${esc(alt.album || "")}</small>`;
      b.addEventListener("click", () => {
        $("#m-title").value = alt.title; $("#m-artist").value = alt.artist; $("#m-album").value = alt.album || "";
        state.refetchLyrics = true;
        markDirty();
      });
      $("#alts-list").appendChild(b);
    });

    // Optionen spiegeln
    const o = job.options;
    $$("#mode-seg button").forEach((b) => b.classList.toggle("on", b.dataset.mode === o.mode));
    $("#o-ghl").checked = o.instruments.includes("ghl");
    $("#o-five").checked = o.instruments.includes("five");
    $("#o-split").checked = o.split_guitar_audio;
    $("#o-video").checked = o.include_video;
    $("#o-icon").checked = o.brand_icon !== false;
    $("#o-style").checked = o.style_text !== false;
    $("#o-video-wrap").hidden = !a.video;
    $("#o-split").closest("label").hidden = !a.separated;
    $$("#inst-seg button").forEach((b) => { b.disabled = !o.instruments.includes(b.dataset.inst); });
    if (!o.instruments.includes(state.inst)) state.inst = o.instruments[0];
    $$("#inst-seg button").forEach((b) => b.classList.toggle("on", b.dataset.inst === state.inst));

    // Stats
    const notes = r.notes || {};
    $("#stats").innerHTML = ["Expert", "Hard", "Medium", "Easy"].map((d) =>
      `<div class="stat"><b>${notes[`${state.inst}/${d}`] ?? "–"}</b><span>${d}</span></div>`).join("");
    renderRating((r.rating || {})[state.inst] ?? 0);
    $("#dl-sub").textContent = `.sng herunterladen · ${(r.size / 1048576).toFixed(1)} MB`;
    $("#download").href = `/api/jobs/${job.id}/download`;
    updateSaveButton(job);
    if (first && job.saved) toast(`Gespeichert in Clone Hero: ${job.saved}`);
    $("#dl-progress").style.width = "0%";
    $("#download").classList.remove("busy");
    state.dirty = false;
    state.refetchLyrics = false;
    $("#rebuild").hidden = true;

    screen("done");
    await loadAudio(job.id);
    await loadChart();
  }

  function renderRating(n) {
    $("#rating").innerHTML = Array.from({ length: 6 }, (_, i) => `<i class="flame${i < n ? " lit" : ""}"></i>`).join("");
    $("#rating").title = `Schwierigkeit ${n} von 6`;
  }

  function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

  // Bearbeiten -> neu bauen
  function markDirty() {
    state.dirty = true;
    $("#rebuild").hidden = false;
  }
  ["title", "artist", "album", "year", "genre"].forEach((k) => $(`#m-${k}`).addEventListener("input", () => {
    if (k === "title" || k === "artist") state.refetchLyrics = true;
    markDirty();
  }));
  $$("#mode-seg button").forEach((b) => b.addEventListener("click", () => {
    $$("#mode-seg button").forEach((x) => x.classList.toggle("on", x === b));
    markDirty();
  }));
  ["#o-ghl", "#o-five", "#o-split", "#o-video", "#o-icon", "#o-style"].forEach((s) => $(s).addEventListener("change", () => {
    if (!$("#o-ghl").checked && !$("#o-five").checked) { $(s).checked = true; toast("Mindestens ein Instrument muss an sein."); return; }
    markDirty();
  }));
  $("#rebuild").addEventListener("click", rebuild);
  $("#download").addEventListener("click", (e) => {
    if (state.dirty) { e.preventDefault(); rebuild().then(() => toast("Neu gebaut – jetzt nochmal klicken zum Herunterladen.")); }
  });

  async function rebuild() {
    const payload = {
      title: $("#m-title").value, artist: $("#m-artist").value, album: $("#m-album").value,
      year: $("#m-year").value, genre: $("#m-genre").value,
      mode: ($("#mode-seg button.on") || {}).dataset?.mode || "auto",
      instruments: [$("#o-ghl").checked && "ghl", $("#o-five").checked && "five"].filter(Boolean),
      split_guitar_audio: $("#o-split").checked, include_video: $("#o-video").checked,
      brand_icon: $("#o-icon").checked, style_text: $("#o-style").checked,
      refetch_lyrics: state.refetchLyrics,
    };
    $("#rebuild").hidden = true;
    $("#download").classList.add("busy");
    $("#dl-sub").textContent = "wird neu gebaut … 0 %";
    $("#dl-progress").style.width = "0%";
    stop();
    try {
      await api(`/api/jobs/${state.jobId}/rebuild`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      startPolling();
    } catch (err) {
      toast(err.message);
      $("#download").classList.remove("busy");
    }
  }

  // ------------------------------------------------------------------ Manuelle MusicBrainz-Suche
  const mbDialog = $("#mb-dialog");
  $("#mb-open").addEventListener("click", () => {
    if (!state.jobId) return;
    $("#mb-artist").value = $("#m-artist").value;
    $("#mb-title").value = $("#m-title").value;
    $("#mb-results").innerHTML = "";
    $("#mb-hint").textContent = "Danach werden Infos, Cover und Songtext neu geholt und der Chart neu gebaut.";
    mbDialog.showModal();
    mbSearch();
  });
  $("#mb-close").addEventListener("click", () => mbDialog.close());
  mbDialog.addEventListener("click", (e) => { if (e.target === mbDialog) mbDialog.close(); });
  $("#mb-form").addEventListener("submit", (e) => { e.preventDefault(); mbSearch(); });

  let mbSeq = 0;
  async function mbSearch() {
    const seq = ++mbSeq;
    const list = $("#mb-results");
    list.innerHTML = `<li class="mb-wait"><span class="spin"></span> Suche läuft …</li>`;
    const qs = new URLSearchParams({ artist: $("#mb-artist").value.trim(), title: $("#mb-title").value.trim() });
    try {
      const res = await api(`/api/jobs/${state.jobId}/musicbrainz?${qs}`);
      if (seq !== mbSeq) return;
      list.innerHTML = "";
      if (!res.results.length) {
        list.innerHTML = `<li class="mb-wait">Nichts gefunden. Schreibweise prüfen oder nur den Titel eingeben.</li>`;
        return;
      }
      for (const r of res.results) {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button";
        b.className = "mb-hit" + (r.length_match ? " match" : "");
        const thumb = r.release_id ? `https://coverartarchive.org/release/${r.release_id}/front-250` : "";
        const meta = [r.album, r.year, r.type, r.country].filter(Boolean).map(esc).join(" · ");
        b.innerHTML = `
          <span class="mb-thumb">${thumb ? `<img loading="lazy" alt="" src="${thumb}" onerror="this.remove()">` : ""}</span>
          <span class="mb-text"><b>${esc(r.title)}</b><span>${esc(r.artist)}</span><small>${meta}</small></span>
          <span class="mb-len">${r.length ? fmt(r.length) : ""}${r.length_match ? "<em>passt</em>" : ""}</span>`;
        b.addEventListener("click", () => mbPick(r));
        li.appendChild(b);
        list.appendChild(li);
      }
    } catch (err) {
      if (seq === mbSeq) list.innerHTML = `<li class="mb-wait">${esc(err.message)}</li>`;
    }
  }

  async function mbPick(r) {
    mbDialog.close();
    for (const [k, v] of Object.entries({ title: r.title, artist: r.artist, album: r.album, year: r.year })) {
      $(`#m-${k}`).value = v || "";
    }
    $("#rebuild").hidden = true;
    $("#download").classList.add("busy");
    $("#dl-sub").textContent = "Treffer wird übernommen … 0 %";
    $("#dl-progress").style.width = "0%";
    stop();
    try {
      await api(`/api/jobs/${state.jobId}/identify`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          recording_id: r.recording_id, release_id: r.release_id, release_group_id: r.release_group_id,
          title: r.title, artist: r.artist, album: r.album || "", year: r.year || "",
        }),
      });
      state.dirty = false;
      state.refetchLyrics = false;
      toast("Übernommen – Cover und Songtext werden neu geholt.");
      startPolling();
    } catch (err) {
      toast(err.message);
      $("#download").classList.remove("busy");
    }
  }

  async function uploadCover(file) {
    if (!state.jobId) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api(`/api/jobs/${state.jobId}/cover`, { method: "POST", body: fd });
      const url = `/api/jobs/${state.jobId}/cover?ts=${Date.now()}`;
      $("#cover-img").src = url;
      $("#vinyl-label").style.backgroundImage = `url("${url}")`;
      $("#cover").classList.add("has");
      markDirty();
      toast("Neues Cover übernommen.");
    } catch (err) { toast(err.message); }
  }
  const coverEl = $("#cover");
  coverEl.addEventListener("dragover", (e) => { e.preventDefault(); coverEl.classList.add("drop-ok"); });
  coverEl.addEventListener("dragleave", () => coverEl.classList.remove("drop-ok"));
  coverEl.addEventListener("drop", () => coverEl.classList.remove("drop-ok"));
  coverEl.addEventListener("click", () => {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = "image/*";
    inp.onchange = () => inp.files[0] && uploadCover(inp.files[0]);
    inp.click();
  });

  // ------------------------------------------------------------------ Vorschau: Audio
  const audioMain = $("#audio-main");
  const audioGtr = $("#audio-gtr");
  async function loadAudio(id) {
    const ts = Date.now();
    stop();
    audioMain.src = `/api/jobs/${id}/audio?ts=${ts}`;
    state.hasGuitarStem = !!(state.job && state.job.guitar_audio);
    if (state.hasGuitarStem) audioGtr.src = `/api/jobs/${id}/audio?stem=guitar&ts=${ts}`;
    else audioGtr.removeAttribute("src");
  }
  let idleTime = 0;
  const now = () => (audioMain.src && !isNaN(audioMain.currentTime) && (audioMain.currentTime > 0 || !audioMain.paused))
    ? audioMain.currentTime : idleTime;
  function togglePlay() { audioMain.paused ? play() : stop(); }
  function play() {
    if (!audioMain.src) return;
    if (audioMain.currentTime === 0 && idleTime) audioMain.currentTime = idleTime;
    audioMain.play().catch(() => toast("Wiedergabe wurde vom Browser blockiert – nochmal klicken."));
    if (state.hasGuitarStem) { audioGtr.currentTime = audioMain.currentTime; audioGtr.play().catch(() => {}); }
    body.classList.add("playing");
  }
  function stop() {
    audioMain.pause(); audioGtr.pause();
    body.classList.remove("playing");
  }
  function seek(t) {
    const len = audioMain.duration || (state.chart ? state.chart.beats.at(-1).t : 0);
    t = Math.max(0, Math.min(len || 0, t));
    idleTime = t;
    if (audioMain.src) audioMain.currentTime = t;
    if (state.hasGuitarStem) audioGtr.currentTime = t;
    hits.clear();
  }
  audioMain.addEventListener("ended", stop);
  $("#play").addEventListener("click", play);
  $("#canvas-wrap").addEventListener("click", (e) => { if (e.target.id === "hw") togglePlay(); });

  // Zeitleiste
  const tl = $("#timeline");
  let scrubbing = false;
  const tlSeek = (e) => {
    const rect = $(".tl-track", tl).getBoundingClientRect();
    const f = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    seek(f * (audioMain.duration || 0));
  };
  tl.addEventListener("pointerdown", (e) => { scrubbing = true; tl.setPointerCapture(e.pointerId); tlSeek(e); });
  tl.addEventListener("pointermove", (e) => scrubbing && tlSeek(e));
  tl.addEventListener("pointerup", () => { scrubbing = false; });
  audioMain.addEventListener("loadedmetadata", () => {
    $("#tl-len").textContent = fmt(audioMain.duration);
    drawMarks();
  });

  function drawMarks() {
    const marks = $("#tl-marks");
    marks.innerHTML = "";
    if (!state.chart || !audioMain.duration) return;
    for (const s of state.chart.solos || []) {
      const b = document.createElement("b");
      b.style.left = `${(s.t / audioMain.duration) * 100}%`;
      b.style.width = `${((s.e - s.t) / audioMain.duration) * 100}%`;
      b.title = "Solo";
      marks.appendChild(b);
    }
    for (const s of state.chart.sections) {
      const i = document.createElement("i");
      i.style.left = `${(s.t / audioMain.duration) * 100}%`;
      i.dataset.name = s.name;
      marks.appendChild(i);
    }
  }

  // Instrument / Schwierigkeit
  $$("#inst-seg button").forEach((b) => b.addEventListener("click", () => {
    if (b.disabled) return;
    state.inst = b.dataset.inst;
    $$("#inst-seg button").forEach((x) => x.classList.toggle("on", x === b));
    if (state.job) {
      const notes = (state.job.report || {}).notes || {};
      $("#stats").innerHTML = ["Expert", "Hard", "Medium", "Easy"].map((d) =>
        `<div class="stat"><b>${notes[`${state.inst}/${d}`] ?? "–"}</b><span>${d}</span></div>`).join("");
      renderRating(((state.job.report || {}).rating || {})[state.inst] ?? 0);
    }
    loadChart();
  }));
  $$("#diff-seg button").forEach((b) => b.addEventListener("click", () => {
    state.diff = b.dataset.diff;
    $$("#diff-seg button").forEach((x) => x.classList.toggle("on", x === b));
    loadChart();
  }));

  async function loadChart() {
    if (!state.jobId) return;
    try {
      state.chart = await api(`/api/jobs/${state.jobId}/chart?instrument=${state.inst}&difficulty=${state.diff}`);
      hits.clear();
      if (!audioMain.currentTime) {
        const first = state.chart.notes[0];
        idleTime = first ? Math.max(0, first.t - 1.2) : 0;
      }
      drawMarks();
    } catch (err) { toast(err.message); }
  }

  // ------------------------------------------------------------------ Vorschau: Highway (Canvas)
  const canvas = $("#hw");
  const ctx = canvas.getContext("2d");
  const LOOK = 1.9; // Sekunden Vorschau
  const K = 3.0; // Perspektive
  const P_FAR = 1 / (1 + K);
  const FIVE_COLORS = { G: "#3ddc58", R: "#ff3b4f", Y: "#ffd23d", B: "#3d8bff", O: "#ff8a1f" };
  const hits = new Map(); // Note -> Zeitpunkt des Treffers (für Effekte)
  const particles = [];
  const laneFlash = {};
  let W = 0, H = 0, DPR = 1;

  function resize() {
    const r = canvas.getBoundingClientRect();
    DPR = Math.min(2, window.devicePixelRatio || 1);
    W = r.width; H = r.height;
    canvas.width = Math.round(W * DPR); canvas.height = Math.round(H * DPR);
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  }
  new ResizeObserver(resize).observe(canvas);

  function geom() {
    const strikeY = H * 0.86, horizonY = H * 0.1;
    const width = Math.min(W * 0.78, H * 0.9);
    return { strikeY, horizonY, width, cx: W / 2 };
  }
  function proj(z, u, g) {
    // z: 0 = Schlaglinie, 1 = Horizont; u: -0.5..0.5 quer
    const p = 1 / (1 + K * Math.max(-0.2, z));
    const y = g.horizonY + (g.strikeY - g.horizonY) * ((p - P_FAR) / (1 - P_FAR));
    return { x: g.cx + u * g.width * p, y, s: p };
  }

  function laneInfo() {
    if (state.inst === "ghl") return { n: 3, u: (c) => -0.5 + (c + 0.5) / 3 };
    return { n: 5, u: (c) => -0.5 + (c + 0.5) / 5 };
  }

  function inSP(t) {
    return state.chart && state.chart.star_power.some((s) => t >= s.t - 0.001 && t <= s.e + 0.001);
  }

  function soloAt(t) {
    return state.chart && (state.chart.solos || []).find((s) => t >= s.t - 0.6 && t <= s.e + 0.4);
  }

  function drawHighway(g, t) {
    // Fläche
    const L = laneInfo();
    const a = proj(-0.08, -0.5, g), b = proj(-0.08, 0.5, g), c = proj(1, 0.5, g), d = proj(1, -0.5, g);
    const grad = ctx.createLinearGradient(0, g.horizonY, 0, g.strikeY);
    grad.addColorStop(0, "rgba(20,14,36,0)");
    grad.addColorStop(0.35, "rgba(26,18,46,.85)");
    grad.addColorStop(1, "rgba(34,22,58,.95)");
    ctx.fillStyle = grad;
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.lineTo(c.x, c.y); ctx.lineTo(d.x, d.y); ctx.closePath(); ctx.fill();

    // Star-Power-Glühen der Fläche
    if (inSP(t)) {
      ctx.fillStyle = "rgba(34,230,255,.06)";
      ctx.fill();
    }
    // Solo: Fläche glüht warm, pulsiert leicht im Takt
    if (soloAt(t)) {
      const pulse = 0.5 + 0.5 * Math.cos(t * Math.PI * 2 * ((state.job && state.job.analysis && state.job.analysis.bpm) || 120) / 60);
      const sg = ctx.createLinearGradient(0, g.horizonY, 0, g.strikeY);
      sg.addColorStop(0, "rgba(255,120,40,0)");
      sg.addColorStop(1, `rgba(255,${90 + 40 * pulse},60,${0.07 + 0.05 * pulse})`);
      ctx.fillStyle = sg;
      ctx.fill();
    }

    // Ränder
    const edge = (u, col) => {
      ctx.strokeStyle = col; ctx.lineWidth = 2.5;
      ctx.beginPath();
      const p0 = proj(-0.08, u, g), p1 = proj(1, u, g);
      ctx.moveTo(p0.x, p0.y); ctx.lineTo(p1.x, p1.y); ctx.stroke();
    };
    const edgeGrad = ctx.createLinearGradient(0, g.horizonY, 0, g.strikeY);
    edgeGrad.addColorStop(0, "rgba(255,255,255,0)");
    edgeGrad.addColorStop(1, "rgba(255,255,255,.75)");
    edge(-0.5, edgeGrad); edge(0.5, edgeGrad);
    ctx.lineWidth = 1;
    for (let i = 1; i < L.n; i++) {
      const u = -0.5 + i / L.n;
      const p0 = proj(-0.08, u, g), p1 = proj(1, u, g);
      ctx.strokeStyle = "rgba(255,255,255,.10)";
      ctx.beginPath(); ctx.moveTo(p0.x, p0.y); ctx.lineTo(p1.x, p1.y); ctx.stroke();
    }

    // Taktlinien
    if (state.chart) {
      for (const bt of state.chart.beats) {
        const z = (bt.t - t) / LOOK;
        if (z < -0.08 || z > 1) continue;
        const l = proj(z, -0.5, g), r = proj(z, 0.5, g);
        const fade = 1 - Math.max(0, z - 0.6) / 0.4;
        ctx.strokeStyle = bt.bar ? `rgba(255,255,255,${0.45 * fade})` : `rgba(255,255,255,${0.14 * fade})`;
        ctx.lineWidth = bt.bar ? 2.2 * l.s : 1.2 * l.s;
        ctx.beginPath(); ctx.moveTo(l.x, l.y); ctx.lineTo(r.x, r.y); ctx.stroke();
      }
    }
  }

  function drawStrike(g, t) {
    const L = laneInfo();
    const y = g.strikeY;
    // Schlaglinie
    const l = proj(0, -0.5, g), r = proj(0, 0.5, g);
    ctx.strokeStyle = "rgba(255,255,255,.35)"; ctx.lineWidth = 3;
    ctx.beginPath(); ctx.moveTo(l.x, y); ctx.lineTo(r.x, y); ctx.stroke();
    for (let c = 0; c < L.n; c++) {
      const p = proj(0, L.u(c), g);
      const lw = g.width / L.n;
      if (state.inst === "ghl") {
        for (const [row, dy] of [["B", -0.22], ["W", 0.22]]) {
          const key = `${row}${c + 1}`;
          const fl = Math.max(0, 1 - (t - (laneFlash[key] ?? -9)) / 0.18);
          const w = lw * 0.36, h = lw * 0.2;
          const x = p.x - w / 2, yy = y + dy * lw * 0.6 - h / 2;
          ctx.fillStyle = row === "W" ? `rgba(244,240,255,${0.35 + 0.65 * fl})` : `rgba(15,11,22,.9)`;
          ctx.strokeStyle = row === "W" ? "rgba(255,255,255,.6)" : `rgba(244,240,255,${0.6 + 0.4 * fl})`;
          ctx.lineWidth = 2;
          roundRect(x, yy, w, h, h * 0.35); ctx.fill(); ctx.stroke();
          if (fl > 0) { ctx.shadowColor = "#ff2bd6"; ctx.shadowBlur = 25 * fl; ctx.stroke(); ctx.shadowBlur = 0; }
        }
      } else {
        const col = "GRYBO"[c];
        const fl = Math.max(0, 1 - (t - (laneFlash[col] ?? -9)) / 0.18);
        ctx.strokeStyle = FIVE_COLORS[col]; ctx.lineWidth = 4;
        ctx.fillStyle = `rgba(255,255,255,${0.08 + 0.6 * fl})`;
        ctx.beginPath(); ctx.ellipse(p.x, y, lw * 0.32, lw * 0.13, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        if (fl > 0) { ctx.shadowColor = FIVE_COLORS[col]; ctx.shadowBlur = 30 * fl; ctx.stroke(); ctx.shadowBlur = 0; }
      }
    }
  }

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }

  function laneCols(lanes) {
    // -> [{col, kind}] kind: W/B/five-Farbe/open
    return lanes.map((ln) => {
      if (ln === "open") return { col: -1, kind: "open" };
      if (state.inst === "ghl") return { col: +ln[1] - 1, kind: ln[0] };
      return { col: "GRYBO".indexOf(ln), kind: ln };
    });
  }

  function drawNotes(g, t) {
    if (!state.chart) return;
    const L = laneInfo();
    const lw = g.width / L.n;
    const notes = state.chart.notes;
    // grob suchen
    let lo = 0, hi = notes.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (notes[mid].t + (notes[mid].d || 0) < t - 0.2) lo = mid + 1; else hi = mid; }
    const visible = [];
    for (let i = lo; i < notes.length; i++) {
      const n = notes[i];
      if (n.t - t > LOOK) break;
      visible.push(n);
    }
    // Haltenoten zuerst (liegen unter den Gems)
    for (const n of visible) {
      if (!n.d) continue;
      for (const { col, kind } of laneCols(n.l)) {
        const u = col < 0 ? 0 : L.u(col);
        const z0 = Math.max(0, (n.t - t) / LOOK), z1 = Math.min(1, (n.t + n.d - t) / LOOK);
        if (z1 <= 0 || z0 >= z1) continue;
        const half = (col < 0 ? 0.42 : 0.07) * (lw / g.width);
        const a = proj(z0, u - half, g), b = proj(z0, u + half, g), c = proj(z1, u + half, g), d = proj(z1, u - half, g);
        const colr = sustainColor(kind, n.t);
        ctx.fillStyle = colr;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.lineTo(c.x, c.y); ctx.lineTo(d.x, d.y); ctx.closePath(); ctx.fill();
      }
    }
    // Gems von hinten nach vorne
    for (let i = visible.length - 1; i >= 0; i--) {
      const n = visible[i];
      const z = (n.t - t) / LOOK;
      if (z < -0.06) continue;
      if (z <= 0 && !hits.has(n)) hit(n, g, t);
      if (z < 0) continue;
      const sp = inSP(n.t);
      const cols = laneCols(n.l);
      const fade = z > 0.75 ? 1 - (z - 0.75) / 0.25 : 1;
      ctx.globalAlpha = Math.max(0, fade);
      if (cols[0].kind === "open") {
        const a = proj(z, -0.46, g), b = proj(z, 0.46, g);
        ctx.lineWidth = 9 * a.s; ctx.lineCap = "round";
        ctx.strokeStyle = sp ? "#22e6ff" : "#c79bff";
        ctx.shadowColor = ctx.strokeStyle; ctx.shadowBlur = 16 * a.s;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        ctx.shadowBlur = 0; ctx.lineCap = "butt";
      } else if (state.inst === "ghl") {
        const byCol = {};
        for (const { col, kind } of cols) (byCol[col] = byCol[col] || []).push(kind);
        for (const col in byCol) {
          const p = proj(z, L.u(+col), g);
          drawGhlGem(p.x, p.y, lw * 0.6 * p.s, byCol[col], sp);
        }
      } else {
        for (const { col, kind } of cols) {
          const p = proj(z, L.u(col), g);
          drawFiveGem(p.x, p.y, lw * 0.36 * p.s, FIVE_COLORS[kind], sp);
        }
      }
      ctx.globalAlpha = 1;
    }
  }

  function sustainColor(kind, t) {
    if (inSP(t)) return "rgba(34,230,255,.55)";
    if (kind === "W") return "rgba(244,240,255,.55)";
    if (kind === "B") return "rgba(160,140,200,.55)";
    if (kind === "open") return "rgba(199,155,255,.35)";
    return (FIVE_COLORS[kind] || "#fff") + "99";
  }

  function drawGhlGem(x, y, size, kinds, sp) {
    const w = size, h = size * 0.5;
    const both = kinds.includes("W") && kinds.includes("B");
    ctx.save();
    if (sp) { ctx.shadowColor = "#22e6ff"; ctx.shadowBlur = 18; }
    roundRect(x - w / 2, y - h / 2, w, h, h * 0.45);
    ctx.clip();
    if (both) {
      ctx.fillStyle = "#0f0b16"; ctx.fillRect(x - w / 2, y - h / 2, w / 2, h);
      ctx.fillStyle = "#f4f0ff"; ctx.fillRect(x, y - h / 2, w / 2, h);
    } else if (kinds.includes("W")) {
      const gr = ctx.createLinearGradient(0, y - h / 2, 0, y + h / 2);
      gr.addColorStop(0, "#ffffff"); gr.addColorStop(1, "#bdb4d6");
      ctx.fillStyle = gr; ctx.fillRect(x - w / 2, y - h / 2, w, h);
    } else {
      const gr = ctx.createLinearGradient(0, y - h / 2, 0, y + h / 2);
      gr.addColorStop(0, "#3a3150"); gr.addColorStop(1, "#08060d");
      ctx.fillStyle = gr; ctx.fillRect(x - w / 2, y - h / 2, w, h);
    }
    ctx.restore();
    roundRect(x - w / 2, y - h / 2, w, h, h * 0.45);
    ctx.lineWidth = Math.max(1.5, size * 0.06);
    ctx.strokeStyle = sp ? "#22e6ff" : (kinds.includes("B") ? "#f4f0ff" : "rgba(0,0,0,.4)");
    ctx.stroke();
  }

  function drawFiveGem(x, y, r, color, sp) {
    ctx.save();
    ctx.shadowColor = sp ? "#22e6ff" : color; ctx.shadowBlur = 14 * (r / 20);
    ctx.fillStyle = sp ? "#22e6ff" : color;
    ctx.beginPath(); ctx.ellipse(x, y, r, r * 0.55, 0, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
    ctx.fillStyle = "rgba(255,255,255,.9)";
    ctx.beginPath(); ctx.ellipse(x, y - r * 0.05, r * 0.45, r * 0.22, 0, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = "rgba(0,0,0,.35)"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.ellipse(x, y, r, r * 0.55, 0, 0, Math.PI * 2); ctx.stroke();
  }

  function hit(n, g, t) {
    hits.set(n, t);
    if (audioMain.paused) return; // nur beim Abspielen funkeln
    const L = laneInfo();
    for (const { col, kind } of laneCols(n.l)) {
      const key = state.inst === "ghl" ? (col < 0 ? null : `${kind}${col + 1}`) : kind;
      if (key) laneFlash[key] = t;
      const p = proj(0, col < 0 ? 0 : L.u(col), g);
      const color = state.inst === "ghl" ? (inSP(n.t) ? "#22e6ff" : "#ff2bd6") : (FIVE_COLORS[kind] || "#c79bff");
      for (let i = 0; i < 14; i++) {
        const ang = -Math.PI * (0.1 + 0.8 * Math.random());
        const sp = 120 + Math.random() * 260;
        particles.push({ x: p.x, y: g.strikeY, vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp, life: 0.5 + Math.random() * 0.3, age: 0, color });
      }
    }
  }

  function drawParticles(dt) {
    for (let i = particles.length - 1; i >= 0; i--) {
      const p = particles[i];
      p.age += dt;
      if (p.age > p.life) { particles.splice(i, 1); continue; }
      p.vy += 520 * dt; p.x += p.vx * dt; p.y += p.vy * dt;
      const a = 1 - p.age / p.life;
      ctx.fillStyle = p.color; ctx.globalAlpha = a;
      ctx.fillRect(p.x - 2, p.y - 2, 4, 4);
    }
    ctx.globalAlpha = 1;
  }

  function updateHud(t) {
    if (!state.chart) return;
    const secs = state.chart.sections;
    let cur = "";
    for (const s of secs) { if (s.t <= t + 0.05) cur = s.name; else break; }
    const hs = $("#hud-section");
    if (hs.textContent !== cur) hs.textContent = cur;
    const ph = state.chart.lyrics.find((p) => t >= p.t - 0.4 && t <= p.e + 0.2);
    const hl = $("#hud-lyrics");
    const key = ph ? `${ph.t}:${ph.words.filter((w) => w.t <= t).length}` : "";
    if (hl.dataset.key !== key) {
      hl.dataset.key = key;
      hl.innerHTML = ph ? ph.words.map((w) => `<span class="${w.t <= t ? "sung" : ""}">${esc(w.w.replace(/-$/, ""))}</span>`).join(" ") : "";
    }
    const so = soloAt(t);
    const hsolo = $("#hud-solo");
    if (so) {
      const done = state.chart.notes.filter((n) => n.t >= so.t - 0.001 && n.t <= so.e + 0.001 && n.t <= t).length;
      const txt = done >= so.n && t > so.e ? "SOLO · 100 %" : `SOLO · ${done} / ${so.n}`;
      if (hsolo.textContent !== txt) hsolo.textContent = txt;
      hsolo.hidden = false;
      hsolo.classList.toggle("perfect", t > so.e);
    } else if (!hsolo.hidden) {
      hsolo.hidden = true;
    }
    const len = audioMain.duration || 0;
    if (len) $("#tl-fill").style.width = `${(t / len) * 100}%`;
    $("#tl-now").textContent = fmt(t);
  }

  let last = performance.now();
  function frame(ts) {
    const dt = Math.min(0.05, (ts - last) / 1000);
    last = ts;
    if (body.dataset.screen === "done" && W > 0) {
      const t = now();
      if (state.hasGuitarStem && !audioMain.paused && Math.abs(audioGtr.currentTime - audioMain.currentTime) > 0.06) {
        audioGtr.currentTime = audioMain.currentTime;
      }
      ctx.clearRect(0, 0, W, H);
      const g = geom();
      drawHighway(g, t);
      drawNotes(g, t);
      drawStrike(g, t);
      drawParticles(dt);
      updateHud(t);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  // ------------------------------------------------------------------ Songverwaltung: Ausgabeordner, Liste
  const GUARD = { "X-FretForge": "1" };
  const libDialog = $("#lib-dialog");
  let lib = { configured: false, settings: { output_dir: "", subfolder: "FretForge", auto_save: true }, songs: [], candidates: [], folder: "" };
  const nativePicker = () => window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder;

  function loadLib() {
    return api("/api/library").then((d) => { lib = d; renderLib(); return d; }).catch(() => lib);
  }
  const fmtSize = (b) => b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`;
  const fmtDate = (t) => new Date(t * 1000).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });

  function renderLib() {
    $("#lib-attn").hidden = lib.configured;
    $("#lib-dir").value = lib.settings.output_dir || "";
    $("#lib-sub").value = lib.settings.subfolder ?? "FretForge";
    $("#lib-auto").checked = lib.settings.auto_save !== false;
    $("#lib-pick").hidden = !nativePicker();
    $("#lib-reveal").hidden = !lib.configured;
    $("#lib-chips").innerHTML = (lib.candidates || []).map((c) => `<button type="button" class="chip pick" data-dir="${esc(c)}">${esc(c)}</button>`).join("");
    $$("#lib-chips .pick").forEach((b) => b.addEventListener("click", () => { $("#lib-dir").value = b.dataset.dir; }));
    updateSaveButton(state.job);
    renderLibList();
  }

  function renderLibList() {
    const q = $("#lib-filter").value.trim().toLowerCase();
    const songs = (lib.songs || []).filter((s) => !q || `${s.name} ${s.artist} ${s.album}`.toLowerCase().includes(q));
    $("#lib-count").textContent = lib.configured ? `${lib.songs.length} Song${lib.songs.length === 1 ? "" : "s"} in „${lib.settings.subfolder || "Ausgabeordner"}“` : "Songs";
    const ul = $("#lib-list");
    if (!lib.configured) { ul.innerHTML = "<li class='lib-empty'>Wähle oben deinen Clone-Hero-Songordner. Danach landen fertige Songs direkt dort.</li>"; return; }
    if (!songs.length) { ul.innerHTML = `<li class='lib-empty'>${lib.songs.length ? "Keine Treffer." : "Noch keine Songs in diesem Ordner."}</li>`; return; }
    ul.innerHTML = songs.map((s, i) => `<li class="lib-item" data-i="${i}">
      <div class="lib-thumb">${s.cover ? `<img loading="lazy" alt="" src="/api/library/cover?path=${encodeURIComponent(s.path)}&v=${s.mtime}">` : ""}</div>
      <div class="lib-text"><b>${esc(s.name)}</b><span>${esc(s.artist)}</span>
        <small>${[s.album, s.year, s.ghl ? "6-Bund" : "", s.five ? "5-Bund" : "", s.lyrics ? "Text" : "", fmtSize(s.size), fmtDate(s.mtime), s.ours ? "" : "nicht von FretForge"].filter(Boolean).map(esc).join(" · ")}</small></div>
      <div class="lib-actions"><button class="btn ghost small" data-act="show" type="button">Zeigen</button>
        <button class="btn ghost small danger" data-act="del" type="button">Löschen</button></div></li>`).join("");
    $$("#lib-list .lib-item").forEach((li) => {
      const s = songs[Number(li.dataset.i)];
      $('[data-act="show"]', li).addEventListener("click", () => api("/api/library/reveal", { method: "POST", headers: { ...GUARD, "Content-Type": "application/json" }, body: JSON.stringify({ path: s.path }) }).catch((e) => toast(String(e.message || e))));
      $('[data-act="del"]', li).addEventListener("click", async () => {
        if (!confirm(`„${s.artist ? s.artist + " – " : ""}${s.name}“ aus dem Ordner löschen?\n\nDie Datei wird endgültig entfernt.`)) return;
        try { lib = await api("/api/library/song?path=" + encodeURIComponent(s.path), { method: "DELETE", headers: GUARD }); renderLib(); toast("Gelöscht."); }
        catch (e) { toast(String(e.message || e)); }
      });
    });
  }
  $("#lib-filter").addEventListener("input", renderLibList);

  function openLib() {
    if (!libDialog.open) libDialog.showModal();
    $("#lib-msg").textContent = "";
    loadLib();
  }
  $("#lib-open").addEventListener("click", openLib);
  $("#lib-close").addEventListener("click", () => libDialog.close());
  libDialog.addEventListener("click", (e) => { if (e.target === libDialog) libDialog.close(); });
  $("#lib-pick").addEventListener("click", async () => {
    try { const d = await window.pywebview.api.pick_folder($("#lib-dir").value); if (d) $("#lib-dir").value = d; } catch (_) { /* abgebrochen */ }
  });
  $("#lib-apply").addEventListener("click", async () => {
    const msg = $("#lib-msg");
    try {
      lib = await api("/api/library/settings", { method: "POST", headers: { ...GUARD, "Content-Type": "application/json" },
        body: JSON.stringify({ output_dir: $("#lib-dir").value, subfolder: $("#lib-sub").value, auto_save: $("#lib-auto").checked }) });
      renderLib();
      msg.textContent = "Gespeichert.";
      if (state.batch) updateBatchSummary();
    } catch (e) { msg.textContent = String(e.message || e); }
  });
  $("#lib-reveal").addEventListener("click", () => api("/api/library/reveal", { method: "POST", headers: { ...GUARD, "Content-Type": "application/json" }, body: "{}" }).catch((e) => toast(String(e.message || e))));

  function updateSaveButton(job) {
    const b = $("#save-lib");
    if (!b) return;
    if (!lib.configured) { b.textContent = "📁 Ordner wählen & speichern"; return; }
    if (job && job.saved && !job.saved_stale) b.textContent = "✓ Gespeichert · im Ordner zeigen";
    else if (job && job.saved) b.textContent = "Änderungen in Clone Hero speichern";
    else b.textContent = "In Clone Hero speichern";
  }
  $("#save-lib").addEventListener("click", async () => {
    const job = state.job;
    if (!lib.configured) return openLib();
    if (!job) return;
    try {
      if (job.saved && !job.saved_stale) {
        await api("/api/library/reveal", { method: "POST", headers: { ...GUARD, "Content-Type": "application/json" }, body: JSON.stringify({ path: job.saved }) });
        return;
      }
      if (state.dirty) { await rebuild(); }
      const r = await api(`/api/jobs/${state.jobId}/save`, { method: "POST", headers: GUARD });
      state.job = await api(`/api/jobs/${state.jobId}`);
      updateSaveButton(state.job);
      toast(`Gespeichert: ${r.name}`);
    } catch (e) { toast(String(e.message || e)); }
  });
  loadLib();

  // ------------------------------------------------------------------ Stapel: mehrere Songs gleichzeitig
  state.batch = null;

  function handleFiles(files) {
    files = files.filter((f) => f && f.size > 0);
    if (!files.length) return;
    if (files.length === 1 && !state.batch) return upload(files[0]);
    addToBatch(files);
  }

  function overallPct(job) {
    if (job.stage === "done") return 100;
    if (job.stage === "queued") return 0;
    const step = stepFor(job);
    let frac = job.progress;
    if (job.stage === "analyzing") {
      const ranges = { read: [0, .1], split: [.1, .55], beat: [.55, .65], notes: [.65, 1] };
      const [a, b] = ranges[step] || [0, 1];
      frac = (job.progress - a) / (b - a);
    }
    frac = Math.max(0, Math.min(1, frac || 0));
    let before = 0;
    for (let i = 0; i < STEPS.indexOf(step); i++) before += STEP_WEIGHT[STEPS[i]];
    return Math.floor(100 * Math.min(1, (before + STEP_WEIGHT[step] * frac) / WEIGHT_SUM));
  }

  function addToBatch(files) {
    if (!state.batch) {
      state.batch = { items: [], timer: null, uploading: false };
      api("/api/settings").then(renderSettings).catch(() => {});
    }
    const mode = ($("input[name=mode]:checked") || {}).value || "auto";
    for (const file of files) {
      const item = { file, mode, name: file.name, id: null, status: "upload", pct: 0, msg: "Wartet auf Upload …", job: null, el: null };
      state.batch.items.push(item);
      item.el = makeRow(item);
      $("#batch-list").appendChild(item.el);
    }
    screen("batch");
    updateBatchSummary();
    runUploads();
    if (!state.batch.timer) state.batch.timer = setInterval(pollBatch, 1000);
  }

  function makeRow(item) {
    const li = document.createElement("li");
    li.className = "brow";
    li.innerHTML = `<div class="brow-main"><div class="brow-name"></div><div class="brow-msg"></div>
      <div class="brow-bar"><i></i></div></div><div class="brow-pct"></div><div class="brow-actions"></div>`;
    li.querySelector(".brow-name").textContent = item.name;
    return li;
  }

  function paintRow(item) {
    const li = item.el;
    li.dataset.status = item.status;
    const m = item.job ? item.job.meta : null;
    $(".brow-name", li).textContent = item.status === "done" && m && (m.title || m.artist)
      ? `${m.artist ? m.artist + " – " : ""}${m.title}` : item.name;
    $(".brow-msg", li).textContent = item.status === "done"
      ? (item.job && item.job.saved ? "Fertig · in Clone Hero gespeichert ✓" : "Fertig") : item.msg;
    $(".brow-bar i", li).style.width = `${item.pct}%`;
    $(".brow-pct", li).textContent = item.status === "error" ? "!" : item.status === "done" ? "✓" : `${item.pct} %`;
    const act = $(".brow-actions", li);
    if (item.status === "done" && !act.dataset.done) {
      act.dataset.done = "1";
      act.innerHTML = `<button class="btn ghost small" type="button">Ansehen</button>
        <a class="btn small" href="/api/jobs/${item.id}/download">.sng</a>`;
      $("button", act).addEventListener("click", () => openFromBatch(item));
    } else if (item.status === "error" && !act.dataset.err) {
      act.dataset.err = "1";
      act.innerHTML = `<button class="btn ghost small" type="button">Fehlerbericht</button>`;
      $("button", act).addEventListener("click", () => {
        let box = $(".brow-report", li);
        if (!box) {
          box = document.createElement("div");
          box.className = "brow-report";
          box.innerHTML = `<pre></pre><button class="btn ghost small" type="button">Kopieren</button>`;
          $("pre", box).textContent = item.report || item.msg;
          $("button", box).addEventListener("click", () => copyText(item.report || item.msg));
          li.appendChild(box);
        } else box.remove();
      });
    }
  }

  function updateBatchSummary() {
    const items = state.batch ? state.batch.items : [];
    const done = items.filter((i) => i.status === "done");
    const failed = items.filter((i) => i.status === "error");
    $("#batch-title").textContent = `${items.length} Song${items.length === 1 ? "" : "s"} · ${done.length} fertig` +
      (failed.length ? ` · ${failed.length} fehlgeschlagen` : "");
    const total = items.length ? Math.floor(items.reduce((a, i) => a + (i.status === "error" ? 100 : i.pct), 0) / items.length) : 0;
    $("#batch-fill").style.width = `${total}%`;
    $("#batch-pct").textContent = `${total} %`;
    $("#batch-meter").setAttribute("aria-valuenow", total);
    const zip = $("#batch-zip");
    zip.hidden = done.length < 2;
    zip.href = `/api/batch.zip?ids=${done.map((i) => i.id).join(",")}`;
    zip.textContent = `Alle ${done.length} fertigen als ZIP laden`;
    const sv = $("#batch-save");
    const unsaved = done.filter((i) => !(i.job && i.job.saved));
    sv.hidden = !done.length || !unsaved.length;
    sv.textContent = lib.configured ? `${unsaved.length} in Clone Hero speichern` : "Ordner wählen & speichern";
  }

  async function runUploads() {
    const b = state.batch;
    if (!b || b.uploading) return;
    b.uploading = true;
    try {
      for (const item of b.items) {
        if (item.status !== "upload" || item.started) continue;
        item.started = true;
        await uploadItem(item);
      }
    } finally { b.uploading = false; }
    if (b.items.some((i) => i.status === "upload" && !i.started)) runUploads();
  }

  function uploadItem(item) {
    return new Promise((resolve) => {
      const fd = new FormData();
      fd.append("file", item.file);
      fd.append("mode", item.mode);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/jobs");
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) { item.pct = Math.round(8 * e.loaded / e.total); item.msg = `Wird hochgeladen … ${Math.round(100 * e.loaded / e.total)} %`; paintRow(item); }
      };
      const bad = (msg) => { item.status = "error"; item.msg = msg; paintRow(item); updateBatchSummary(); resolve(); };
      xhr.onload = () => {
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch (_) { /* leer */ }
        if (xhr.status >= 300) return bad(data.detail || "Upload fehlgeschlagen");
        item.id = data.id;
        item.status = "run";
        item.msg = "Wartet auf freien Platz …";
        item.file = null; // Speicher freigeben
        paintRow(item);
        resolve();
      };
      xhr.onerror = () => bad("Verbindung zum Server verloren.");
      xhr.send(fd);
    });
  }

  async function pollBatch() {
    const b = state.batch;
    if (!b) return;
    const active = b.items.filter((i) => i.id && (i.status === "run"));
    await Promise.all(active.map(async (item) => {
      try {
        const job = await api(`/api/jobs/${item.id}`);
        item.job = job;
        if (job.stage === "error") { item.status = "error"; item.msg = job.error || "Unbekannter Fehler"; item.report = job.report; }
        else if (job.stage === "done") { item.status = "done"; item.pct = 100; }
        else { item.pct = Math.max(item.pct, overallPct(job)); item.msg = job.message || ""; }
        paintRow(item);
      } catch (_) { /* nächster Versuch */ }
    }));
    updateBatchSummary();
    if (!b.items.some((i) => i.status === "upload" || i.status === "run")) { clearInterval(b.timer); b.timer = null; }
  }

  function openFromBatch(item) {
    clearInterval(state.poll);
    state.jobId = item.id;
    state.job = item.job;
    state.dirty = false;
    $("#again").textContent = "← Zur Stapel-Liste";
    showResult(item.job);
  }

  async function backToBatch() {
    clearInterval(state.poll);
    const b = state.batch;
    if (!b) return goHome();
    const item = b.items.find((i) => i.id === state.jobId);
    if (item) {
      try { item.job = await api(`/api/jobs/${item.id}`); } catch (_) { /* egal */ }
      if (item.job && item.job.stage === "done") { item.pct = 100; paintRow(item); }
    }
    state.jobId = null;
    screen("batch");
    updateBatchSummary();
  }

  $("#batch-add").addEventListener("click", () => fileInput.click());
  $("#batch-save").addEventListener("click", async () => {
    if (!lib.configured) return openLib();
    const ids = state.batch.items.filter((i) => i.status === "done").map((i) => i.id);
    try {
      const r = await api("/api/batch/save", { method: "POST", headers: { ...GUARD, "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
      toast(`${r.saved} Song${r.saved === 1 ? "" : "s"} in Clone Hero gespeichert.`);
      for (const item of state.batch.items) if (item.status === "done") { item.job = await api(`/api/jobs/${item.id}`); paintRow(item); }
      updateBatchSummary();
    } catch (e) { toast(String(e.message || e)); }
  });
  $("#batch-end").addEventListener("click", () => {
    if (!confirm("Stapel beenden? Nicht heruntergeladene Songs gehen verloren.")) return;
    const b = state.batch;
    clearInterval(b && b.timer);
    (b ? b.items : []).forEach((i) => { if (i.id) fetch(`/api/jobs/${i.id}`, { method: "DELETE" }).catch(() => {}); });
    state.batch = null;
    $("#batch-list").innerHTML = "";
    $("#again").textContent = "＋ Nächster Song";
    goHome();
  });

  function renderSettings(s) {
    $("#par-sel").value = String(s.parallel);
    $("#par-hint").textContent = `So viele Songs werden gleichzeitig getrennt. ` +
      (s.ram_gb ? `Dein Rechner hat ${s.ram_gb} GB Arbeitsspeicher, empfohlen: bis zu ${s.suggested}. ` : "") +
      `Jede Trennung braucht mehrere GB. Auf dem Prozessor bringt mehr als 2 kaum Zeitgewinn, mit Grafikkarte mehr.`;
  }
  $("#par-sel").addEventListener("change", () => {
    api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ parallel: Number($("#par-sel").value) }) }).then(renderSettings).catch((e) => toast(String(e.message || e)));
  });

  // ------------------------------------------------------------------ Version, Neuigkeiten, Update, Protokoll
  const infoDialog = $("#info-dialog");
  const download = (name, text) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };
  const copyText = (text) => (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject())
    .then(() => toast("Kopiert."), () => toast("Kopieren nicht möglich – bitte Text markieren."));
  $("#report-copy").addEventListener("click", () => copyText($("#report-text").textContent));
  $("#report-save").addEventListener("click", () => download("fretforge-fehlerbericht.txt", $("#report-text").textContent));
  $("#log-copy").addEventListener("click", () => copyText($("#log-text").textContent));
  $("#log-save").addEventListener("click", () => download("fretforge-protokoll.txt", $("#log-text").textContent));

  function loadLog() {
    $("#log-text").textContent = "…";
    api("/api/log").then((r) => { $("#log-text").textContent = r.report; })
      .catch(() => { $("#log-text").textContent = "Server nicht erreichbar."; });
  }
  $("#log-refresh").addEventListener("click", loadLog);

  function showTab(name) {
    document.querySelectorAll(".info-dialog .tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === name));
    ["news", "update", "log"].forEach((n) => { $("#tab-" + n).hidden = n !== name; });
    if (name === "log") loadLog();
    if (name === "update") renderUpdate(true);
  }
  document.querySelectorAll(".info-dialog .tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  $("#info-close").addEventListener("click", () => infoDialog.close());
  infoDialog.addEventListener("click", (e) => { if (e.target === infoDialog) infoDialog.close(); });
  function openInfo(tab = "news") {
    $("#info-title").textContent = state.buildLabel || "Info";
    if (!infoDialog.open) infoDialog.showModal();
    showTab(tab);
    localStorage.setItem("ff-seen-build", String(state.build || 0));
  }
  $("#info-open").addEventListener("click", () => openInfo("news"));
  $("#update-pill").addEventListener("click", () => openInfo("update"));

  const mdLite = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`(.+?)`/g, "<code>$1</code>");
  api("/api/changelog").then((c) => {
    $("#tab-news").innerHTML = (c.entries || []).map((e, i) =>
      `<section class="news${i === 0 ? " first" : ""}"><h4>${esc(e.title)}</h4><ul>${e.items.map((x) => `<li>${mdLite(x)}</li>`).join("")}</ul></section>`
    ).join("") || "<p class='mb-hint'>Noch keine Einträge.</p>";
  }).catch(() => { $("#tab-news").textContent = "Neuigkeiten konnten nicht geladen werden."; });

  let updateInfo = null;
  function renderUpdate(force) {
    const box = $("#tab-update");
    box.innerHTML = "<p class='mb-hint'>Suche nach Updates …</p>";
    api("/api/update" + (force ? "?force=true" : "")).then((u) => {
      updateInfo = u;
      const notes = u.notes ? `<pre class="logbox">${esc(u.notes)}</pre>` : "";
      if (u.available) {
        box.innerHTML = `<p><b>Build ${u.latest}</b> ist verfügbar (du hast Build ${u.current}).` +
          (u.size ? ` Download etwa ${Math.round(u.size / 1048576)} MB.` : "") + `</p>${notes}` +
          (u.can_install
            ? `<button class="btn big" id="upd-go" type="button"><span class="btn-progress" id="upd-bar"></span><span id="upd-label">Jetzt aktualisieren</span></button>
               <p class="mb-hint">FretForge lädt das Update, schließt sich, installiert und startet neu. Deine Songs bleiben erhalten.</p>`
            : `<a class="btn" href="${esc(u.page)}" target="_blank" rel="noopener">Release-Seite öffnen</a>
               <p class="mb-hint">Automatisch installieren geht nur in der installierten Windows-App.</p>`);
        const go = $("#upd-go");
        if (go) go.addEventListener("click", startUpdate);
      } else if (u.error) {
        box.innerHTML = `<p>Update-Prüfung nicht möglich.</p><p class="mb-hint">${esc(u.error)}</p>
          <a class="btn ghost" href="${esc(u.page)}" target="_blank" rel="noopener">Release-Seite öffnen</a>`;
      } else {
        box.innerHTML = `<p>Du bist auf dem neuesten Stand${u.current ? ` (Build ${u.current})` : ""}.</p>`;
      }
    }).catch(() => { box.innerHTML = "<p>Update-Prüfung nicht möglich.</p>"; }).finally(addOfflineBox);
  }

  // Update ohne Internet: heruntergeladene FretForge-Setup.exe auswählen
  function addOfflineBox() {
    const box = $("#tab-update");
    const wrap = document.createElement("div");
    wrap.className = "offline-box";
    wrap.innerHTML = `<h4>Ohne Internet aktualisieren</h4>
      <p class="mb-hint">Lade die neue <code>FretForge-Setup.exe</code> auf einem anderen Rechner herunter, kopiere sie hierher und wähle sie aus.
      Deinstallieren ist nicht nötig, deine Einstellungen bleiben. Es werden nur neuere Versionen eingespielt.</p>
      <button class="btn ghost" id="upd-file" type="button">Setup-Datei wählen …</button>
      <input type="file" id="upd-file-in" accept=".exe" hidden>
      <p class="mb-hint" id="upd-file-msg"></p>`;
    box.appendChild(wrap);
    const input = $("#upd-file-in");
    $("#upd-file").addEventListener("click", () => input.click());
    input.addEventListener("change", () => {
      const f = input.files[0];
      if (!f) return;
      const msg = $("#upd-file-msg");
      if (!confirm(`„${f.name}“ jetzt installieren? FretForge schließt sich dabei und startet neu.\n\nNimm nur Installer aus deiner eigenen, vertrauenswürdigen Quelle.`)) { input.value = ""; return; }
      msg.textContent = "Datei wird übertragen …";
      const fd = new FormData();
      fd.append("file", f);
      api("/api/update/file", { method: "POST", body: fd, headers: { "X-FretForge": "1" } })
        .then((r) => { msg.textContent = `Build ${r.build} wird installiert. FretForge startet gleich neu …`; })
        .catch((e) => { msg.textContent = String(e.message || e); input.value = ""; });
    });
  }

  function startUpdate() {
    const btn = $("#upd-go");
    btn.disabled = true;
    btn.classList.add("busy");
    api("/api/update/install", { method: "POST", headers: { "X-FretForge": "1" } }).then(() => {
      const t = setInterval(() => {
        api("/api/update/status").then((s) => {
          $("#upd-bar").style.width = Math.round((s.progress || 0) * 100) + "%";
          $("#upd-label").textContent = s.stage === "error" ? s.error : `${s.message} ${Math.round((s.progress || 0) * 100)} %`;
          if (s.stage === "error") { clearInterval(t); btn.disabled = false; btn.classList.remove("busy"); }
        }).catch(() => { clearInterval(t); $("#upd-label").textContent = "FretForge startet neu …"; });
      }, 700);
    }).catch((e) => { btn.disabled = false; btn.classList.remove("busy"); $("#upd-label").textContent = String(e.message || e); });
  }

  api("/api/health").then((h) => {
    const b = h.build || {};
    state.build = b.build || 0;
    state.buildLabel = b.label || "";
    $("#build-label").textContent = b.build ? `Build ${b.build}` : "Info";
    $("#info-open").title = `${b.label || ""} – Neuigkeiten, Update, Protokoll`;
    // nach einem Update einmal die Neuigkeiten zeigen
    const seen = Number(localStorage.getItem("ff-seen-build") || 0);
    if (state.build && seen && state.build > seen) setTimeout(() => openInfo("news"), 600);
    if (!seen) localStorage.setItem("ff-seen-build", String(state.build));
    if (b.build) api("/api/update").then((u) => {
      if (u.available) {
        const pill = $("#update-pill");
        pill.hidden = false;
        pill.textContent = `Update: Build ${u.latest}`;
      }
    }).catch(() => {});
  }).catch(() => {});
})();
