/* Screening PMW — UPAPKK. Vanilla JS, tanpa build. Semua teks dinamis di-escape (isi proposal = data tak tepercaya). */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 1 });
const fmt = (n) => (n == null ? "–" : nf.format(n));
const fdate = (s) => { try { return new Date(s).toLocaleString("id-ID", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }); } catch { return s; } };

const VERDICT_ORDER = ["layak", "pertimbangkan", "verifikasi", "tidak_layak", "diskualifikasi", "gagal"];
const ACCENTS = { makanan_minuman: "#c9a227", jasa_perdagangan: "#3a9d9a", teknologi_inovatif: "#3f7cac", industri_kreatif: "#7bae7f", industri_budidaya: "#8f6bd1" };
let META = null;
let pollTimer = null;
let ui = { filter: "semua", files: [] };

/* ------------------------------------------------------------------ API */
async function api(path, opts = {}) {
  const res = await fetch("/api" + path, opts);
  if (!res.ok) {
    let msg = `Permintaan gagal (${res.status})`;
    try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(msg);
  }
  return res.headers.get("content-type")?.includes("json") ? res.json() : res;
}
const jpost = (path, body, method = "POST") => api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), err ? 7000 : 3800);
}

function confirmDialog(title, text, okLabel = "Hapus") {
  return new Promise((resolve) => {
    const d = $("#dlg");
    d.innerHTML = `<h3>${esc(title)}</h3><p>${esc(text)}</p>
      <div class="actions"><button class="btn ghost" value="no">Batal</button><button class="btn danger" value="yes">${esc(okLabel)}</button></div>`;
    d.onclose = () => resolve(d.returnValue === "yes");
    $$("button", d).forEach((b) => b.addEventListener("click", () => d.close(b.value)));
    d.returnValue = "no";
    d.showModal();
  });
}

/* ------------------------------------------------------------------ helpers tampilan */
const catLabel = (k) => META.categories.find((c) => c.key === k)?.label || k;
const verdictLabel = (v) => META.verdicts[v] || v;
const critColor = (k) => META.criteria.find((c) => c.key === k)?.color || "#888";
const labelOf = (k) => META.criteria.find((c) => c.key === k)?.label || k;
const badge = (v, extra = "") => `<span class="badge v-${esc(v)}">${esc(verdictLabel(v))}</span>${extra}`;
const totalWinners = () => META.batches.reduce((a, b) => a + b.jumlah, 0);

function segBar(kriteria, large = false) {
  return `<div class="seg${large ? " lg" : ""}" role="img" aria-label="${esc(kriteria.map((c) => `${labelOf(c.key)} ${fmt(c.skor)} dari ${c.max}`).join(", "))}">${kriteria
    .map((c) => `<i style="flex:${c.max};--c:${critColor(c.key)}" title="${esc(labelOf(c.key))}: ${fmt(c.skor)}/${c.max}"><b style="width:${Math.min(100, (c.skor / c.max) * 100)}%"></b></i>`)
    .join("")}</div>`;
}
function legend() { return `<div class="seg-legend">${META.criteria.map((c) => `<span style="--c:${c.color}">${esc(c.label)} (${c.max})</span>`).join("")}</div>`; }
function setMain(html) { $("#main").innerHTML = html; window.scrollTo({ top: 0 }); }
function stopPoll() { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } }
const WAVE = `<svg class="wave" viewBox="0 0 1200 26" preserveAspectRatio="none" aria-hidden="true"><path d="M0 26V14C150 -2 300 -2 450 10s300 18 450 6 220-12 300-6v12z" fill="none"/></svg>`;
const ARROW = `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8h10M9 4l4 4-4 4"/></svg>`;

/* ------------------------------------------------------------------ rail */
function renderRail(route) {
  const demo = META.engine.mode !== "ai";
  const prov = META.engine.provider === "gemini" ? "Gemini" : "Claude";
  $("#rail").innerHTML = `
    <div class="brand">
      <img src="/assets/logo-upnvjt.png" alt="Logo UPN Veteran Jawa Timur">
      <div><b>Screening PMW</b><span>UPAPKK · UPN “Veteran” Jawa Timur</span></div>
    </div>
    <a class="nav" href="#/" ${route.name === "home" ? 'aria-current="page"' : ""}>Beranda</a>
    <div class="rail-label">Pilih bidang</div>
    ${META.categories.map((c) => `<a class="nav" style="--accent:${ACCENTS[c.key]}" href="#/b/${c.key}" ${route.cat === c.key ? 'aria-current="page"' : ""}><span>${esc(c.label)}</span><span class="n">${c.screenings}</span></a>`).join("")}
    <div class="rail-label">Data & aturan</div>
    <a class="nav" href="#/pemenang" ${route.name === "pemenang" ? 'aria-current="page"' : ""}>Penerima dana sebelumnya</a>
    <a class="nav" href="#/pengaturan" ${route.name === "pengaturan" ? 'aria-current="page"' : ""}>Pengaturan & rubrik</a>
    <div class="rail-foot"><span class="engine-dot ${demo ? "demo" : ""}"></span>${demo ? "Mode demo (tanpa AI)" : `${prov} aktif · ${esc(META.engine.model)}`}</div>`;
  $("#engineBanner").innerHTML = demo
    ? `<div class="notice warn"><b>Mode demo.</b><span>Penilaian memakai aturan kata kunci, bukan AI, dan belum boleh dijadikan dasar keputusan. Isi <code>GEMINI_API_KEY</code> di file <code>.env</code> lalu mulai ulang server.</span></div>`
    : "";
}
async function refreshMeta() { META = await api("/meta"); }

