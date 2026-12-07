import * as pdfjs from "/static/pdfjs/pdf.min.mjs";
pdfjs.GlobalWorkerOptions.workerSrc = "/static/pdfjs/pdf.worker.min.mjs";

const $ = (id) => document.getElementById(id);
const state = { file: null, doc: null, pages: [], box: null /* {page, x1,y1,x2,y2} in PDF points */, blobUrl: null, busy: false };
const MIN_PT = 10;

function setStatus(text, kind = "") { const s = $("status"); s.textContent = text; s.className = kind; }

function updateSignEnabled() {
  const visibleOk = !$("visible").checked || state.box;
  $("sign").disabled = state.busy || !(state.doc && $("cert").value && visibleOk);
}

async function api(path, opts) {
  let resp;
  try { resp = await fetch(path, opts); } catch { throw new Error("Cannot reach the server. Is it still running?"); }
  if (!resp.ok) {
    let msg = `Server error (${resp.status})`;
    try { msg = (await resp.json()).error || msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  return resp;
}

// ---- certificates ----
async function loadCerts() {
  const sel = $("cert");
  sel.innerHTML = "";
  try {
    const { certs } = await (await api("/api/certs")).json();
    state.certs = certs;
    if (!certs.length) { setStatus("No certificates found on the token.", "err"); updateSignEnabled(); return; }
    certs.sort((a, b) => a.is_ca - b.is_ca);
    for (const c of certs) {
      const o = document.createElement("option");
      o.value = c.label; o.textContent = c.subject + (c.is_ca ? " (CA)" : "");
      sel.append(o);
    }
  } catch (e) {
    setStatus(e.message, "err");
  }
  updateSignEnabled();
}

// ---- PDF rendering ----
function clearViewer(msg) { $("viewer").innerHTML = `<div class="empty">${msg}</div>`; state.pages = []; }

async function openFile(file) {
  if (!file) return;
  if (file.size > 100 * 1048576) return setStatus("PDF is larger than 100 MB.", "err");
  setStatus(""); resetResult(); state.box = null; renderPosInfo();
  const buf = await file.arrayBuffer();
  try {
    state.doc = await pdfjs.getDocument({ data: buf.slice(0) }).promise;
  } catch (e) {
    state.doc = null; state.file = null;
    clearViewer("This file could not be read as a PDF.");
    $("file-label").textContent = "Choose a PDF or drop it here"; $("drop").classList.remove("has");
    setStatus(e.name === "PasswordException" ? "Encrypted PDFs are not supported." : "Not a readable PDF.", "err");
    return updateSignEnabled();
  }
  state.file = file;
  $("file-label").textContent = `${file.name} (${state.doc.numPages} page${state.doc.numPages > 1 ? "s" : ""})`;
  $("drop").classList.add("has");
  await renderAll();
  updateSignEnabled();
}

async function renderAll() {
  if (!state.doc) return;
  const viewer = $("viewer"); viewer.innerHTML = ""; state.pages = [];
  const zoom = $("zoom").value, avail = viewer.clientWidth - 36 - 18;
  const first = await state.doc.getPage(1);
  const w1 = first.getViewport({ scale: 1 }).width;
  const scale = zoom === "fit" ? Math.max(0.3, avail / w1) : Number(zoom);
  const io = new IntersectionObserver((entries) => {
    for (const en of entries) if (en.isIntersecting) { io.unobserve(en.target); renderPage(en.target._p); }
  }, { root: viewer, rootMargin: "600px" });
  for (let i = 1; i <= state.doc.numPages; i++) {
    const page = await state.doc.getPage(i);
    const viewport = page.getViewport({ scale });  // includes the page /Rotate
    const div = document.createElement("div");
    div.className = "page"; div.style.width = `${viewport.width}px`; div.style.height = `${viewport.height}px`;
    const canvas = document.createElement("canvas");
    const overlay = document.createElement("div"); overlay.className = "overlay";
    const label = document.createElement("div"); label.className = "label"; label.textContent = `Page ${i}`;
    div.append(canvas, overlay, label); viewer.append(div);
    const p = { index: i, page, viewport, div, canvas, overlay, rendered: false, boxEl: null };
    div._p = p; state.pages.push(p); attachDraw(p); io.observe(div);
  }
  $("page-info").textContent = `${state.doc.numPages} page${state.doc.numPages > 1 ? "s" : ""}`;
  drawBox();
}

async function renderPage(p) {
  if (p.rendered) return; p.rendered = true;
  const dpr = window.devicePixelRatio || 1;
  p.canvas.width = Math.floor(p.viewport.width * dpr); p.canvas.height = Math.floor(p.viewport.height * dpr);
  await p.page.render({ canvasContext: p.canvas.getContext("2d"), viewport: p.viewport,
                        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null }).promise;
}

// ---- rectangle drawing: canvas px -> PDF user space via the viewport (handles /Rotate and crop offset) ----
function attachDraw(p) {
  let start = null, tmp = null;
  const pos = (e) => { const r = p.overlay.getBoundingClientRect();
    return [Math.min(Math.max(e.clientX - r.left, 0), r.width), Math.min(Math.max(e.clientY - r.top, 0), r.height)]; };
  p.overlay.addEventListener("pointerdown", (e) => {
    if (!$("visible").checked || e.button !== 0) return;
    p.overlay.setPointerCapture(e.pointerId); start = pos(e);
    tmp = document.createElement("div"); tmp.className = "sigbox"; p.div.append(tmp);
  });
  p.overlay.addEventListener("pointermove", (e) => {
    if (!start) return; const [x, y] = pos(e);
    Object.assign(tmp.style, { left: Math.min(x, start[0]) + "px", top: Math.min(y, start[1]) + "px",
      width: Math.abs(x - start[0]) + "px", height: Math.abs(y - start[1]) + "px" });
  });
  const end = (e) => {
    if (!start) return; const [x, y] = pos(e); const s = start; start = null; tmp.remove(); tmp = null;
    const [ax, ay] = p.viewport.convertToPdfPoint(s[0], s[1]);
    const [bx, by] = p.viewport.convertToPdfPoint(x, y);
    const box = { page: p.index, x1: Math.min(ax, bx), y1: Math.min(ay, by), x2: Math.max(ax, bx), y2: Math.max(ay, by) };
    if (box.x2 - box.x1 < MIN_PT || box.y2 - box.y1 < MIN_PT) {
      setStatus("Rectangle too small; drag a larger area.", "err"); return; }
    setStatus(""); state.box = box; resetResult(); drawBox(); renderPosInfo(); updateSignEnabled();
  };
  p.overlay.addEventListener("pointerup", end);
  p.overlay.addEventListener("pointercancel", () => { if (tmp) tmp.remove(); start = tmp = null; });
}

function drawBox() {
  for (const p of state.pages) { p.boxEl?.remove(); p.boxEl = null; }
  const b = state.box; if (!b) return;
  const p = state.pages[b.page - 1]; if (!p) return;
  const [x1, y1, x2, y2] = p.viewport.convertToViewportRectangle([b.x1, b.y1, b.x2, b.y2]);
  const el = document.createElement("div"); el.className = "sigbox";
  Object.assign(el.style, { left: Math.min(x1, x2) + "px", top: Math.min(y1, y2) + "px",
    width: Math.abs(x2 - x1) + "px", height: Math.abs(y2 - y1) + "px" });
  el.innerHTML = "<span>Signature</span>"; p.div.append(el); p.boxEl = el;
}

function renderPosInfo() {
  const b = state.box;
  $("clear").hidden = !b;
  $("pos-info").textContent = b ? `Page ${b.page}, ${Math.round(b.x2 - b.x1)} x ${Math.round(b.y2 - b.y1)} pt at ` +
    `(${Math.round(b.x1)}, ${Math.round(b.y1)}) from bottom-left` : "";
  $("env-wrap").hidden = !b;
  if (b) $("env-line").value = envLines(b);
}
// Same format as HYP_PAGE / HYP_BOX (x,y,w,h in points from the bottom-left, page 1-based)
const num = (v) => String(Math.round(v * 10) / 10);
function envLines(b) {
  return `HYP_PAGE=${b.page}\nHYP_BOX=${[b.x1, b.y1, b.x2 - b.x1, b.y2 - b.y1].map(num).join(",")}`;
}
$("copy").addEventListener("click", async () => {
  const ta = $("env-line"), text = ta.value;
  try { await navigator.clipboard.writeText(text); }
  catch { ta.focus(); ta.select(); document.execCommand("copy"); }
  $("copy").textContent = "Copied"; setTimeout(() => { $("copy").textContent = "Copy"; }, 1500);
});

// ---- signing ----
function resetResult() {
  $("download").hidden = true;
  if (state.blobUrl) { URL.revokeObjectURL(state.blobUrl); state.blobUrl = null; }
}

async function sign() {
  const visible = $("visible").checked;
  if (!state.doc || !$("cert").value) return;
  if (visible && !state.box) return setStatus("Draw the signature rectangle on the page first.", "err");
  if (!$("pin").value) return setStatus("Enter the token PIN.", "err");
  const fd = new FormData();
  fd.append("pdf", state.file, state.file.name);
  fd.append("cert_label", $("cert").value); fd.append("pin", $("pin").value);
  fd.append("reason", $("reason").value); fd.append("location", $("location").value);
  fd.append("visible", visible ? "true" : "false");
  fd.append("page", visible ? state.box.page : state.doc.numPages);
  if (visible) for (const k of ["x1", "y1", "x2", "y2"]) fd.append(k, state.box[k]);
  state.busy = true; resetResult(); updateSignEnabled(); setStatus("Signing... keep the token plugged in.", "busy");
  try {
    const blob = await (await api("/api/sign", { method: "POST", body: fd })).blob();
    state.blobUrl = URL.createObjectURL(blob);
    const a = $("download"); a.href = state.blobUrl;
    a.download = state.file.name.replace(/\.pdf$/i, "") + "-signed.pdf"; a.hidden = false;
    setStatus("Signed. Download the file below.", "ok");
  } catch (e) {
    setStatus(e.message, "err");
  } finally {
    $("pin").value = ""; state.busy = false; updateSignEnabled();  // the PIN is never kept
  }
}

// ---- wiring ----
$("file").addEventListener("change", (e) => openFile(e.target.files[0]));
const drop = $("drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); openFile(e.dataTransfer.files[0]); });
$("cert").addEventListener("change", () => { resetResult(); updateSignEnabled(); });
$("refresh").addEventListener("click", loadCerts);
$("clear").addEventListener("click", () => { state.box = null; drawBox(); renderPosInfo(); updateSignEnabled(); });
$("zoom").addEventListener("change", renderAll);
$("sign").addEventListener("click", sign);
$("pin").addEventListener("keydown", (e) => { if (e.key === "Enter" && !$("sign").disabled) sign(); });
$("visible").addEventListener("change", () => {
  const v = $("visible").checked; document.body.classList.toggle("invisible", !v);
  $("pos-section").style.opacity = v ? 1 : 0.5;
  $("pos-hint").textContent = v ? "Drag a rectangle on the page where the signature should appear."
    : "Invisible signature: it is added to the last page without a visible box.";
  updateSignEnabled();
});
let t; window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => $("zoom").value === "fit" && renderAll(), 250); });

(async () => {
  try {
    const info = await (await api("/api/info")).json();
    $("mock-badge").hidden = !info.mock;
    $("reason").value = info.reason; $("location").value = info.location;
    $("visible").checked = info.visible; $("visible").dispatchEvent(new Event("change"));
    if (info.pin_configured) $("pin").placeholder = "optional: server has a PIN configured";
  } catch (e) { setStatus(e.message, "err"); }
  loadCerts();
})();