/* ------------------------------------------------------------------ router */
function parseRoute() {
  const p = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (!p.length) return { name: "home" };
  if (p[0] === "b" && p[1]) return { name: "bidang", cat: p[1] };
  if (p[0] === "s" && p[1]) return { name: "screening", id: +p[1] };
  if (p[0] === "p" && p[1]) return { name: "proposal", id: +p[1] };
  if (p[0] === "pemenang") return { name: "pemenang" };
  if (p[0] === "pengaturan") return { name: "pengaturan" };
  return { name: "home" };
}
async function route() {
  stopPoll();
  document.body.classList.remove("menu-open");
  const r = parseRoute();
  try {
    await refreshMeta();
    if (r.name === "bidang" && !META.categories.some((c) => c.key === r.cat)) { location.hash = "#/"; return; }
    let cat = r.cat;
    if (r.name === "screening") { const s = await api(`/screenings/${r.id}`); cat = s.category; r._pre = s; }
    renderRail({ ...r, cat });
    const views = { home: viewHome, bidang: viewBidang, screening: viewScreening, proposal: viewProposal, pemenang: viewPemenang, pengaturan: viewPengaturan };
    await views[r.name](r);
  } catch (e) {
    setMain(`<div class="empty"><b>Terjadi masalah</b>${esc(e.message)}<p style="margin-top:14px"><a class="btn ghost" href="#/">Kembali ke beranda</a></p></div>`);
  }
}
window.addEventListener("hashchange", route);
window.addEventListener("DOMContentLoaded", () => {
  $("#menuBtn").addEventListener("click", () => { const o = document.body.classList.toggle("menu-open"); $("#menuBtn").setAttribute("aria-expanded", o); });
  route();
});
function bindRowLinks() {
  $$("tr.click").forEach((tr) => {
    const go = () => { location.hash = tr.dataset.href; };
    tr.addEventListener("click", (e) => { if (!e.target.closest("a,button")) go(); });
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  });
}

/* ------------------------------------------------------------------ Beranda */
async function viewHome() {
  const [list, audit] = await Promise.all([api("/screenings"), api("/winners/audit")]);
  setMain(`
    <section class="hero" aria-labelledby="hero-h">
      <div class="hero-photo" style="background-image:url('/assets/twin-tower.jpg')" role="img" aria-label="Gedung kampus UPN Veteran Jawa Timur"></div>
      <div class="hero-dots"></div>
      <div class="hero-text">
        <div class="eyebrow"><img src="/assets/logo-upnvjt.png" alt="">UPAPKK · Program Mahasiswa Wirausaha</div>
        <h1 id="hero-h">Screening proposal PMW</h1>
        <p>Unggah proposal PDF dari peserta, lalu terima peringkat lengkap dengan alasan, pemeriksaan riwayat penerima dana, dan verifikasi hitungan keuangan.</p>
        <div class="hero-steps"><span><i>1</i>Pilih bidang</span><span><i>2</i>Unggah PDF</span><span><i>3</i>Tinjau hasil</span></div>
      </div>
    </section>
    ${audit.ganda.length ? `<div class="notice danger" style="margin-bottom:22px"><div><b>${audit.ganda.length} peserta tercatat lolos di lebih dari satu batch.</b>
      Periksa data penerima dana sebelumnya. <a href="#/pemenang">Lihat rinciannya</a></div></div>` : ""}
    <h2 class="sec" style="margin-top:6px">Pilih bidang</h2>
    <div class="bidang-list">
      ${META.categories.map((c) => `
        <a class="bidang-row" style="--accent:${ACCENTS[c.key]}" href="#/b/${c.key}">
          <span class="bar"></span>
          <div><h3>${esc(c.label)}</h3><p>${esc(c.focus.replace(/^Perhatikan: /, "Fokus penilaian: "))}</p></div>
          <div class="count"><b>${c.screenings}</b>sesi screening</div>
          <span class="go">${ARROW}</span>
        </a>`).join("")}
    </div>
    <div class="grid-2" style="margin-top:10px">
      <div>
        <h2 class="sec">Sesi terakhir</h2>
        ${list.length ? `<div class="panel flush table-wrap"><table><thead><tr><th>Sesi</th><th>Bidang</th><th>Proposal</th><th>Layak</th></tr></thead><tbody>
          ${list.slice(0, 8).map((s) => `<tr class="click" tabindex="0" data-href="#/s/${s.id}"><td><div class="cell-title">${esc(s.title)}</div><div class="cell-sub">${fdate(s.created_at)}</div></td>
            <td>${esc(catLabel(s.category))}</td><td class="num">${s.done ?? 0}/${s.total}</td><td class="num">${s.layak ?? 0}</td></tr>`).join("")}
        </tbody></table></div>` : `<div class="panel empty"><b>Belum ada sesi</b>Pilih salah satu bidang di atas untuk memulai screening pertama.</div>`}
      </div>
      <div>
        <h2 class="sec">Basis data penerima dana</h2>
        <div class="panel deco">
          <div class="campus">
            <img src="/assets/gerbang-kampus.jpg" alt="Gerbang kampus UPN Veteran Jawa Timur" width="156" height="112">
            <div><p><b class="num" style="font-size:30px;letter-spacing:-.03em">${totalWinners()}</b> penerima dana tercatat dari ${META.batches.length} batch.</p>
              <p class="muted small" style="margin-top:4px">${META.batches.map((b) => `${esc(b.name)}: ${b.jumlah}`).join(" · ")}</p></div>
          </div>
          <p class="small" style="margin-top:16px">Setiap proposal otomatis dicocokkan dengan NPM dan nama ketua serta anggota, juga kemiripan ide usaha. Perbarui data ini setiap kali batch baru diumumkan.</p>
          <p style="margin-top:14px"><a class="btn ghost sm" href="#/pemenang">Kelola data</a></p>
        </div>
      </div>
    </div>`);
  bindRowLinks();
}

/* ------------------------------------------------------------------ Bidang: unggah + riwayat */
async function viewBidang(r) {
  const cat = META.categories.find((c) => c.key === r.cat);
  const list = await api(`/screenings?category=${encodeURIComponent(r.cat)}`);
  ui.files = [];
  const quota = META.settings.quota?.[r.cat];
  setMain(`
    <section class="band">
      <div class="band-photo" style="background-image:url('/assets/twin-tower.jpg')"></div>
      <div class="crumbs"><a href="#/">Beranda</a> / Bidang</div>
      <h1>${esc(cat.label)}</h1>
      <p>${esc(cat.focus)}</p>
    </section>
    <div class="grid-2">
      <section class="panel deco" aria-labelledby="up-h">
        <h2 id="up-h" class="sub-h" style="font-size:18px;margin-bottom:14px">Mulai screening baru</h2>
        <div class="field"><label for="ttl">Nama sesi <span class="muted">(opsional)</span></label>
          <input id="ttl" type="text" placeholder="Contoh: PMW 2026 Batch 1 — ${esc(cat.label)}"></div>
        <div class="drop" id="drop" tabindex="0" role="button" aria-label="Pilih file proposal PDF">
          <svg width="40" height="40" viewBox="0 0 40 40" fill="none" stroke="#14213d" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M23 4H11a3 3 0 0 0-3 3v26a3 3 0 0 0 3 3h18a3 3 0 0 0 3-3V13z"/><path d="M23 4v9h9"/><path d="M20 30V19M15.5 23.5 20 19l4.5 4.5" stroke="#c9a227"/></svg>
          <strong>Tarik proposal PDF ke sini</strong>
          <p>atau klik untuk memilih file. Bisa banyak sekaligus (maks. ${META.limits?.mb ?? 30} MB per file).</p>
          <input id="pick" type="file" accept="application/pdf,.pdf" multiple hidden>
        </div>
        <ul class="filelist" id="flist"></ul>
        <div style="display:flex;gap:10px;align-items:center;margin-top:16px;flex-wrap:wrap">
          <button class="btn gold" id="go" disabled>Mulai screening</button>
          <span class="muted small" id="gohint">Belum ada file dipilih.</span>
        </div>
        <p class="muted small" style="margin-top:14px">Yang akan diperiksa: ${esc(META.criteria.map((c) => `${c.label} (${c.max})`).join(", "))}, serta kecocokan dengan ${totalWinners()} penerima dana batch sebelumnya.${quota ? ` Kuota bidang ini: <b>${quota}</b> penerima.` : ""}</p>
      </section>
      <section>
        <h2 class="sec" style="margin-top:0">Riwayat sesi di bidang ini</h2>
        ${list.length ? `<div class="panel flush table-wrap"><table><thead><tr><th>Sesi</th><th>Proposal</th><th>Layak</th><th>Gugur</th></tr></thead><tbody>
          ${list.map((s) => `<tr class="click" tabindex="0" data-href="#/s/${s.id}"><td><div class="cell-title">${esc(s.title)}</div><div class="cell-sub">${fdate(s.created_at)}${s.engine !== "ai" ? " · mode demo" : ""}</div></td>
          <td class="num">${s.done ?? 0}/${s.total}${s.error ? ` <span class="pill-n">${s.error} gagal</span>` : ""}</td><td class="num">${s.layak ?? 0}</td><td class="num">${s.gugur ?? 0}</td></tr>`).join("")}
        </tbody></table></div>` : `<div class="panel empty"><b>Belum ada sesi</b>Hasil screening akan muncul di sini.</div>`}
      </section>
    </div>`);
  bindRowLinks();
  bindUploader(r.cat);
}

function bindUploader(cat) {
  const drop = $("#drop"), pick = $("#pick"), list = $("#flist"), go = $("#go"), hint = $("#gohint");
  const render = () => {
    list.innerHTML = ui.files.map((f, i) => `<li><span>${esc(f.name)}</span><span class="muted small">${(f.size / 1048576).toFixed(1)} MB <button data-i="${i}" aria-label="Hapus ${esc(f.name)}">×</button></span></li>`).join("");
    go.disabled = !ui.files.length;
    hint.textContent = ui.files.length ? `${ui.files.length} proposal siap diproses.` : "Belum ada file dipilih.";
    $$("button[data-i]", list).forEach((b) => b.addEventListener("click", () => { ui.files.splice(+b.dataset.i, 1); render(); }));
  };
  const add = (fl) => {
    for (const f of fl) {
      if (!/\.pdf$/i.test(f.name)) { toast(`${f.name}: bukan PDF, dilewati`, true); continue; }
      if (!ui.files.some((x) => x.name === f.name && x.size === f.size)) ui.files.push(f);
    }
    render();
  };
  drop.addEventListener("click", () => pick.click());
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick.click(); } });
  pick.addEventListener("change", () => { add(pick.files); pick.value = ""; });
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => add(e.dataTransfer.files));
  go.addEventListener("click", async () => {
    const fd = new FormData();
    fd.append("category", cat); fd.append("title", $("#ttl").value);
    ui.files.forEach((f) => fd.append("files", f));
    go.disabled = true; go.innerHTML = `<span class="spin"></span>Mengunggah…`;
    try {
      const res = await api("/screenings", { method: "POST", body: fd });
      if (res.rejected?.length) toast(`${res.rejected.length} file ditolak: ${res.rejected[0]}`, true);
      location.hash = `#/s/${res.id}`;
    } catch (e) { toast(e.message, true); go.disabled = false; go.textContent = "Mulai screening"; }
  });
}

/* ------------------------------------------------------------------ Hasil screening */
async function viewScreening(r) {
  const v = r._pre || (await api(`/screenings/${r.id}`));
  const active = v.counts.active > 0;
  const bv = v.by_verdict;
  const pct = v.counts.total ? Math.round(((v.counts.done + v.counts.error) / v.counts.total) * 100) : 0;
  const filters = [["semua", "Semua", v.counts.total], ...VERDICT_ORDER.filter((k) => bv[k]).map((k) => [k, verdictLabel(k), bv[k]])];
  if (!filters.some((f) => f[0] === ui.filter)) ui.filter = "semua";
  const shown = v.items.filter((i) => ui.filter === "semua" || i.effective_verdict === ui.filter);
  const sorted = [...shown].sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999) || a.id - b.id);

  setMain(`
    <div class="crumbs"><a href="#/">Beranda</a> / <a href="#/b/${esc(v.category)}">${esc(catLabel(v.category))}</a> / Hasil</div>
    <div class="page-head"><div><h1>${esc(v.title)}</h1>
      <p class="sub">${esc(catLabel(v.category))} · dibuat ${fdate(v.created_at)} · ${v.engine === "ai" ? "dinilai AI" : "mode demo (tanpa AI)"}${v.quota ? ` · kuota ${v.quota}` : ""}</p></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn ghost" id="addf">Tambah proposal</button>
        <a class="btn gold" href="/api/screenings/${v.id}/export">Unduh Excel</a>
        <button class="btn danger" id="delS">Hapus sesi</button>
        <input id="addpick" type="file" accept="application/pdf,.pdf" multiple hidden>
      </div></div>
    ${active ? `<div class="panel" style="margin-bottom:20px"><div style="display:flex;justify-content:space-between;margin-bottom:8px"><b><span class="spin"></span>Memproses proposal…</b><span class="muted small num">${v.counts.done + v.counts.error} dari ${v.counts.total}</span></div><div class="progress"><i style="width:${pct}%"></i></div></div>` : ""}
    <div class="stats">
      <div class="stat total-s"><b>${v.counts.total}</b><span>proposal masuk</span></div>
      <div class="stat layak"><b>${bv.layak || 0}</b><span>layak didanai</span></div>
      <div class="stat verif"><b>${(bv.verifikasi || 0) + (bv.pertimbangkan || 0)}</b><span>perlu ditinjau</span></div>
      <div class="stat gugur"><b>${bv.diskualifikasi || 0}</b><span>gugur: pernah lolos</span></div>
      <div class="stat"><b>${bv.tidak_layak || 0}</b><span>tidak layak</span></div>
    </div>
    <div class="chips" role="group" aria-label="Saring berdasarkan vonis">
      ${filters.map(([k, l, n]) => `<button class="chip" data-f="${k}" aria-pressed="${ui.filter === k}">${esc(l)}<span class="k">${n}</span></button>`).join("")}
    </div>
    <div class="panel flush table-wrap">
      <table>
        <thead><tr><th>#</th><th>Usaha</th><th style="min-width:210px">Komposisi skor</th><th style="text-align:right">Total</th><th>Rekomendasi</th></tr></thead>
        <tbody>${sorted.map(rowHtml).join("") || `<tr><td colspan="5" class="empty">Tidak ada proposal pada filter ini.</td></tr>`}</tbody>
      </table>
    </div>
    ${legend()}
    <p class="muted small" style="margin-top:14px">Rekomendasi AI adalah alat bantu. Panitia dapat mengubah keputusan pada halaman detail tiap proposal; perubahan tercatat dan ikut dalam file Excel.</p>`);

  $$(".chip").forEach((c) => c.addEventListener("click", () => { ui.filter = c.dataset.f; viewScreening({ id: r.id }); }));
  bindRowLinks();
  $$("[data-retry]").forEach((b) => b.addEventListener("click", async (e) => {
    e.stopPropagation();
    try { await api(`/proposals/${b.dataset.retry}/retry`, { method: "POST" }); toast("Proposal diproses ulang."); viewScreening({ id: r.id }); } catch (er) { toast(er.message, true); }
  }));
  $("#addf").addEventListener("click", () => $("#addpick").click());
  $("#addpick").addEventListener("change", async (e) => {
    const fd = new FormData(); [...e.target.files].forEach((f) => fd.append("files", f));
    try { const res = await api(`/screenings/${v.id}/files`, { method: "POST", body: fd }); toast(`${res.accepted} proposal ditambahkan.` + (res.rejected.length ? ` ${res.rejected.length} ditolak.` : "")); viewScreening({ id: r.id }); } catch (er) { toast(er.message, true); }
  });
  $("#delS").addEventListener("click", async () => {
    if (await confirmDialog("Hapus sesi ini?", "Semua hasil dan file proposal di sesi ini akan dihapus permanen.")) {
      await api(`/screenings/${v.id}`, { method: "DELETE" }); toast("Sesi dihapus."); location.hash = `#/b/${v.category}`;
    }
  });
  if (active) pollTimer = setTimeout(() => viewScreening({ id: r.id }), 2200);
}

function rowHtml(i) {
  const rs = i.ringkas;
  if (i.status === "error") {
    return `<tr><td class="rank">–</td><td colspan="3"><div class="cell-title">${esc(i.filename)}</div><div class="cell-sub" style="color:var(--gugur)">Gagal diproses: ${esc(i.error)}</div></td>
      <td><button class="btn ghost sm" data-retry="${i.id}">Proses ulang</button></td></tr>`;
  }
  if (!rs) {
    return `<tr><td class="rank">…</td><td colspan="4"><div class="cell-title">${esc(i.filename)}</div><div class="cell-sub"><span class="spin"></span>${esc(i.stage || "Menunggu antrean")}</div></td></tr>`;
  }
  const overridden = i.final_verdict && i.final_verdict !== i.ai_verdict;
  const quotaTag = i.dalam_kuota === true ? ` <span class="tag">dalam kuota</span>` : i.dalam_kuota === false ? ` <span class="tag">di luar kuota</span>` : "";
  return `<tr class="click" tabindex="0" data-href="#/p/${i.id}">
    <td class="rank num">${i.rank ?? "–"}</td>
    <td><div class="cell-title">${esc(rs.nama_usaha)}</div>
        <div class="cell-sub">${esc(rs.nama_ketua)}${rs.npm_ketua ? " · " + esc(rs.npm_ketua) : ""}${rs.n_peringatan ? `<span class="pill-n" title="Jumlah peringatan">${rs.n_peringatan} peringatan</span>` : ""}</div></td>
    <td>${segBar(rs.kriteria)}</td>
    <td class="total">${fmt(rs.total)}<small> /100</small></td>
    <td>${badge(i.effective_verdict, overridden ? `<span class="override-tag">diubah panitia</span>` : "")}${quotaTag}
        ${rs.riwayat === "soft" && i.effective_verdict !== "diskualifikasi" ? `<div class="cell-sub">mirip penerima lama</div>` : ""}</td></tr>`;
}

/* ------------------------------------------------------------------ Detail proposal */
async function viewProposal(r) {
  const it = await api(`/proposals/${r.id}`);
  const sc = it.screening;
  renderRail({ name: "proposal", cat: sc.category });
  if (it.status !== "done" || !it.result) {
    setMain(`<div class="crumbs"><a href="#/s/${sc.id}">← ${esc(sc.title)}</a></div>
      <div class="panel empty"><b>${it.status === "error" ? "Proposal gagal diproses" : "Proposal masih diproses"}</b>${esc(it.error || it.stage || "Mohon tunggu sebentar.")}
      <p style="margin-top:14px"><a class="btn ghost" href="#/s/${sc.id}">Kembali</a></p></div>`);
    if (it.status !== "error") pollTimer = setTimeout(() => viewProposal(r), 2000);
    return;
  }
  const res = it.result, id = res.identitas, bench = res.benchmark;
  const v = it.effective_verdict, ai = it.ai_verdict;
  const hist = res.riwayat;
  const overridden = it.final_verdict && it.final_verdict !== ai;

  setMain(`
    <div class="crumbs"><a href="#/s/${sc.id}">← ${esc(sc.title)}</a> / ${esc(catLabel(sc.category))}</div>
    <div class="detail-head">
      <div>
        <h1>${esc(id.nama_usaha)}</h1>
        <div class="kv"><span>Ketua <b>${esc(id.nama_ketua)}</b></span>${id.npm_ketua ? `<span>NPM <b>${esc(id.npm_ketua)}</b></span>` : ""}
          ${id.program_studi ? `<span>Prodi <b>${esc(id.program_studi)}</b></span>` : ""}${id.dosen_pembimbing ? `<span>Pembimbing <b>${esc(id.dosen_pembimbing)}</b></span>` : ""}
          ${id.anggota.length ? `<span>Anggota <b>${esc(id.anggota.map((a) => a.nama).join(", "))}</b></span>` : ""}</div>
        ${id.ringkasan_usaha ? `<p style="margin-top:14px;max-width:70ch;color:var(--ink-2)">${esc(id.ringkasan_usaha)}</p>` : ""}
        <p style="margin-top:12px"><a class="btn ghost sm" href="/api/proposals/${it.id}/pdf" target="_blank" rel="noopener">Buka PDF</a>
          <span class="muted small" style="margin-left:8px">${esc(it.filename)} · ${res.dokumen.halaman} hlm${it.rank ? ` · peringkat ${it.rank} di sesi ini` : ""}</span></p>
      </div>
      <div style="text-align:right"><div class="stamp v-${esc(v)}">${esc(verdictLabel(v))}<small>${overridden ? "keputusan panitia" : "rekomendasi sistem"}</small></div></div>
    </div>

    ${res.peringatan.length ? `<div class="warns" style="margin-bottom:22px">${res.peringatan.map((w) => `<div class="notice ${w.level === "danger" ? "danger" : w.level === "info" ? "info" : "warn"}"><span>${esc(w.text)}</span></div>`).join("")}</div>` : ""}

    <div class="grid-2">
      <div>
        <section class="panel deco" aria-labelledby="h-riw">
          <h2 id="h-riw" class="sub-h" style="font-size:18px">Pemeriksaan riwayat penerima dana</h2>
          ${hist.matches.length === 0
            ? `<p class="clear-note"><span style="font-size:20px">✓</span> Tidak ada kecocokan dengan ${totalWinners()} penerima dana batch sebelumnya (NPM, nama, maupun ide usaha).</p>`
            : hist.matches.map((m) => `<div class="match ${m.level}"><div class="ttl">${m.level === "hard" ? "Gugur otomatis" : "Perlu verifikasi"} · ${esc({ npm: "kecocokan NPM", nama: "kecocokan nama", usaha: "ide usaha mirip" }[m.type] || m.type)}</div>
              <div>${esc(m.reason)}</div>
              ${m.evidence ? `<div class="ev">“…${esc(m.evidence)}…”</div>` : ""}</div>`).join("")}
        </section>

        <section class="panel" style="margin-top:18px" aria-labelledby="h-skor">
          <h2 id="h-skor" class="sub-h" style="font-size:18px">Penilaian lima kriteria</h2>
          <div class="score-hero"><span class="big">${fmt(res.skor.total)}</span><span class="of">/ 100</span>
            <span class="muted small" style="margin-left:14px">${bench ? `Rata-rata pemenang batch 2 (${esc(bench.scope)}): ${fmt(bench.total_mean)}` : ""}</span></div>
          ${segBar(res.skor.kriteria, true)}
          ${res.skor.kriteria.map((c) => critHtml(c, bench)).join("")}
          <p class="muted small" style="margin-top:8px">Garis hitam pada batang menandai rata-rata nilai pemenang PMW 2025 Batch 2 (dua reviewer) untuk kriteria itu.</p>
        </section>

        ${res.kesimpulan ? `<section class="panel" style="margin-top:18px"><h2 class="sub-h" style="font-size:18px">Kesimpulan</h2><p style="color:var(--ink-2)">${esc(res.kesimpulan)}</p>
          ${res.red_flags.length ? `<h3 class="sub-h" style="margin-top:14px">Temuan yang perlu dicermati</h3><ul class="plain">${res.red_flags.map((f) => `<li>${esc(f.keterangan)}</li>`).join("")}</ul>` : ""}</section>` : ""}
      </div>

      <div class="side-stick">
        <section class="panel" aria-labelledby="h-dec">
          <h2 id="h-dec" class="sub-h" style="font-size:18px">Keputusan panitia</h2>
          <p class="small muted" style="margin-bottom:12px">Rekomendasi sistem: <b>${esc(verdictLabel(ai))}</b>. ${esc(res.rekomendasi.alasan.join(" "))}${res.rekomendasi.perlu_review_manusia ? " <b>Disarankan ditinjau manusia.</b>" : ""}</p>
          <div class="field"><label for="dv">Keputusan akhir</label>
            <select id="dv"><option value="">Ikuti rekomendasi sistem</option>
              ${["layak", "pertimbangkan", "tidak_layak", "diskualifikasi"].map((k) => `<option value="${k}" ${it.final_verdict === k ? "selected" : ""}>${esc(verdictLabel(k))}</option>`).join("")}</select></div>
          <div class="field"><label for="dn">Catatan</label><textarea id="dn" placeholder="Alasan perubahan atau catatan rapat">${esc(it.final_note || "")}</textarea></div>
          <button class="btn gold" id="saveDec">Simpan keputusan</button>
        </section>

        <section class="panel" aria-labelledby="h-keu">
          <h2 id="h-keu" class="sub-h" style="font-size:18px">Verifikasi keuangan</h2>
          <p class="small muted" style="margin-bottom:12px">AI hanya membaca angka; kebenaran hitungannya dicek ulang oleh sistem.</p>
          <div class="checks">${res.keuangan.checks.map((c) => `<div class="check ${c.status}"><span class="ic">${{ ok: "✓", fail: "!", warn: "!", na: "–" }[c.status]}</span><div><b>${esc(c.label)}</b><span>${esc(c.detail)}</span></div></div>`).join("")}</div>
        </section>

        <section class="panel" aria-labelledby="h-kel">
          <h2 id="h-kel" class="sub-h" style="font-size:18px">Kelengkapan dokumen · ${res.kelengkapan.persen}%</h2>
          <div class="compl">${res.kelengkapan.items.map((k) => `<span class="${k.ada ? "y" : "n"}">${esc(k.label)}</span>`).join("")}</div>
        </section>
        <p class="muted small">Dinilai oleh ${esc(res.meta.engine === "ai" ? `AI (${res.meta.model}${res.meta.passes > 1 ? `, ${res.meta.passes} penilaian` : ""})` : "mode heuristik (demo)")} · keyakinan ${Math.round(res.keyakinan * 100)}%</p>
      </div>
    </div>`);

  $$(".crit-head").forEach((h) => {
    const toggle = () => { const c = h.closest(".crit"); c.classList.toggle("open"); h.setAttribute("aria-expanded", c.classList.contains("open")); };
    h.addEventListener("click", toggle);
    h.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  });
  $("#saveDec").addEventListener("click", async () => {
    try {
      await jpost(`/proposals/${it.id}/decision`, { final_verdict: $("#dv").value || null, note: $("#dn").value }, "PATCH");
      toast("Keputusan disimpan."); viewProposal(r);
    } catch (e) { toast(e.message, true); }
  });
}

function critHtml(c, bench) {
  const avg = bench?.criteria_mean?.[c.key];
  return `<div class="crit" style="--c:${c.color}">
    <div class="crit-head" tabindex="0" role="button" aria-expanded="false">
      <h3>${esc(c.label)}<span class="chev">›</span></h3><div class="sc">${fmt(c.skor)}<small> / ${c.max}</small></div>
    </div>
    <div class="meter" aria-hidden="true"><b style="width:${(c.skor / c.max) * 100}%"></b>${avg != null ? `<u style="left:${(avg / c.max) * 100}%" title="Rata-rata pemenang: ${avg}"></u>` : ""}</div>
    ${avg != null ? `<div class="meter-note">Rata-rata pemenang batch 2: ${fmt(avg)}</div>` : ""}
    <div class="crit-body">
      ${c.sub.map((s) => `<div class="subrow ${s.capped ? "capped" : ""}"><div class="t">${esc(s.label)}</div><div class="s">${fmt(s.skor)}<small>/${s.max}</small></div>
        ${s.bukti ? `<blockquote>${esc(s.bukti)}</blockquote>` : ""}${s.alasan ? `<div class="why">${esc(s.alasan)}</div>` : ""}</div>`).join("")}
      <div class="cols-3">
        <div><h4>Kekuatan</h4><ul>${c.kekuatan.map((x) => `<li>${esc(x)}</li>`).join("") || "<li class='muted'>–</li>"}</ul></div>
        <div><h4>Kelemahan</h4><ul>${c.kelemahan.map((x) => `<li>${esc(x)}</li>`).join("") || "<li class='muted'>–</li>"}</ul></div>
        <div><h4>Saran perbaikan</h4><ul>${c.saran.map((x) => `<li>${esc(x)}</li>`).join("") || "<li class='muted'>–</li>"}</ul></div>
      </div>
    </div></div>`;
}

/* ------------------------------------------------------------------ Penerima dana sebelumnya */
async function viewPemenang() {
  const [winners, audit] = await Promise.all([api("/winners"), api("/winners/audit")]);
  const filter = { q: "", batch: "" };
  setMain(`
    <div class="page-head"><div><h1>Penerima dana sebelumnya</h1>
      <p class="sub">Daftar ini dipakai untuk mencegah peserta yang sudah lolos pendanaan lolos lagi. Hanya NPM, nama, usaha, bidang, dan prodi yang disimpan; NIK, NPWP, dan rekening tidak diimpor.</p></div>
      <div style="display:flex;gap:8px"><button class="btn ghost" id="addW">Tambah manual</button><button class="btn gold" id="impB">Impor batch dari Excel</button></div></div>
    ${audit.ganda.length ? `<div class="notice danger" style="margin-bottom:22px;flex-direction:column"><div><b>${audit.ganda.length} orang tercatat lolos di lebih dari satu batch.</b> Ini melanggar aturan pendanaan; mohon verifikasi dan tindak lanjuti.</div>
      <ul class="plain" style="margin:0">${audit.ganda.map((g) => `<li><b>${esc(g.nama_ketua)}</b> (NPM ${esc(g.npm)}): ${g.riwayat.map((x) => `${esc(x.batch)} — ${esc(x.nama_usaha.split(":")[0])}`).join("; ")}</li>`).join("")}</ul></div>` : ""}
    ${audit.tanpa_npm.length ? `<div class="notice warn" style="margin-bottom:22px"><span>${audit.tanpa_npm.length} penerima tanpa NPM (pencocokan hanya lewat nama).</span></div>` : ""}
    <div class="toolbar"><div class="grow"><input id="q" type="text" placeholder="Cari nama, usaha, atau NPM" aria-label="Cari"></div>
      <select id="bf" style="width:auto" aria-label="Saring batch"><option value="">Semua batch</option>${META.batches.map((b) => `<option value="${b.id}">${esc(b.name)} (${b.jumlah})</option>`).join("")}</select></div>
    <div class="panel flush table-wrap"><table><thead><tr><th>Usaha</th><th>Ketua</th><th>NPM</th><th>Bidang</th><th>Batch</th><th></th></tr></thead><tbody id="wb"></tbody></table></div>
    <h2 class="sec">Kelola batch</h2>
    <div class="panel flush table-wrap"><table><thead><tr><th>Batch</th><th>Periode</th><th>Penerima</th><th></th></tr></thead><tbody>
      ${META.batches.map((b) => `<tr><td><b>${esc(b.name)}</b></td><td>${esc(b.period || "–")}</td><td class="num">${b.jumlah}</td><td class="row-actions"><button class="btn danger sm" data-delb="${b.id}">Hapus batch</button></td></tr>`).join("")}
    </tbody></table></div>`);

  const draw = () => {
    const q = filter.q.toLowerCase();
    const rows = winners.filter((w) => (!filter.batch || w.batch_id == filter.batch) && (!q || `${w.nama_usaha} ${w.nama_ketua} ${w.npm || ""}`.toLowerCase().includes(q)));
    $("#wb").innerHTML = rows.map((w) => `<tr><td><div class="cell-title">${esc(w.nama_usaha)}</div></td><td>${esc(w.nama_ketua)}</td><td class="num">${esc(w.npm || "–")}</td>
      <td>${esc(w.kategori ? catLabel(w.kategori) : "–")}</td><td><span class="tag">${esc(w.batch_name)}</span></td>
      <td class="row-actions"><button class="btn ghost sm" data-delw="${w.id}" aria-label="Hapus ${esc(w.nama_ketua)}">Hapus</button></td></tr>`).join("") || `<tr><td colspan="6" class="empty">Tidak ada data.</td></tr>`;
    $$("[data-delw]").forEach((b) => b.addEventListener("click", async () => {
      if (await confirmDialog("Hapus penerima ini?", "Peserta ini tidak lagi dicek pada screening berikutnya.")) { await api(`/winners/${b.dataset.delw}`, { method: "DELETE" }); viewPemenang(); }
    }));
  };
  draw();
  $("#q").addEventListener("input", (e) => { filter.q = e.target.value; draw(); });
  $("#bf").addEventListener("change", (e) => { filter.batch = e.target.value; draw(); });
  $$("[data-delb]").forEach((b) => b.addEventListener("click", async () => {
    if (await confirmDialog("Hapus seluruh batch?", "Semua penerima pada batch ini akan dihapus dari basis data pengecekan.")) { await api(`/batches/${b.dataset.delb}`, { method: "DELETE" }); viewPemenang(); }
  }));
  $("#impB").addEventListener("click", dialogImport);
  $("#addW").addEventListener("click", dialogAddWinner);
}

function dialogImport() {
  const d = $("#dlg");
  d.innerHTML = `<h3>Impor batch dari Excel</h3>
    <p class="muted small" style="margin-bottom:14px">Gunakan file pengumuman yang memuat kolom <b>NAMA USAHA</b>, <b>NAMA KETUA</b>, <b>NPM</b>, dan (disarankan) <b>KATEGORI</b>, <b>PROGRAM STUDI</b>. Kolom lain diabaikan.</p>
    <div class="field"><label for="ibn">Nama batch</label><input id="ibn" type="text" placeholder="PMW 2026 Batch 1"></div>
    <div class="field"><label for="ibp">Periode</label><input id="ibp" type="text" placeholder="Juni 2026"></div>
    <div class="field"><label for="ibf">File Excel (.xlsx)</label><input id="ibf" type="file" accept=".xlsx"></div>
    <div class="actions"><button class="btn ghost" id="ibx">Batal</button><button class="btn" id="ibo">Impor</button></div>`;
  d.showModal();
  $("#ibx").onclick = () => d.close();
  $("#ibo").onclick = async () => {
    const f = $("#ibf").files[0];
    if (!f || !$("#ibn").value.trim()) { toast("Isi nama batch dan pilih file Excel.", true); return; }
    const fd = new FormData(); fd.append("name", $("#ibn").value); fd.append("period", $("#ibp").value); fd.append("file", f);
    try {
      const res = await api("/batches/import", { method: "POST", body: fd });
      d.close(); toast(`${res.imported} penerima diimpor${res.tanpa_npm ? ` (${res.tanpa_npm} tanpa NPM)` : ""}.`); viewPemenang();
    } catch (e) { toast(e.message, true); }
  };
}

function dialogAddWinner() {
  const d = $("#dlg");
  d.innerHTML = `<h3>Tambah penerima manual</h3>
    <div class="field"><label for="wb_b">Batch</label><select id="wb_b">${META.batches.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="wb_u">Nama usaha</label><input id="wb_u" type="text"></div>
    <div class="field"><label for="wb_k">Nama ketua</label><input id="wb_k" type="text"></div>
    <div class="field"><label for="wb_n">NPM</label><input id="wb_n" type="text" inputmode="numeric"></div>
    <div class="field"><label for="wb_c">Bidang</label><select id="wb_c"><option value="">–</option>${META.categories.map((c) => `<option value="${c.key}">${esc(c.label)}</option>`).join("")}</select></div>
    <div class="actions"><button class="btn ghost" id="wx">Batal</button><button class="btn" id="wo">Simpan</button></div>`;
  d.showModal();
  $("#wx").onclick = () => d.close();
  $("#wo").onclick = async () => {
    try {
      await jpost("/winners", { batch_id: +$("#wb_b").value, nama_usaha: $("#wb_u").value, nama_ketua: $("#wb_k").value, npm: $("#wb_n").value, kategori: $("#wb_c").value || null });
      d.close(); toast("Penerima ditambahkan."); viewPemenang();
    } catch (e) { toast(e.message, true); }
  };
}

/* ------------------------------------------------------------------ Pengaturan & rubrik */
async function viewPengaturan() {
  const s = META.settings;
  setMain(`
    <div class="page-head"><div><h1>Pengaturan & rubrik</h1><p class="sub">Atur ambang kelolosan, kuota per bidang, dan catatan khusus untuk AI. Perubahan berlaku untuk sesi screening berikutnya.</p></div></div>
    <div class="grid-2">
      <section class="panel deco">
        <h2 class="sub-h" style="font-size:18px;margin-bottom:14px">Ambang kelolosan</h2>
        <div class="field"><label for="tl">Skor minimum “Layak didanai”</label><input id="tl" type="number" min="1" max="100" value="${s.threshold_layak}">
          <span class="hint">Dikalibrasi dari data riil: pemenang PMW 2025 Batch 2 rata-rata ${META.benchmarks?.overall?.winners?.total_mean ?? "–"}, yang tidak lolos ${META.benchmarks?.overall?.non_winners?.total_mean ?? "–"}.</span></div>
        <div class="field"><label for="tp">Skor minimum “Dipertimbangkan”</label><input id="tp" type="number" min="0" max="99" value="${s.threshold_pertimbangkan}"></div>
        <div class="field"><label for="mb">Plafon dana hibah per usaha (Rp) <span class="muted">opsional</span></label><input id="mb" type="number" min="0" value="${s.max_budget ?? ""}" placeholder="Kosongkan bila tidak ada"><span class="hint">Pengajuan di atas plafon ditandai sebagai kesalahan keuangan.</span></div>
        <h3 class="sub-h" style="margin-top:22px">Kuota penerima per bidang</h3>
        <p class="hint" style="margin-bottom:10px;font-size:13px;color:var(--ink-3)">Kosongkan bila tanpa kuota. Dengan kuota, hanya proposal “Layak” dengan peringkat teratas yang ditandai “dalam kuota”.</p>
        <div class="grid-2" style="gap:10px 16px">${META.categories.map((c) => `<div class="field" style="margin:0"><label for="q_${c.key}">${esc(c.label)}</label><input id="q_${c.key}" data-q="${c.key}" type="number" min="0" value="${s.quota?.[c.key] ?? ""}"></div>`).join("")}</div>
      </section>
      <section class="panel deco">
        <h2 class="sub-h" style="font-size:18px;margin-bottom:14px">Sensitivitas & catatan untuk AI</h2>
        <div class="field"><label for="nm">Kemiripan nama orang (%)</label><input id="nm" type="number" min="60" max="100" value="${s.name_match_threshold}"><span class="hint">Makin rendah makin banyak peringatan “nama mirip”.</span></div>
        <div class="field"><label for="tm">Kemiripan judul/ide usaha (%)</label><input id="tm" type="number" min="50" max="100" value="${s.title_similarity_threshold}"></div>
        <div class="field"><label for="ci">Catatan khusus UPA untuk AI</label><textarea id="ci" placeholder="Contoh: Tahun ini prioritaskan usaha berbasis bahan baku lokal Jawa Timur.">${esc(s.custom_instructions)}</textarea>
          <span class="hint">Ditambahkan ke instruksi penilaian. Tidak dapat mengubah aturan dasar (bobot rubrik & pemeriksaan riwayat).</span></div>
        <button class="btn gold" id="saveS">Simpan pengaturan</button>
      </section>
    </div>
    <h2 class="sec">Rubrik penilaian (total 100)</h2>
    <div class="panel flush table-wrap"><table class="rubric-table"><thead><tr><th>Kriteria inti UPA</th><th>Dikembangkan menjadi sub-kriteria</th><th style="text-align:right">Bobot</th></tr></thead><tbody>
      ${META.criteria.map((c) => `<tr><td style="vertical-align:top"><b style="border-left:4px solid ${c.color};padding-left:9px">${esc(c.label)}</b><div class="cell-sub" style="padding-left:13px">${esc(c.question)}</div></td>
        <td><ul class="plain" style="padding-left:16px">${c.sub.map((x) => `<li>${esc(x.label)} <span class="muted">(${x.max})</span></li>`).join("")}</ul></td><td class="total" style="vertical-align:top">${c.max}</td></tr>`).join("")}
    </tbody></table></div>`);
  $("#saveS").addEventListener("click", async () => {
    const quota = {}; $$("[data-q]").forEach((i) => { if (i.value) quota[i.dataset.q] = +i.value; });
    try {
      await jpost("/settings", {
        threshold_layak: +$("#tl").value, threshold_pertimbangkan: +$("#tp").value, quota,
        max_budget: $("#mb").value ? +$("#mb").value : null, name_match_threshold: +$("#nm").value,
        title_similarity_threshold: +$("#tm").value, custom_instructions: $("#ci").value,
      }, "PUT");
      toast("Pengaturan disimpan."); await refreshMeta();
    } catch (e) { toast(e.message, true); }
  });
}
