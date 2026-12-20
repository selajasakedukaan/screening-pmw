/* Screening PMW — UPAPKK. Vanilla JS, tanpa build. Semua teks dinamis di-escape (isi proposal = data tak tepercaya). */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
/* Gaya teks halaman: “&” jadi “dan”, koma dinormalisasi (spasi setelah koma). */
const t = (s) => String(s ?? "").replace(/\s*&\s*/g, " dan ").replace(/\s*,\s*/g, ", ");
const nf = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 1 });
const fmt = (n) => (n == null ? "–" : nf.format(n));
const fdate = (s) => { try { return new Date(s).toLocaleString("id-ID", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }); } catch { return s; } };

const SHORT_FOCUS = {
  makanan_minuman: "Legalitas pangan, harga jual, dan rasa produk.",
  jasa_perdagangan: "Model layanan, margin, dan bukti permintaan.",
  teknologi_inovatif: "Kesiapan produk, teknologi, dan tim.",
  industri_kreatif: "Orisinalitas desain, merek, dan harga jual.",
  industri_budidaya: "Siklus budidaya, risiko, dan hasil panen.",
};
const SHORT_CRIT = {
  deskripsi: "Deskripsi",
  produk: "Produk",
  pasar: "Pasar",
  keuangan: "Keuangan",
  pengembangan: "Pengembangan",
};

let META = null;
let AUTH = { user: null, hasUsers: false };
let pollTimer = null;
let ui = { filter: "semua", files: [] };
let chatState = { open: false, busy: false, messages: [], ctx: {}, ctxLabel: "Umum" };
const isAdmin = () => AUTH.user?.role === "admin";

const THEME_KEY = "pmw-theme";
const ICON_MOON = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`;
const ICON_SUN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>`;

function getTheme() {
  if (document.documentElement.dataset.theme === "dark") return "dark";
  if (document.documentElement.dataset.theme === "light") return "light";
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch {}
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function syncThemeButtons() {
  const dark = getTheme() === "dark";
  $$("[data-theme-toggle]").forEach((btn) => {
    btn.setAttribute("aria-pressed", String(dark));
    btn.setAttribute("aria-label", dark ? "Aktifkan mode terang" : "Aktifkan mode gelap");
    btn.title = dark ? "Beralih ke mode terang" : "Beralih ke mode gelap";
    btn.innerHTML = dark ? `${ICON_SUN}<span>Terang</span>` : `${ICON_MOON}<span>Gelap</span>`;
  });
}

function applyTheme(theme, persist = false) {
  const dark = theme === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  if (persist) {
    try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch {}
  }
  syncThemeButtons();
}

function initTheme() {
  applyTheme(getTheme(), false);
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-theme-toggle]")) {
      applyTheme(getTheme() === "dark" ? "light" : "dark", true);
    }
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
    try {
      if (!localStorage.getItem(THEME_KEY)) applyTheme(e.matches ? "dark" : "light", false);
    } catch {}
  });
}

const notice = (level, html) => `<div class="notice ${level}"><div>${html}</div></div>`;

/* ------------------------------------------------------------------ API */
async function api(path, opts = {}) {
  const res = await fetch("/api" + path, opts);
  if (!res.ok) {
    let msg = `Permintaan gagal (${res.status})`;
    try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    if (res.status === 401 && !path.startsWith("/auth/")) {
      AUTH.user = null;
      toggleChat(false);
      showAuthScreen("login", { level: "warn", text: "Sesi Anda telah berakhir. Silakan masuk kembali." });
    }
    throw new Error(msg);
  }
  return res.headers.get("content-type")?.includes("json") ? res.json() : res;
}
const jpost = (path, body, method = "POST") => api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function toast(msg, err = false) {
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.textContent = msg;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), err ? 7000 : 3800);
}

function confirmDialog(title, text, okLabel = "Hapus") {
  return new Promise((resolve) => {
    const d = $("#dlg");
    d.innerHTML = `<h3>${esc(title)}</h3><p>${esc(text)}</p>
      <div class="actions"><button class="btn" value="no">Batal</button><button class="btn danger" value="yes">${esc(okLabel)}</button></div>`;
    d.onclose = () => resolve(d.returnValue === "yes");
    $$("button", d).forEach((b) => b.addEventListener("click", () => d.close(b.value)));
    d.returnValue = "no";
    d.showModal();
    $("button[value=no]", d).focus();
  });
}

/* ------------------------------------------------------------------ helpers tampilan */
const catLabel = (k) => t(META.categories.find((c) => c.key === k)?.label || k);
const verdictLabel = (v) => META.verdicts[v] || v;
const badge = (v) => `<span class="badge v-${esc(v)}">${esc(verdictLabel(v))}</span>`;
const totalWinners = () => META.batches.reduce((a, b) => a + b.jumlah, 0);
const crumbs = (...parts) => `<nav class="crumbs" aria-label="Lokasi">${parts.map((p) => (Array.isArray(p) ? `<a href="${p[1]}">${esc(p[0])}</a>` : `<span>${esc(p)}</span>`)).join(`<span class="sep">/</span>`)}</nav>`;

function shortWarn(text) {
  const clean = t(text).replace(/\s+/g, " ").trim();
  return clean.length > 96 ? clean.slice(0, 95).trimEnd() + "…" : clean;
}

/* keep=true: pertahankan posisi gulir (dipakai saat polling / ganti filter) */
function setMain(html, keep = false) {
  const y = window.scrollY;
  $("#main").innerHTML = html;
  enhanceSelects($("#main"));
  enhancePasswords($("#main"));
  window.scrollTo({ top: keep ? y : 0 });
}

/* ---------- toggle lihat kata sandi ---------- */
const ICON_EYE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg>`;
const ICON_EYE_OFF = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.77 21.77 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 7 11 7a21.8 21.8 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`;

function enhancePasswords(root = document) {
  $$('input[type="password"]:not([data-pw-ready])', root).forEach((inp) => {
    inp.dataset.pwReady = "1";
    const wrap = document.createElement("div");
    wrap.className = "pw-wrap";
    inp.parentNode.insertBefore(wrap, inp);
    wrap.append(inp);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pw-eye";
    btn.setAttribute("aria-label", "Tampilkan kata sandi");
    btn.setAttribute("aria-pressed", "false");
    btn.title = "Tampilkan kata sandi";
    btn.innerHTML = ICON_EYE;
    wrap.append(btn);

    btn.addEventListener("click", () => {
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      btn.innerHTML = show ? ICON_EYE_OFF : ICON_EYE;
      btn.setAttribute("aria-pressed", String(show));
      btn.setAttribute("aria-label", show ? "Sembunyikan kata sandi" : "Tampilkan kata sandi");
      btn.title = show ? "Sembunyikan kata sandi" : "Tampilkan kata sandi";
    });
  });
}

/* ---------- custom dropdown ---------- */
const ICON_CHEV = `<svg class="cselect-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>`;
const ICON_CHECK = `<svg class="cselect-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`;

function closeAllSelects(except = null) {
  $$(".cselect.open").forEach((w) => {
    if (w === except) return;
    w.classList.remove("open", "up");
    $(".cselect-menu", w).hidden = true;
    $(".cselect-btn", w).setAttribute("aria-expanded", "false");
  });
}

function enhanceSelects(root = document) {
  $$("select:not(.cselect-native)", root).forEach((sel) => {
    const wrap = document.createElement("div");
    wrap.className = "cselect";
    sel.parentNode.insertBefore(wrap, sel);
    sel.classList.add("cselect-native");
    sel.tabIndex = -1;
    wrap.append(sel);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "cselect-btn";
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    if (sel.getAttribute("aria-label")) btn.setAttribute("aria-label", sel.getAttribute("aria-label"));
    btn.innerHTML = `<span class="cselect-label"></span>${ICON_CHEV}`;

    const menu = document.createElement("div");
    menu.className = "cselect-menu";
    menu.setAttribute("role", "listbox");
    menu.hidden = true;

    wrap.append(btn, menu);

    const sync = () => {
      const cur = sel.options[sel.selectedIndex] || sel.options[0];
      $(".cselect-label", btn).textContent = cur ? cur.textContent : "";
      menu.innerHTML = [...sel.options].map((o, i) =>
        `<button type="button" class="cselect-opt" role="option" data-idx="${i}" aria-selected="${i === sel.selectedIndex}"><span>${esc(o.textContent)}</span>${ICON_CHECK}</button>`
      ).join("");
      $$(".cselect-opt", menu).forEach((opt) => {
        opt.addEventListener("click", () => {
          const idx = +opt.dataset.idx;
          const changed = sel.selectedIndex !== idx;
          sel.selectedIndex = idx;
          sync();
          closeAllSelects();
          btn.focus();
          if (changed) sel.dispatchEvent(new Event("change", { bubbles: true }));
        });
      });
    };
    sync();

    const openMenu = () => {
      closeAllSelects(wrap);
      const rect = btn.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom;
      wrap.classList.toggle("up", spaceBelow < 220 && rect.top > spaceBelow);
      wrap.classList.add("open");
      menu.hidden = false;
      btn.setAttribute("aria-expanded", "true");
      const active = $(".cselect-opt[aria-selected='true']", menu) || $(".cselect-opt", menu);
      active?.scrollIntoView({ block: "nearest" });
    };

    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (wrap.classList.contains("open")) closeAllSelects();
      else openMenu();
    });
    btn.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!wrap.classList.contains("open")) openMenu();
        const opts = $$(".cselect-opt", menu);
        const cur = Math.max(0, sel.selectedIndex);
        opts[cur]?.focus();
      }
    });
    menu.addEventListener("keydown", (e) => {
      const opts = $$(".cselect-opt", menu);
      const idx = opts.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); opts[(idx + 1) % opts.length]?.focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); opts[(idx - 1 + opts.length) % opts.length]?.focus(); }
      else if (e.key === "Escape") { e.preventDefault(); closeAllSelects(); btn.focus(); }
      else if (e.key === "Tab") { closeAllSelects(); }
    });
    sel.addEventListener("change", sync);
  });
}
function stopPoll() { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } }
function schedulePoll(fn, ms) {
  stopPoll();
  pollTimer = setTimeout(() => {
    if (document.hidden) {
      schedulePoll(fn, Math.max(ms, 5000));
      return;
    }
    fn();
  }, ms);
}
function pagerHtml(page, per, n, attr, always = false) {
  const totalPages = Math.max(1, Math.ceil(n / per));
  if (!n || (!always && n <= per)) return "";
  return `<div class="pager"><span>Menampilkan ${(page - 1) * per + 1}–${Math.min(page * per, n)} dari ${n}</span><div class="pages">
    <button class="btn sm" ${attr}="${page - 1}" ${page <= 1 ? "disabled" : ""}>Sebelumnya</button><span>${page} / ${totalPages}</span>
    <button class="btn sm" ${attr}="${page + 1}" ${page >= totalPages ? "disabled" : ""}>Berikutnya</button></div></div>`;
}

/* ------------------------------------------------------------------ autentikasi */
function showAuthScreen(tab = "login", banner = null) {
  stopPoll();
  toggleChat(false);
  $("#shell").hidden = true;
  const el = $("#authScreen");
  el.hidden = false;
  const setup = !AUTH.hasUsers;
  const mode = setup ? "register" : tab;
  el.innerHTML = `
    <div class="auth-theme-bar">
      <button class="btn sm theme-btn" data-theme-toggle type="button"></button>
    </div>
    <div class="auth-card">
      <div class="auth-brand">
        <img src="/assets/logo-upnvjt.png" alt="Logo UPN Veteran Jawa Timur" decoding="async">
        <div><h1>Screening Proposal PMW</h1><p>UPAPKK</p></div>
      </div>
      ${setup
        ? notice("info", "<b>Pengaturan awal:</b> Belum ada akun terdaftar. Akun pertama yang dibuat otomatis menjadi <b>Admin</b>.")
        : `<div class="auth-tabs" role="tablist">
            <button class="auth-tab" type="button" role="tab" data-atab="login" aria-selected="${mode === "login"}">Masuk</button>
            <button class="auth-tab" type="button" role="tab" data-atab="register" aria-selected="${mode === "register"}">Daftar</button>
          </div>`}
      ${banner ? notice(banner.level || "info", esc(banner.text)) : ""}
      <div id="authErr"></div>
      ${mode === "login" ? `
        <form id="loginForm" autocomplete="off" novalidate>
          <div class="field"><label for="au">Username atau Email</label><input id="au" name="username" type="text" autocomplete="off" autocapitalize="none" spellcheck="false" required placeholder="Contoh: admin atau nama@kampus.ac.id"></div>
          <div class="field"><label for="ap">Kata sandi</label><input id="ap" name="password" type="password" autocomplete="new-password" readonly required placeholder="Masukkan kata sandi"></div>
          <button class="btn primary auth-submit" id="authBtn" type="submit">Masuk</button>
        </form>
      ` : `
        ${!setup ? notice("warn", "Pendaftar baru berstatus <b>Reviewer</b> dan harus disetujui <b>Admin</b> terlebih dahulu sebelum dapat masuk.") : ""}
        <form id="regForm" novalidate>
          <div class="field"><label for="rn">Nama lengkap</label><input id="rn" type="text" autocomplete="name" required placeholder="Nama panitia / staf"></div>
          <div class="field"><label for="ru">Username</label><input id="ru" type="text" autocomplete="username" required placeholder="huruf kecil, angka, titik, atau _"></div>
          <div class="field"><label for="re">Email</label><input id="re" type="email" autocomplete="email" required placeholder="nama@kampus.ac.id"></div>
          <div class="field"><label for="rp">Kata sandi</label><input id="rp" type="password" autocomplete="new-password" required placeholder="Minimal 8 karakter"></div>
          <div class="field"><label for="rp2">Ulangi kata sandi</label><input id="rp2" type="password" autocomplete="new-password" required placeholder="Ketik ulang kata sandi"></div>
          <button class="btn primary auth-submit" id="authBtn" type="submit">${setup ? "Buat akun Admin" : "Daftar akun"}</button>
        </form>
      `}
    </div>`;
  syncThemeButtons();
  enhancePasswords(el);
  $$("[data-atab]", el).forEach((b) => b.addEventListener("click", () => showAuthScreen(b.dataset.atab)));

  const loginUser = $("#au");
  const loginPass = $("#ap");
  if (loginUser && loginPass) {
    loginUser.value = "";
    loginPass.value = "";
    const unlockPass = () => loginPass.removeAttribute("readonly");
    loginPass.addEventListener("focus", unlockPass, { once: true });
    loginPass.addEventListener("pointerdown", unlockPass, { once: true });
  }

  const showErr = (msg) => { $("#authErr").innerHTML = msg ? notice("danger", esc(msg)) : ""; };

  $("#loginForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    showErr("");
    const username = $("#au").value.trim();
    const password = $("#ap").value;
    if (!username || !password) { showErr("Username dan kata sandi wajib diisi."); return; }
    const btn = $("#authBtn");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span>Memeriksa…`;
    try {
      const res = await jpost("/auth/login", { username, password });
      AUTH.user = res.user;
      AUTH.hasUsers = true;
      _metaAt = 0;
      $("#authScreen").hidden = true;
      $("#shell").hidden = false;
      await route();
    } catch (er) {
      showErr(er.message);
      btn.disabled = false; btn.textContent = "Masuk";
    }
  });

  $("#regForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    showErr("");
    const full_name = $("#rn").value.trim();
    const username = $("#ru").value.trim();
    const email = $("#re").value.trim();
    const password = $("#rp").value;
    const password2 = $("#rp2").value;
    if (!full_name || !username || !email || !password) { showErr("Semua kolom wajib diisi."); return; }
    if (password.length < 8) { showErr("Kata sandi minimal 8 karakter."); return; }
    if (password !== password2) { showErr("Konfirmasi kata sandi tidak cocok."); return; }
    const btn = $("#authBtn");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span>Mendaftarkan…`;
    try {
      const res = await jpost("/auth/register", { username, email, full_name, password });
      AUTH.hasUsers = true;
      if (res.auto_login) {
        AUTH.user = res.user;
        $("#authScreen").hidden = true;
        $("#shell").hidden = false;
        toast(res.message || "Akun Admin berhasil dibuat.");
        await route();
      } else {
        showAuthScreen("login", { level: "info", text: res.message });
      }
    } catch (er) {
      showErr(er.message);
      btn.disabled = false; btn.textContent = setup ? "Buat akun Admin" : "Daftar akun";
    }
  });
}

async function logout() {
  try { await jpost("/auth/logout", {}); } catch {}
  AUTH.user = null;
  META = null;
  chatState.messages = [];
  showAuthScreen("login", { level: "info", text: "Anda telah keluar." });
}

function dialogChangePassword() {
  const d = $("#dlg");
  d.innerHTML = `<h3>Ganti kata sandi</h3>
    <div class="field"><label for="cp_cur">Kata sandi saat ini</label><input id="cp_cur" type="password" autocomplete="current-password"></div>
    <div class="field"><label for="cp_new">Kata sandi baru</label><input id="cp_new" type="password" autocomplete="new-password" placeholder="Minimal 8 karakter"></div>
    <div class="field"><label for="cp_new2">Ulangi kata sandi baru</label><input id="cp_new2" type="password" autocomplete="new-password"></div>
    <div class="actions"><button class="btn" id="cpx">Batal</button><button class="btn primary" id="cpo">Simpan</button></div>`;
  enhancePasswords(d);
  d.showModal();
  $("#cpx").onclick = () => d.close();
  $("#cpo").onclick = async () => {
    const cur = $("#cp_cur").value, nw = $("#cp_new").value, nw2 = $("#cp_new2").value;
    if (!cur || !nw) { toast("Isi semua kolom kata sandi.", true); return; }
    if (nw.length < 8) { toast("Kata sandi baru minimal 8 karakter.", true); return; }
    if (nw !== nw2) { toast("Konfirmasi kata sandi tidak cocok.", true); return; }
    try {
      await jpost("/auth/change-password", { current_password: cur, new_password: nw });
      d.close(); toast("Kata sandi berhasil diperbarui.");
    } catch (e) { toast(e.message, true); }
  };
}

async function boot() {
  try {
    const me = await api("/auth/me");
    AUTH.hasUsers = !!me.has_users;
    if (me.authenticated && me.user) {
      AUTH.user = me.user;
      $("#authScreen").hidden = true;
      $("#shell").hidden = false;
      await route();
    } else {
      AUTH.user = null;
      showAuthScreen("login");
    }
  } catch (e) {
    showAuthScreen("login", { level: "danger", text: e.message });
  }
}

/* ------------------------------------------------------------------ rail */
function renderRail(route) {
  const cur = (on) => (on ? 'aria-current="page"' : "");
  const u = AUTH.user;
  const admin = isAdmin();
  const pending = META?.pending_users || 0;
  $("#rail").innerHTML = `
    <div class="brand">
      <img src="/assets/logo-upnvjt.png" alt="Logo UPN Veteran Jawa Timur" decoding="async">
      <div><b>Screening PMW</b><span>UPAPKK</span></div>
    </div>
    <nav aria-label="Menu">
      <a class="nav" href="#/" ${cur(route.name === "home")}>Beranda</a>
      <div class="nav-label">Bidang</div>
      ${META.categories.map((c) => `<a class="nav" href="#/b/${c.key}" ${cur(route.cat === c.key)}><span>${esc(t(c.label))}</span><span class="n" title="${c.screenings} sesi">${c.screenings}</span></a>`).join("")}
      <div class="nav-label">Data</div>
      <a class="nav" href="#/pemenang" ${cur(route.name === "pemenang")}><span>Penerima dana</span><span class="n">${totalWinners()}</span></a>
      ${admin ? `
        <a class="nav" href="#/pengaturan" ${cur(route.name === "pengaturan")}>Pengaturan</a>
        <a class="nav" href="#/pengguna" ${cur(route.name === "pengguna")}><span>Pengguna</span>${pending ? `<span class="nav-pending" title="${pending} menunggu persetujuan">${pending}</span>` : ""}</a>
        <a class="nav" href="#/log" ${cur(route.name === "log")}>Log aktivitas</a>
      ` : ""}
      <div class="nav-label">Akun</div>
      <a class="nav" href="#/profil" ${cur(route.name === "profil")}><span>Profil</span><span class="n">${u?.role === "admin" ? "Admin" : "Reviewer"}</span></a>
    </nav>
    <div class="rail-foot">
      <button class="rail-chat" id="openChat" type="button" aria-expanded="${chatState.open}">Asisten AI</button>
    </div>`;
  $("#engineBanner").innerHTML = "";
  $("#openChat").addEventListener("click", () => { setMenu(false); toggleChat(); });
}
let _metaAt = 0;
async function refreshMeta(force = true) {
  if (!force && META && (Date.now() - _metaAt) < 30000) return;
  META = await api("/meta");
  _metaAt = Date.now();
  if (META.user) AUTH.user = META.user;
}

/* ------------------------------------------------------------------ router */
function parseRoute() {
  const p = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (!p.length) return { name: "home" };
  if (p[0] === "b" && p[1]) return { name: "bidang", cat: p[1] };
  if (p[0] === "s" && p[1]) return { name: "screening", id: +p[1] };
  if (p[0] === "p" && p[1]) return { name: "proposal", id: +p[1] };
  if (p[0] === "pemenang") return { name: "pemenang" };
  if (p[0] === "pengaturan") return { name: "pengaturan" };
  if (p[0] === "pengguna") return { name: "pengguna" };
  if (p[0] === "log") return { name: "log" };
  if (p[0] === "profil") return { name: "profil" };
  return { name: "home" };
}
function setMenu(open) {
  document.body.classList.toggle("menu-open", open);
  $("#scrim").hidden = !open;
  $("#menuBtn").setAttribute("aria-expanded", open);
}
async function route() {
  if (!AUTH.user) return;
  stopPoll();
  setMenu(false);
  const r = parseRoute();
  try {
    await refreshMeta(false);
    if ((r.name === "pengaturan" || r.name === "pengguna" || r.name === "log") && !isAdmin()) {
      toast("Halaman ini khusus Admin.", true);
      location.hash = "#/";
      return;
    }
    if (r.name === "bidang" && !META.categories.some((c) => c.key === r.cat)) { location.hash = "#/"; return; }
    let cat = r.cat;
    if (r.name === "screening") { const s = await api(`/screenings/${r.id}`); cat = s.category; r._pre = s; }
    renderRail({ ...r, cat });
    const views = { home: viewHome, bidang: viewBidang, screening: viewScreening, proposal: viewProposal, pemenang: viewPemenang, pengaturan: viewPengaturan, pengguna: viewPengguna, log: viewLog, profil: viewProfil };
    await views[r.name](r);
  } catch (e) {
    if (!AUTH.user) return;
    setMain(`<div class="panel empty"><b>Terjadi masalah</b>${esc(e.message)}<div><a class="btn" href="#/">Kembali ke beranda</a></div></div>`);
  }
}
window.addEventListener("hashchange", route);
window.addEventListener("DOMContentLoaded", () => {
  initTheme();
  $("#menuBtn").addEventListener("click", () => setMenu(!document.body.classList.contains("menu-open")));
  $("#topChatBtn")?.addEventListener("click", () => toggleChat());
  $("#scrim").addEventListener("click", () => setMenu(false));
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".cselect")) closeAllSelects();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if ($(".cselect.open")) closeAllSelects();
      else if (chatState.open) toggleChat(false);
      else if (document.body.classList.contains("menu-open")) setMenu(false);
    }
  });
  boot();
});
function bindRowLinks() {
  $$("tr.click").forEach((tr) => {
    const go = () => { location.hash = tr.dataset.href; };
    tr.addEventListener("click", (e) => { if (!e.target.closest("a,button")) go(); });
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  });
}

/* ------------------------------------------------------------------ Beranda */
let _auditCache = null;
let _auditAt = 0;
async function viewHome() {
  const now = Date.now();
  const audit = (_auditCache && (now - _auditAt) < 30000) ? _auditCache : (_auditCache = await api("/winners/audit"), _auditAt = now, _auditCache);
  const focusOf = (c) => SHORT_FOCUS[c.key] || t(c.focus);

  setMain(`<div class="home">
    <section class="intro" aria-labelledby="hero-h">
      <div class="intro-text">
        <h1 id="hero-h">Screening proposal PMW</h1>
        <p>Unggah proposal PDF, terima peringkat dan alasannya.</p>
        <ol class="steps" aria-label="Tiga langkah screening"><li><b>1</b>Pilih bidang</li><li><b>2</b>Unggah PDF</li><li><b>3</b>Tinjau hasil</li></ol>
      </div>
      <img class="intro-photo" src="/assets/twin-tower.jpg" alt="Gedung kampus UPN Veteran Jawa Timur" decoding="async">
    </section>
    ${audit.ganda.length ? `<div class="warns">${notice("danger", `<b>${audit.ganda.length} peserta lolos di lebih dari satu batch.</b> <a href="#/pemenang">Periksa datanya</a>`)}</div>` : ""}
    <section id="bidang" aria-labelledby="pick-h">
      <div class="sec-head"><h2 id="pick-h">Pilih bidang</h2><span class="muted small">${META.categories.length} bidang</span></div>
      <div class="bidang-list">
        ${META.categories.map((c) => `
          <a class="bidang-row" href="#/b/${c.key}">
            <div><h3>${esc(t(c.label))}</h3><p class="focus">${esc(focusOf(c))}</p></div>
            <div class="count"><b>${c.screenings}</b>sesi</div>
          </a>`).join("")}
      </div>
    </section>
  </div>`);

  setChatContext({}, "Umum");
}

/* ------------------------------------------------------------------ Bidang: unggah + riwayat */
async function viewBidang(r) {
  const cat = META.categories.find((c) => c.key === r.cat);
  const list = await api(`/screenings?category=${encodeURIComponent(r.cat)}`);
  ui.files = [];
  if (ui.bidangCat !== r.cat) { ui.bidangCat = r.cat; ui.bidangPage = 1; }
  const per = 5;
  const totalPages = Math.max(1, Math.ceil(list.length / per));
  ui.bidangPage = Math.min(Math.max(1, ui.bidangPage || 1), totalPages);
  const page = ui.bidangPage;
  const slice = list.slice((page - 1) * per, page * per);

  const quota = META.settings.quota?.[r.cat];
  const shortFocus = SHORT_FOCUS[r.cat] || t(cat.focus);
  setMain(`
    ${crumbs(["Beranda", "#/"], "Bidang")}
    <div class="page-head"><div><h1>${esc(t(cat.label))}</h1>
      <div class="meta"><span>${esc(shortFocus)}</span>${quota ? `<span>Kuota <b>${quota}</b> proposal</span>` : ""}</div></div></div>
    <div class="grid-2-eq">
      <section class="panel" aria-labelledby="up-h">
        <h2 id="up-h" class="panel-title">Screening baru</h2>
        <div class="field">
          <label for="ttl">Nama sesi <span class="opt">(opsional)</span></label>
          <input id="ttl" type="text" placeholder="Contoh: PMW 2026 Batch 1">
        </div>
        <div class="field">
          <label id="drop-l">Proposal PDF</label>
          <div class="drop" id="drop" tabindex="0" role="button" aria-labelledby="drop-l" aria-describedby="drop-d">
            <strong>Tarik file PDF ke sini atau klik untuk memilih</strong>
            <p id="drop-d">Maks. ${META.limits?.mb ?? 30} MB per file.</p>
            <input id="pick" type="file" accept="application/pdf,.pdf" multiple hidden>
          </div>
          <div class="filelist-head" id="fhead" hidden><span id="fcount"></span><button class="btn text sm" id="fclear" type="button">Kosongkan</button></div>
          <ul class="filelist" id="flist"></ul>
        </div>
        <button class="btn primary" id="go" disabled>Mulai screening</button>
      </section>

      <section aria-labelledby="hist-h">
        <h2 class="sec first" id="hist-h">Riwayat sesi</h2>
        ${list.length ? `<div class="panel flush"><div class="table-wrap"><table><thead><tr><th>Sesi</th><th class="r">Proposal</th><th class="r">Layak</th><th class="r">Gugur</th><th></th></tr></thead><tbody>
          ${slice.map((s) => `<tr class="click" tabindex="0" data-href="#/s/${s.id}"><td><div class="cell-title">${esc(t(s.title))}</div><div class="cell-sub">${esc(fdate(s.created_at))}${s.error ? ` · ${s.error} gagal` : ""}</div></td>
          <td class="r num">${s.done ?? 0}/${s.total}</td><td class="r num">${s.layak ?? 0}</td><td class="r num">${s.gugur ?? 0}</td>
          <td class="row-actions"><button class="btn text sm" type="button" data-edits="${s.id}" aria-label="Ubah sesi ${esc(t(s.title))}">Ubah</button></td></tr>`).join("")}
        </tbody></table></div>${pagerHtml(page, per, list.length, "data-bpage", true)}</div>`
        : `<div class="panel empty"><b>Belum ada sesi</b>Hasil screening di bidang ini akan muncul di sini.</div>`}
      </section>
    </div>`);
  setChatContext({ category: r.cat }, t(cat.label));
  bindRowLinks();
  $$("[data-edits]").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    const scr = list.find((x) => x.id == b.dataset.edits);
    if (scr) dialogEditScreening(scr, async () => { await refreshMeta(); renderRail({ name: "bidang", cat: r.cat }); await viewBidang(r); });
  }));
  $$("[data-bpage]").forEach((b) => b.addEventListener("click", async () => { ui.bidangPage = +b.dataset.bpage; await viewBidang(r); $("#hist-h")?.scrollIntoView({ block: "start" }); }));
  bindUploader(r.cat);
}

function dialogEditScreening(s, onDone) {
  const d = $("#dlg");
  d.innerHTML = `<h3>Ubah sesi screening</h3>
    <div class="field"><label for="es_t">Nama sesi</label><input id="es_t" type="text" value="${esc(s.title)}" required></div>
    <div class="field"><label for="es_c">Bidang</label><select id="es_c">${META.categories.map((c) => `<option value="${c.key}" ${s.category === c.key ? "selected" : ""}>${esc(t(c.label))}</option>`).join("")}</select></div>
    <div class="actions"><button class="btn" id="esx" type="button">Batal</button><button class="btn primary" id="eso" type="button">Simpan</button></div>`;
  enhanceSelects(d);
  d.showModal();
  $("#esx").onclick = () => d.close();
  $("#eso").onclick = async () => {
    const title = $("#es_t").value.trim();
    const category = $("#es_c").value;
    if (!title) { toast("Nama sesi wajib diisi.", true); return; }
    try {
      await jpost(`/screenings/${s.id}`, { title, category }, "PATCH");
      d.close();
      toast("Sesi diperbarui.");
      await onDone();
    } catch (e) { toast(e.message, true); }
  };
}

function bindUploader(cat) {
  const drop = $("#drop"), pick = $("#pick"), list = $("#flist"), go = $("#go");
  const render = () => {
    const n = ui.files.length;
    const mb = ui.files.reduce((a, f) => a + f.size, 0) / 1048576;
    list.innerHTML = ui.files.map((f, i) => `<li><span class="fn" title="${esc(f.name)}">${esc(f.name)}</span><span class="fs">${(f.size / 1048576).toFixed(1)} MB</span><button type="button" data-i="${i}" aria-label="Hapus ${esc(f.name)}">Hapus</button></li>`).join("");
    $("#fhead").hidden = !n;
    $("#fcount").textContent = `${n} file (${mb.toFixed(1)} MB)`;
    go.disabled = !n;
    go.textContent = n ? `Mulai screening (${n})` : "Mulai screening";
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
  $("#fclear").addEventListener("click", () => { ui.files = []; render(); });
  go.addEventListener("click", async () => {
    const fd = new FormData();
    fd.append("category", cat); fd.append("title", $("#ttl").value);
    ui.files.forEach((f) => fd.append("files", f));
    go.disabled = true; go.innerHTML = `<span class="spin"></span>Mengunggah…`;
    try {
      const res = await api("/screenings", { method: "POST", body: fd });
      if (res.rejected?.length) toast(`${res.rejected.length} file ditolak: ${res.rejected[0]}`, true);
      location.hash = `#/s/${res.id}`;
    } catch (e) { toast(e.message, true); render(); }
  });
}

/* ------------------------------------------------------------------ Hasil screening */
const FILTERS = [
  { k: "semua", label: "Semua", v: null },
  { k: "layak", label: "Layak", v: ["layak"] },
  { k: "tinjau", label: "Perlu tinjau", v: ["pertimbangkan", "verifikasi"] },
  { k: "diskualifikasi", label: "Gugur", v: ["diskualifikasi"] },
  { k: "tidak_layak", label: "Tidak layak", v: ["tidak_layak"] },
  { k: "gagal", label: "Gagal", v: ["gagal"], optional: true },
];

async function viewScreening(r, keep = false) {
  const v = r._pre || (await api(`/screenings/${r.id}`));
  const active = v.counts.active > 0;
  const bv = v.by_verdict;
  const pct = v.counts.total ? Math.round(((v.counts.done + v.counts.error) / v.counts.total) * 100) : 0;
  const countOf = (f) => (f.v ? f.v.reduce((a, k) => a + (bv[k] || 0), 0) : v.counts.total);
  const filters = FILTERS.filter((f) => !f.optional || countOf(f));
  if (!filters.some((f) => f.k === ui.filter)) ui.filter = "semua";
  const curF = filters.find((f) => f.k === ui.filter);
  const shown = v.items.filter((i) => !curF.v || curF.v.includes(i.effective_verdict));
  const sorted = [...shown].sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999) || a.id - b.id);
  const colCount = 4 + META.criteria.length;

  setMain(`
    ${crumbs(["Beranda", "#/"], [catLabel(v.category), `#/b/${v.category}`], "Hasil")}
    <div class="page-head"><div><h1>${esc(t(v.title))}</h1>
      <div class="meta"><span><b>${esc(catLabel(v.category))}</b></span><span>${esc(fdate(v.created_at))}</span>${v.quota ? `<span>Kuota <b>${v.quota}</b></span>` : ""}</div></div>
      <div class="head-actions">
        <button class="btn" id="addf">Tambah proposal</button>
        <a class="btn primary" href="/api/screenings/${v.id}/export">Unduh Excel</a>
        <input id="addpick" type="file" accept="application/pdf,.pdf" multiple hidden>
      </div></div>
    ${active ? `<div class="panel progress-panel" role="status"><div class="row"><b><span class="spin"></span>Memproses proposal…</b><span class="muted num">${v.counts.done + v.counts.error} / ${v.counts.total}</span></div><div class="progress"><i style="width:${pct}%"></i></div></div>` : ""}
    <div class="filter-tabs" role="group" aria-label="Saring berdasarkan status">
      ${filters.map((f) => { const n = countOf(f); return `<button class="ftab" data-f="${f.k}" aria-pressed="${ui.filter === f.k}" ${!n && f.k !== "semua" ? "disabled" : ""}>${esc(f.label)} <span class="fc num">${n}</span></button>`; }).join("")}
    </div>
    <div class="panel flush table-wrap">
      <table>
        <thead><tr>
          <th class="r">#</th>
          <th>Usaha</th>
          ${META.criteria.map((c) => `<th class="r col-num" title="${esc(t(c.label))}">${esc(SHORT_CRIT[c.key] || t(c.label))}<span class="th-max">/${c.max}</span></th>`).join("")}
          <th class="r">Total<span class="th-max">/100</span></th>
          <th>Status</th>
        </tr></thead>
        <tbody>${sorted.map((item) => rowHtml(item, colCount)).join("") || `<tr><td colspan="${colCount}" class="empty">Tidak ada proposal dengan status ini.</td></tr>`}</tbody>
      </table>
    </div>
    ${isAdmin() ? `<div class="page-foot"><button class="btn text danger sm" id="delS">Hapus sesi</button></div>` : ""}`, keep);

  setChatContext({ screening_id: v.id, category: v.category }, `Sesi: ${t(v.title)}`);
  $$(".ftab").forEach((c) => c.addEventListener("click", () => { ui.filter = c.dataset.f; viewScreening({ id: r.id }, true); }));
  bindRowLinks();
  $$("[data-retry]").forEach((b) => b.addEventListener("click", async (e) => {
    e.stopPropagation();
    try { await api(`/proposals/${b.dataset.retry}/retry`, { method: "POST" }); toast("Proposal diproses ulang."); viewScreening({ id: r.id }, true); } catch (er) { toast(er.message, true); }
  }));
  $("#addf").addEventListener("click", () => $("#addpick").click());
  $("#addpick").addEventListener("change", async (e) => {
    if (!e.target.files.length) return;
    const fd = new FormData(); [...e.target.files].forEach((f) => fd.append("files", f));
    e.target.value = "";
    try { const res = await api(`/screenings/${v.id}/files`, { method: "POST", body: fd }); toast(`${res.accepted} proposal ditambahkan.` + (res.rejected.length ? ` ${res.rejected.length} ditolak.` : "")); viewScreening({ id: r.id }, true); } catch (er) { toast(er.message, true); }
  });
  $("#delS")?.addEventListener("click", async () => {
    if (await confirmDialog("Hapus sesi ini?", "Semua hasil dan file proposal di sesi ini akan dihapus permanen.", "Hapus sesi")) {
      await api(`/screenings/${v.id}`, { method: "DELETE" }); toast("Sesi dihapus."); location.hash = `#/b/${v.category}`;
    }
  });
  if (active) schedulePoll(() => viewScreening({ id: r.id }, true), 2500);
}

function rowHtml(i, colCount) {
  const rs = i.ringkas;
  if (i.status === "error") {
    return `<tr><td class="rank">–</td><td colspan="${colCount - 2}"><div class="cell-title">${esc(i.filename)}</div><div class="cell-sub text-bad">Gagal: ${esc(t(i.error))}</div></td>
      <td><button class="btn sm" data-retry="${i.id}">Proses ulang</button></td></tr>`;
  }
  if (!rs) {
    return `<tr><td class="rank muted">…</td><td colspan="${colCount - 1}"><div class="cell-title">${esc(i.filename)}</div><div class="cell-sub"><span class="spin"></span>${esc(i.stage || "Menunggu antrean")}</div></td></tr>`;
  }
  const overridden = i.final_verdict && i.final_verdict !== i.ai_verdict;
  const quotaTag = i.dalam_kuota === true ? `<span class="tag">dalam kuota</span>` : i.dalam_kuota === false ? `<span class="tag">luar kuota</span>` : "";
  const ketuaTxt = rs.nama_ketua && !/tidak terbaca/i.test(rs.nama_ketua) ? rs.nama_ketua : "–";
  const byKey = Object.fromEntries((rs.kriteria || []).map((c) => [c.key, c.skor]));
  const warns = (rs.peringatan || []).map(shortWarn);
  const warnHtml = warns.length
    ? `<div class="warn-line">${esc(warns[0])}${rs.n_peringatan > 1 ? ` (+${rs.n_peringatan - 1} lainnya)` : ""}</div>`
    : (rs.n_peringatan ? `<div class="warn-line">${rs.n_peringatan} peringatan</div>` : "");
  return `<tr class="click" tabindex="0" data-href="#/p/${i.id}">
    <td class="rank num">${i.rank ?? "–"}</td>
    <td><div class="cell-title">${esc(t(rs.nama_usaha))}</div>
        <div class="cell-sub">${esc(t(ketuaTxt))}${rs.npm_ketua ? ` · ${esc(rs.npm_ketua)}` : ""}</div>${warnHtml}</td>
    ${META.criteria.map((c) => `<td class="col-num num">${fmt(byKey[c.key])}</td>`).join("")}
    <td class="total num">${fmt(rs.total)}</td>
    <td><div class="cell-status">${badge(i.effective_verdict)}${overridden ? `<span class="override-tag">diubah</span>` : ""}${quotaTag}</div></td></tr>`;
}

/* ------------------------------------------------------------------ Detail proposal */
async function viewProposal(r, keep = false) {
  const it = await api(`/proposals/${r.id}`);
  const sc = it.screening;
  renderRail({ name: "proposal", cat: sc.category });
  if (it.status !== "done" || !it.result) {
    setMain(`${crumbs(["Beranda", "#/"], [catLabel(sc.category), `#/b/${sc.category}`], [t(sc.title), `#/s/${sc.id}`], it.filename)}
      <div class="panel empty"><b>${it.status === "error" ? "Proposal gagal diproses" : "Proposal masih diproses"}</b>${it.status !== "error" ? `<span class="spin"></span>` : ""}${esc(t(it.error || it.stage || "Mohon tunggu sebentar."))}
      <div><a class="btn" href="#/s/${sc.id}">Kembali ke hasil sesi</a></div></div>`, keep);
    if (it.status !== "error") schedulePoll(() => viewProposal(r, true), 2500);
    return;
  }
  const res = it.result, id = res.identitas, bench = res.benchmark;
  const v = it.effective_verdict, ai = it.ai_verdict;
  const hist = res.riwayat;
  const overridden = it.final_verdict && it.final_verdict !== ai;

  const ringkasan = t((id.ringkasan_usaha || "").replace(/^\(Mode heuristik\)\s*/i, "").trim());
  const ringkasanTampil = ringkasan && !/ringkasan otomatis tidak tersedia/i.test(ringkasan) ? ringkasan : "";
  const ketua = id.nama_ketua && !/tidak terbaca/i.test(id.nama_ketua) ? t(id.nama_ketua) : "";
  const npm = id.npm_ketua && !/tidak terbaca/i.test(id.npm_ketua) ? id.npm_ketua : "";
  const lvl = (w) => (w.level === "danger" ? "danger" : w.level === "info" ? "info" : "warn");
  const kel = res.kelengkapan;
  const kelAda = kel.items.filter((k) => k.ada).length;
  const kesimpulanTampil = res.kesimpulan && !/mode heuristik, tanpa ai/i.test(res.kesimpulan) ? t(res.kesimpulan) : "";

  const checkHtml = (c) => {
    const lbl = { ok: "Sesuai", fail: "Keliru", warn: "Perlu dicek", na: "Tidak ada" }[c.status] || "–";
    return `<div class="check ${c.status}"><b>${esc(t(c.label))}</b><span class="cst">${lbl}</span>${c.status !== "na" ? `<span class="cdetail">${esc(t(c.detail))}</span>` : ""}</div>`;
  };

  setMain(`
    ${crumbs(["Beranda", "#/"], [catLabel(sc.category), `#/b/${sc.category}`], [t(sc.title), `#/s/${sc.id}`], "Detail")}
    <div class="detail-head">
      <div>
        <h1>${esc(t(id.nama_usaha || it.filename))}</h1>
        <div class="kv"><span>Ketua <b>${esc(ketua || "–")}</b></span><span>NPM <b>${esc(npm || "–")}</b></span>
          ${id.program_studi ? `<span>Prodi <b>${esc(t(id.program_studi))}</b></span>` : ""}${id.dosen_pembimbing ? `<span>Pembimbing <b>${esc(t(id.dosen_pembimbing))}</b></span>` : ""}
          ${id.anggota.length ? `<span>Anggota <b>${esc(t(id.anggota.map((a) => a.nama).join(", ")))}</b></span>` : ""}</div>
        ${ringkasanTampil ? `<p class="summary">${esc(ringkasanTampil)}</p>` : ""}
      </div>
      <div class="detail-status">
        <div class="cell-status">${badge(v)}${overridden ? `<span class="override-tag">Keputusan panitia</span>` : ""}</div>
        <div class="detail-score num"><b>${fmt(res.skor.total)}</b>/100${it.rank ? ` · Peringkat ${it.rank}` : ""}</div>
        <a class="btn sm" href="/api/proposals/${it.id}/pdf" target="_blank" rel="noopener" title="${esc(it.filename)}">Buka PDF (${res.dokumen.halaman} hal.)</a>
      </div>
    </div>

    ${res.peringatan.length ? `<div class="warns">${res.peringatan.map((w) => notice(lvl(w), esc(t(w.text)))).join("")}</div>` : ""}

    <div class="grid-2">
      <div class="stack">
        ${hist.matches.length === 0
          ? `<div class="panel"><p class="clear-note">Riwayat penerima dana: tidak ada kecocokan dengan penerima dana sebelumnya.</p></div>`
          : `<section class="panel" aria-labelledby="h-riw"><h2 id="h-riw" class="panel-title">Riwayat penerima dana</h2>
              ${hist.matches.map((m) => `<div class="match ${m.level}"><div class="ttl">${m.level === "hard" ? "Gugur otomatis" : "Perlu verifikasi"}: ${esc({ npm: "kecocokan NPM", nama: "kecocokan nama", usaha: "ide usaha mirip" }[m.type] || m.type)}</div>
                <div>${esc(t(m.reason))}</div>
                ${m.evidence ? `<div class="ev">“…${esc(t(m.evidence))}…”</div>` : ""}</div>`).join("")}</section>`}

        <section class="panel" aria-labelledby="h-skor">
          <div class="panel-head"><h2 id="h-skor" class="panel-title">Penilaian</h2><button class="btn text sm" id="toggleAll" type="button">Buka semua</button></div>
          <div class="score-row"><span class="big num">${fmt(res.skor.total)} / 100</span>
            ${bench ? `<span class="bm">Rata-rata pemenang: <b>${fmt(bench.total_mean)}</b></span>` : ""}</div>
          ${res.skor.kriteria.map((c) => critHtml(c, bench)).join("")}
        </section>

        ${kesimpulanTampil || res.red_flags.length ? `<section class="panel"><h2 class="panel-title">Kesimpulan</h2>${kesimpulanTampil ? `<p class="summary-p">${esc(kesimpulanTampil)}</p>` : ""}
          ${res.red_flags.length ? `<ol class="plain flag-list">${res.red_flags.map((f) => `<li>${esc(t(f.keterangan))}</li>`).join("")}</ol>` : ""}</section>` : ""}
      </div>

      <div class="side-stick">
        <section class="panel" aria-labelledby="h-dec">
          <h2 id="h-dec" class="panel-title">Keputusan panitia</h2>
          <div class="dec-form">
            <select id="dv" aria-label="Keputusan akhir"><option value="">Ikuti rekomendasi sistem (${esc(verdictLabel(ai))})</option>
              ${["layak", "pertimbangkan", "tidak_layak", "diskualifikasi"].map((k) => `<option value="${k}" ${it.final_verdict === k ? "selected" : ""}>${esc(verdictLabel(k))}</option>`).join("")}</select>
            <textarea id="dn" aria-label="Catatan" placeholder="Catatan (opsional)">${esc(it.final_note || "")}</textarea>
            <div class="dec-actions"><button class="btn primary" id="saveDec" disabled>Simpan keputusan</button><span class="dec-state" id="decState" hidden>Belum disimpan</span></div>
          </div>
        </section>

        <section class="panel" aria-labelledby="h-keu">
          <h2 id="h-keu" class="panel-title">Verifikasi keuangan</h2>
          <div class="checks">${res.keuangan.checks.map(checkHtml).join("")}</div>
        </section>

        <details class="panel compl-det">
          <summary><span>Kelengkapan dokumen</span><span class="cmeta num">${kel.persen}% (${kelAda}/${kel.items.length})</span></summary>
          <ul class="compl">${kel.items.map((k) => `<li class="${k.ada ? "y" : "n"}"><span>${esc(t(k.label))}</span><span class="cst">${k.ada ? "Ada" : "Belum"}</span></li>`).join("")}</ul>
        </details>
      </div>
    </div>`, keep);

  setChatContext({ proposal_id: it.id, screening_id: sc.id, category: sc.category }, `Proposal: ${t(id.nama_usaha || it.filename)}`);

  const heads = $$(".crit-head");
  const syncAll = () => { $("#toggleAll").textContent = heads.every((h) => h.getAttribute("aria-expanded") === "true") ? "Tutup semua" : "Buka semua"; };
  const setOpen = (h, open) => {
    h.setAttribute("aria-expanded", open);
    $("#" + h.getAttribute("aria-controls")).hidden = !open;
    const tg = $(".tog", h);
    if (tg) tg.textContent = open ? "–" : "+";
  };
  heads.forEach((h) => h.addEventListener("click", () => { setOpen(h, h.getAttribute("aria-expanded") !== "true"); syncAll(); }));
  $("#toggleAll").addEventListener("click", () => { const open = !heads.every((h) => h.getAttribute("aria-expanded") === "true"); heads.forEach((h) => setOpen(h, open)); syncAll(); });

  const orig = { v: it.final_verdict || "", n: it.final_note || "" };
  const dirty = () => $("#dv").value !== orig.v || $("#dn").value !== orig.n;
  const syncDec = () => { const d = dirty(); $("#saveDec").disabled = !d; $("#decState").hidden = !d; };
  $("#dv").addEventListener("change", syncDec);
  $("#dn").addEventListener("input", syncDec);
  $("#saveDec").addEventListener("click", async () => {
    try {
      await jpost(`/proposals/${it.id}/decision`, { final_verdict: $("#dv").value || null, note: $("#dn").value }, "PATCH");
      toast("Keputusan disimpan."); viewProposal(r, true);
    } catch (e) { toast(e.message, true); }
  });
}

function critHtml(c, bench) {
  const avg = bench?.criteria_mean?.[c.key];
  const bid = `cb-${esc(c.key)}`;
  const list = (xs) => xs.map((x) => `<li>${esc(t(x))}</li>`).join("") || "<li class='muted'>–</li>";
  return `<div class="crit">
    <button class="crit-head" type="button" aria-expanded="false" aria-controls="${bid}">
      <span class="crit-info"><span class="crit-name">${esc(t(c.label))}</span>${avg != null ? `<span class="crit-avg">rata-rata ${fmt(avg)}</span>` : ""}</span>
      <span class="sc num">${fmt(c.skor)}<small> / ${c.max}</small></span><span class="tog" aria-hidden="true">+</span>
    </button>
    <div class="crit-body" id="${bid}" hidden>
      ${c.sub.map((s) => `<div class="subrow ${s.capped ? "capped" : ""}"><div class="t">${esc(t(s.label))}</div><div class="s num">${fmt(s.skor)}<small>/${s.max}</small></div>
        ${s.bukti ? `<blockquote>${esc(t(s.bukti))}</blockquote>` : ""}${s.alasan ? `<div class="why">${esc(t(s.alasan))}</div>` : ""}</div>`).join("")}
      <div class="cols-3">
        <div><h4>Kekuatan</h4><ul>${list(c.kekuatan)}</ul></div>
        <div><h4>Kelemahan</h4><ul>${list(c.kelemahan)}</ul></div>
        <div><h4>Saran</h4><ul>${list(c.saran)}</ul></div>
      </div>
    </div></div>`;
}

/* ------------------------------------------------------------------ Penerima dana sebelumnya */
async function viewPemenang() {
  const [winners, audit] = await Promise.all([api("/winners"), api("/winners/audit")]);
  const filter = { q: "", batch: "" };
  const admin = isAdmin();
  setMain(`
    <div class="page-head"><div><h1>Penerima dana sebelumnya</h1>${!admin ? `<p class="sub">Mode baca saja. Hanya Admin yang dapat menambah, mengubah, atau menghapus data penerima.</p>` : ""}</div>
      ${admin ? `<div class="head-actions"><button class="btn" id="addW">Tambah manual</button><button class="btn primary" id="impB">Impor dari Excel</button></div>` : ""}</div>
    ${audit.ganda.length ? `<details class="dup"><summary><span><b>${audit.ganda.length} peserta tercatat lolos di lebih dari satu batch.</b></span><span class="act">Lihat daftar</span></summary>
      <div class="dup-table table-wrap"><table><thead><tr><th>Ketua</th><th>NPM</th><th>Riwayat lolos</th></tr></thead><tbody>
        ${audit.ganda.map((g) => `<tr><td><b>${esc(t(g.nama_ketua))}</b></td><td class="num">${esc(g.npm)}</td>
          <td>${g.riwayat.map((x) => `${esc(x.batch)}: ${esc(t(x.nama_usaha.split(":")[0]))}`).join(" · ")}</td></tr>`).join("")}
      </tbody></table></div></details>` : ""}
    ${audit.tanpa_npm.length ? `<div class="warns">${notice("warn", `${audit.tanpa_npm.length} penerima tanpa NPM (dicek lewat nama).`)}</div>` : ""}
    <div class="toolbar"><div class="grow"><input id="q" type="search" placeholder="Cari nama, usaha, atau NPM" aria-label="Cari penerima"></div>
      <select id="bf" aria-label="Saring batch"><option value="">Semua batch</option>${META.batches.map((b) => `<option value="${b.id}">${esc(b.name)} (${b.jumlah})</option>`).join("")}</select>
      <span class="count" id="wcount" aria-live="polite"></span></div>
    <div class="panel flush"><div class="table-wrap"><table><thead><tr><th>Usaha</th><th>Ketua</th><th>NPM</th><th>Bidang</th><th>Batch</th>${admin ? "<th></th>" : ""}</tr></thead><tbody id="wb"></tbody></table></div><div id="pw-pager"></div></div>
    <h2 class="sec">Kelola batch</h2>
    <div class="panel flush table-wrap"><table><thead><tr><th>Batch</th><th>Periode</th><th class="r">Penerima</th>${admin ? "<th></th>" : ""}</tr></thead><tbody>
      ${META.batches.map((b) => `<tr><td class="cell-title">${esc(b.name)}</td><td>${esc(b.period || "–")}</td><td class="r num">${b.jumlah}</td>${admin ? `<td class="row-actions"><button class="btn text danger sm" data-delb="${b.id}">Hapus batch</button></td>` : ""}</tr>`).join("") || `<tr><td colspan="${admin ? 4 : 3}" class="empty">Belum ada batch.</td></tr>`}
    </tbody></table></div>`);

  setChatContext({}, "Penerima dana");
  const per = 10;
  let page = 1;
  const draw = () => {
    const q = filter.q.toLowerCase();
    const rows = winners.filter((w) => (!filter.batch || w.batch_id == filter.batch) && (!q || `${w.nama_usaha} ${w.nama_ketua} ${w.npm || ""}`.toLowerCase().includes(q)));
    const totalPages = Math.max(1, Math.ceil(rows.length / per));
    page = Math.min(page, totalPages);
    const slice = rows.slice((page - 1) * per, page * per);
    $("#wcount").textContent = filter.q || filter.batch ? `${rows.length} dari ${winners.length} penerima` : `${winners.length} penerima`;
    $("#wb").innerHTML = slice.map((w) => `<tr><td><div class="cell-title clamp-2" title="${esc(t(w.nama_usaha))}">${esc(t(w.nama_usaha))}</div></td><td>${esc(t(w.nama_ketua))}</td><td class="num">${esc(w.npm || "–")}</td>
      <td>${esc(w.kategori ? catLabel(w.kategori) : "–")}</td><td><span class="tag">${esc(w.batch_name)}</span></td>
      ${admin ? `<td class="row-actions"><button class="btn text sm" data-editw="${w.id}">Ubah</button><button class="btn text danger sm" data-delw="${w.id}" aria-label="Hapus ${esc(w.nama_ketua)}">Hapus</button></td>` : ""}</tr>`).join("")
      || `<tr><td colspan="${admin ? 6 : 5}" class="empty">${winners.length ? "Tidak ada penerima yang cocok dengan pencarian." : "Belum ada data penerima."}</td></tr>`;
    $("#pw-pager").innerHTML = pagerHtml(page, per, rows.length, "data-pw");
    $$("#pw-pager [data-pw]").forEach((b) => b.addEventListener("click", () => { page = +b.dataset.pw; draw(); }));
    if (admin) {
      $$("[data-editw]").forEach((b) => b.addEventListener("click", () => dialogWinner(winners.find((x) => x.id == b.dataset.editw))));
      $$("[data-delw]").forEach((b) => b.addEventListener("click", async () => {
        if (await confirmDialog("Hapus penerima ini?", "Peserta ini tidak lagi dicek pada screening berikutnya.")) { await api(`/winners/${b.dataset.delw}`, { method: "DELETE" }); toast("Penerima dihapus."); await reloadPemenang(); }
      }));
    }
  };
  draw();
  $("#q").addEventListener("input", (e) => { filter.q = e.target.value; page = 1; draw(); });
  $("#bf").addEventListener("change", (e) => { filter.batch = e.target.value; page = 1; draw(); });
  if (admin) {
    $$("[data-delb]").forEach((b) => b.addEventListener("click", async () => {
      if (await confirmDialog("Hapus seluruh batch?", "Semua penerima pada batch ini akan dihapus dari basis data pengecekan.", "Hapus batch")) { await api(`/batches/${b.dataset.delb}`, { method: "DELETE" }); toast("Batch dihapus."); await reloadPemenang(); }
    }));
    $("#impB").addEventListener("click", dialogImport);
    $("#addW").addEventListener("click", () => dialogWinner(null));
  }
}

async function reloadPemenang() {
  await refreshMeta();
  renderRail({ name: "pemenang" });
  await viewPemenang();
}

function dialogImport() {
  const d = $("#dlg");
  d.innerHTML = `<h3>Impor batch dari Excel</h3>
    <p>Wajib ada kolom <b>NAMA USAHA</b>, <b>NAMA KETUA</b>, dan <b>NPM</b>.</p>
    <div class="field"><label for="ibn">Nama batch</label><input id="ibn" type="text" placeholder="PMW 2026 Batch 1"></div>
    <div class="field"><label for="ibp">Periode <span class="opt">(opsional)</span></label><input id="ibp" type="text" placeholder="Juni 2026"></div>
    <div class="field"><label for="ibf">File Excel (.xlsx)</label><input id="ibf" type="file" accept=".xlsx"></div>
    <div class="actions"><button class="btn" id="ibx">Batal</button><button class="btn primary" id="ibo">Impor</button></div>`;
  d.showModal();
  $("#ibx").onclick = () => d.close();
  $("#ibo").onclick = async () => {
    const f = $("#ibf").files[0];
    if (!f || !$("#ibn").value.trim()) { toast("Isi nama batch dan pilih file Excel.", true); return; }
    const fd = new FormData(); fd.append("name", $("#ibn").value); fd.append("period", $("#ibp").value); fd.append("file", f);
    const btn = $("#ibo"); btn.disabled = true; btn.innerHTML = `<span class="spin"></span>Mengimpor…`;
    try {
      const res = await api("/batches/import", { method: "POST", body: fd });
      d.close(); toast(`${res.imported} penerima diimpor${res.tanpa_npm ? ` (${res.tanpa_npm} tanpa NPM)` : ""}.`); await reloadPemenang();
    } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = "Impor"; }
  };
}

function dialogWinner(w) {
  if (!META.batches.length) { toast("Impor batch dari Excel terlebih dahulu.", true); return; }
  const d = $("#dlg");
  const editing = !!w;
  d.innerHTML = `<h3>${editing ? "Ubah penerima" : "Tambah penerima"}</h3>
    <div class="field"><label for="wb_b">Batch</label><select id="wb_b">${META.batches.map((b) => `<option value="${b.id}" ${editing && w.batch_id === b.id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select></div>
    <div class="field"><label for="wb_u">Nama usaha</label><input id="wb_u" type="text" value="${esc(w?.nama_usaha || "")}"></div>
    <div class="field"><label for="wb_k">Nama ketua</label><input id="wb_k" type="text" value="${esc(w?.nama_ketua || "")}"></div>
    <div class="field"><label for="wb_n">NPM <span class="opt">(opsional)</span></label><input id="wb_n" type="text" inputmode="numeric" value="${esc(w?.npm || "")}"></div>
    <div class="field"><label for="wb_c">Bidang <span class="opt">(opsional)</span></label><select id="wb_c"><option value="">–</option>${META.categories.map((c) => `<option value="${c.key}" ${editing && w.kategori === c.key ? "selected" : ""}>${esc(t(c.label))}</option>`).join("")}</select></div>
    <div class="actions"><button class="btn" id="wx">Batal</button><button class="btn primary" id="wo">${editing ? "Simpan perubahan" : "Simpan"}</button></div>`;
  enhanceSelects(d);
  d.showModal();
  $("#wx").onclick = () => d.close();
  $("#wo").onclick = async () => {
    const body = { batch_id: +$("#wb_b").value, nama_usaha: $("#wb_u").value, nama_ketua: $("#wb_k").value, npm: $("#wb_n").value, kategori: $("#wb_c").value || null };
    if (!body.nama_usaha.trim() || !body.nama_ketua.trim()) { toast("Nama usaha dan nama ketua wajib diisi.", true); return; }
    try {
      if (editing) await api(`/winners/${w.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      else await jpost("/winners", body);
      d.close(); toast(editing ? "Perubahan disimpan." : "Penerima ditambahkan."); await reloadPemenang();
    } catch (e) { toast(e.message, true); }
  };
}

/* ------------------------------------------------------------------ Pengaturan dan rubrik */
async function viewPengaturan() {
  const s = META.settings;
  setMain(`
    <div class="page-head"><div><h1>Pengaturan dan rubrik</h1></div></div>
    <form id="setForm" novalidate>
    <div class="grid-2-eq">
      <section class="panel">
        <h2 class="panel-title">Ambang kelolosan</h2>
        <div class="field"><label for="tl">Skor minimum “Layak didanai”</label><input id="tl" type="number" min="1" max="100" value="${s.threshold_layak}">
          <p class="bench">Rata-rata pemenang <b>${META.benchmarks?.overall?.winners?.total_mean ?? "–"}</b> · tidak lolos <b>${META.benchmarks?.overall?.non_winners?.total_mean ?? "–"}</b>.</p></div>
        <div class="field"><label for="tp">Skor minimum “Dipertimbangkan”</label><input id="tp" type="number" min="0" max="99" value="${s.threshold_pertimbangkan}"><span class="hint">Harus lebih kecil dari ambang “Layak didanai”.</span></div>
        <div class="field"><label for="mb">Plafon dana (Rp) <span class="opt">(opsional)</span></label><input id="mb" type="number" min="0" value="${s.max_budget ?? ""}" placeholder="Kosongkan bila tidak ada"></div>
        <h3 class="sub-h">Kuota penerima per bidang</h3>
        <p class="hint sub-hint">Kosongkan bila tanpa kuota.</p>
        <div class="quota-grid">${META.categories.map((c) => `<div class="field"><label for="q_${c.key}">${esc(t(c.label))}</label><input id="q_${c.key}" data-q="${c.key}" type="number" min="0" value="${s.quota?.[c.key] ?? ""}" placeholder="Tanpa kuota"></div>`).join("")}</div>
      </section>
      <section class="panel">
        <h2 class="panel-title">Sensitivitas dan catatan AI</h2>
        <div class="field"><label for="nm">Kemiripan nama orang (%)</label><input id="nm" type="number" min="60" max="100" value="${s.name_match_threshold}"></div>
        <div class="field"><label for="tm">Kemiripan judul usaha (%)</label><input id="tm" type="number" min="50" max="100" value="${s.title_similarity_threshold}"></div>
        <div class="field"><label for="ci">Catatan untuk AI <span class="opt">(opsional)</span></label><textarea id="ci" placeholder="Contoh: prioritaskan usaha berbasis bahan baku lokal.">${esc(s.custom_instructions)}</textarea></div>
      </section>
    </div>
    <div class="savebar"><span class="state" id="setState">Semua perubahan tersimpan.</span><button class="btn primary" id="saveS" type="submit" disabled>Simpan pengaturan</button></div>
    </form>
    <h2 class="sec">Rubrik penilaian (total 100)</h2>
    <div class="panel flush table-wrap"><table class="rubric-table"><thead><tr><th>Kriteria</th><th>Sub-kriteria</th><th class="r">Bobot</th></tr></thead><tbody>
      ${META.criteria.map((c) => `<tr><td><div class="crit-label">${esc(t(c.label))}</div><div class="cell-sub">${esc(t(c.question))}</div></td>
        <td><ul class="plain">${c.sub.map((x) => `<li>${esc(t(x.label))} <span class="muted">(${x.max})</span></li>`).join("")}</ul></td><td class="total num">${c.max}</td></tr>`).join("")}
    </tbody></table></div>`);

  setChatContext({}, "Pengaturan");
  const form = $("#setForm"), btn = $("#saveS"), state = $("#setState");
  const snap = () => JSON.stringify([...form.querySelectorAll("input,textarea,select")].map((el) => [el.id, el.value]));
  let init = snap();
  const sync = () => {
    const d = snap() !== init;
    btn.disabled = !d;
    state.textContent = d ? "Ada perubahan belum disimpan." : "Semua perubahan tersimpan.";
    state.classList.toggle("dirty", d);
  };
  form.addEventListener("input", sync);
  form.addEventListener("change", sync);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const quota = {}; $$("[data-q]").forEach((i) => { if (i.value) quota[i.dataset.q] = +i.value; });
    btn.disabled = true;
    try {
      await jpost("/settings", {
        threshold_layak: +$("#tl").value, threshold_pertimbangkan: +$("#tp").value, quota,
        max_budget: $("#mb").value ? +$("#mb").value : null, name_match_threshold: +$("#nm").value,
        title_similarity_threshold: +$("#tm").value, custom_instructions: $("#ci").value,
      }, "PUT");
      toast("Pengaturan disimpan."); await refreshMeta(); init = snap(); sync();
    } catch (e) { toast(e.message, true); sync(); }
  });
}

/* ------------------------------------------------------------------ Kelola pengguna (Admin) */
async function viewPengguna() {
  const data = await api("/users");
  const pending = data.items.filter((u) => u.status === "pending");
  const others = data.items.filter((u) => u.status !== "pending");
  const filter = { q: "", role: "", status: "" };
  const statusBadge = (st) => {
    if (st === "active") return `<span class="badge v-layak">Aktif</span>`;
    if (st === "pending") return `<span class="badge v-pertimbangkan">Menunggu</span>`;
    return `<span class="badge v-tidak_layak">Nonaktif</span>`;
  };
  setMain(`
    <div class="page-head">
      <div><h1>Kelola pengguna</h1><p class="sub">Setujui pendaftar baru, atur peran Admin/Reviewer, atau tambahkan akun panitia secara langsung.</p></div>
      <div class="head-actions"><button class="btn primary" id="addUserBtn">Tambah pengguna</button></div>
    </div>
    ${pending.length ? `
      <section class="panel pending-panel" style="margin-bottom:var(--s5)" aria-labelledby="pend-h">
        <h2 id="pend-h" class="panel-title">Menunggu persetujuan (${pending.length})</h2>
        ${pending.map((u) => `<div class="pending-row">
          <div><div class="cell-title">${esc(u.full_name)}</div><div class="cell-sub">@${esc(u.username)}${u.email ? ` · ${esc(u.email)}` : ""} · Mendaftar ${esc(fdate(u.created_at))}</div></div>
          <div class="pending-acts">
            <button class="btn primary sm" data-approve="${u.id}" data-role="reviewer">Setujui Reviewer</button>
            <button class="btn sm" data-approve="${u.id}" data-role="admin">Jadikan Admin</button>
            <button class="btn text danger sm" data-reject="${u.id}">Tolak</button>
          </div>
        </div>`).join("")}
      </section>
    ` : ""}
    <div class="toolbar">
      <div class="grow"><input id="uq" type="search" placeholder="Cari nama, username, atau email" aria-label="Cari pengguna"></div>
      <select id="urf" aria-label="Saring peran">
        <option value="">Semua peran</option>
        <option value="admin">Admin</option>
        <option value="reviewer">Reviewer</option>
      </select>
      <select id="usf" aria-label="Saring status">
        <option value="">Semua status</option>
        <option value="active">Aktif</option>
        <option value="disabled">Nonaktif</option>
      </select>
      <span class="count" id="ucount" aria-live="polite"></span>
    </div>
    <div class="panel flush">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Nama</th><th>Username &amp; Email</th><th>Peran</th><th>Status</th><th>Terdaftar</th><th></th></tr></thead>
          <tbody id="ub"></tbody>
        </table>
      </div>
      <div id="pu-pager"></div>
    </div>`);

  setChatContext({}, "Kelola pengguna");
  const reload = async () => { await refreshMeta(); renderRail({ name: "pengguna" }); await viewPengguna(); };

  const per = 10;
  let page = 1;
  const draw = () => {
    const q = filter.q.toLowerCase();
    const rows = others.filter((u) =>
      (!filter.role || u.role === filter.role) &&
      (!filter.status || u.status === filter.status) &&
      (!q || `${u.full_name} ${u.username} ${u.email || ""}`.toLowerCase().includes(q))
    );
    const totalPages = Math.max(1, Math.ceil(rows.length / per));
    page = Math.min(page, totalPages);
    const slice = rows.slice((page - 1) * per, page * per);
    const filtered = !!(filter.q || filter.role || filter.status);
    $("#ucount").textContent = filtered ? `${rows.length} dari ${others.length} pengguna` : `${others.length} pengguna`;
    $("#ub").innerHTML = slice.map((u) => {
      const self = u.id === AUTH.user?.id;
      return `<tr>
        <td><div class="cell-title">${esc(u.full_name)}${self ? ` <span class="override-tag">(Anda)</span>` : ""}</div></td>
        <td><div class="num">@${esc(u.username)}</div>${u.email ? `<div class="cell-sub">${esc(u.email)}</div>` : ""}</td>
        <td><span class="tag">${u.role === "admin" ? "Admin" : "Reviewer"}</span></td>
        <td>${statusBadge(u.status)}</td>
        <td class="small muted">${esc(fdate(u.created_at))}</td>
        <td class="row-actions">
          ${!self ? `
            <button class="btn text sm" data-role-toggle="${u.id}" data-next-role="${u.role === "admin" ? "reviewer" : "admin"}">${u.role === "admin" ? "Jadikan Reviewer" : "Jadikan Admin"}</button>
            <button class="btn text sm" data-status-toggle="${u.id}" data-next-status="${u.status === "active" ? "disabled" : "active"}">${u.status === "active" ? "Nonaktifkan" : "Aktifkan"}</button>
            <button class="btn text sm" data-reset-pw="${u.id}" data-uname="${esc(u.username)}">Reset sandi</button>
            <button class="btn text danger sm" data-del-user="${u.id}" data-uname="${esc(u.full_name)}">Hapus</button>
          ` : `<span class="small muted">–</span>`}
        </td>
      </tr>`;
    }).join("") || `<tr><td colspan="6" class="empty">${others.length ? "Tidak ada pengguna yang cocok dengan filter." : "Belum ada pengguna aktif."}</td></tr>`;

    $("#pu-pager").innerHTML = pagerHtml(page, per, rows.length, "data-pu");
    $$("#pu-pager [data-pu]").forEach((b) => b.addEventListener("click", () => { page = +b.dataset.pu; draw(); }));
    $$("[data-role-toggle]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await jpost(`/users/${b.dataset.roleToggle}`, { role: b.dataset.nextRole }, "PATCH");
        toast("Peran pengguna diperbarui."); await reload();
      } catch (e) { toast(e.message, true); }
    }));
    $$("[data-status-toggle]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await jpost(`/users/${b.dataset.statusToggle}`, { status: b.dataset.nextStatus }, "PATCH");
        toast("Status pengguna diperbarui."); await reload();
      } catch (e) { toast(e.message, true); }
    }));
    $$("[data-reset-pw]").forEach((b) => b.addEventListener("click", () => dialogResetPassword(+b.dataset.resetPw, b.dataset.uname)));
    $$("[data-del-user]").forEach((b) => b.addEventListener("click", async () => {
      if (await confirmDialog("Hapus pengguna ini?", `Akun ${b.dataset.uname} akan dihapus permanen.`)) {
        try { await api(`/users/${b.dataset.delUser}`, { method: "DELETE" }); toast("Pengguna dihapus."); await reload(); }
        catch (e) { toast(e.message, true); }
      }
    }));
  };
  draw();

  $("#uq").addEventListener("input", (e) => { filter.q = e.target.value; page = 1; draw(); });
  $("#urf").addEventListener("change", (e) => { filter.role = e.target.value; page = 1; draw(); });
  $("#usf").addEventListener("change", (e) => { filter.status = e.target.value; page = 1; draw(); });
  $("#addUserBtn").addEventListener("click", () => dialogAddUser(reload));
  $$("[data-approve]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await jpost(`/users/${b.dataset.approve}`, { status: "active", role: b.dataset.role }, "PATCH");
      toast("Pengguna disetujui."); await reload();
    } catch (e) { toast(e.message, true); }
  }));
  $$("[data-reject]").forEach((b) => b.addEventListener("click", async () => {
    if (await confirmDialog("Tolak pendaftaran ini?", "Akun pendaftar akan dihapus.", "Tolak")) {
      try { await api(`/users/${b.dataset.reject}`, { method: "DELETE" }); toast("Pendaftaran ditolak."); await reload(); }
      catch (e) { toast(e.message, true); }
    }
  }));
}

function dialogAddUser(onDone) {
  const d = $("#dlg");
  d.innerHTML = `<h3>Tambah pengguna</h3>
    <p>Akun yang dibuat Admin langsung aktif dan dapat digunakan untuk masuk.</p>
    <div class="field"><label for="nu_n">Nama lengkap</label><input id="nu_n" type="text" placeholder="Nama panitia / admin"></div>
    <div class="field"><label for="nu_u">Username</label><input id="nu_u" type="text" placeholder="huruf kecil, angka, titik, atau _"></div>
    <div class="field"><label for="nu_e">Email</label><input id="nu_e" type="email" placeholder="nama@kampus.ac.id"></div>
    <div class="field"><label for="nu_r">Peran</label><select id="nu_r"><option value="reviewer">Reviewer / Panitia</option><option value="admin">Admin</option></select></div>
    <div class="field"><label for="nu_p">Kata sandi awal</label><input id="nu_p" type="password" placeholder="Minimal 8 karakter"></div>
    <div class="actions"><button class="btn" id="nux">Batal</button><button class="btn primary" id="nuo">Tambah</button></div>`;
  enhanceSelects(d);
  enhancePasswords(d);
  d.showModal();
  $("#nux").onclick = () => d.close();
  $("#nuo").onclick = async () => {
    const body = { full_name: $("#nu_n").value.trim(), username: $("#nu_u").value.trim(), email: $("#nu_e").value.trim(), role: $("#nu_r").value, password: $("#nu_p").value };
    if (!body.full_name || !body.username || !body.email || !body.password) { toast("Semua kolom wajib diisi.", true); return; }
    try {
      await jpost("/users", body);
      d.close(); toast("Pengguna ditambahkan."); await onDone();
    } catch (e) { toast(e.message, true); }
  };
}

/* ------------------------------------------------------------------ Log aktivitas (Admin) */
const AUDIT_META = {
  register_admin: { label: "Registrasi Admin", cls: "v-layak" },
  register_pending: { label: "Pendaftaran baru", cls: "v-pertimbangkan" },
  login_success: { label: "Login berhasil", cls: "v-layak" },
  login_failed: { label: "Login gagal", cls: "v-tidak_layak" },
  login_rate_limited: { label: "Login dibatasi", cls: "v-diskualifikasi" },
  logout: { label: "Logout", cls: "v-tidak_layak" },
  csrf_blocked: { label: "CSRF diblokir", cls: "v-diskualifikasi" },
  profile_updated: { label: "Profil diubah", cls: "v-layak" },
  password_changed: { label: "Sandi diubah", cls: "v-pertimbangkan" },
  user_created: { label: "Pengguna dibuat", cls: "v-layak" },
  user_updated: { label: "Pengguna diubah", cls: "v-pertimbangkan" },
  user_deleted: { label: "Pengguna dihapus", cls: "v-diskualifikasi" },
  settings_updated: { label: "Pengaturan diubah", cls: "v-pertimbangkan" },
  batch_imported: { label: "Batch diimpor", cls: "v-layak" },
  batch_deleted: { label: "Batch dihapus", cls: "v-diskualifikasi" },
  winner_added: { label: "Penerima ditambah", cls: "v-layak" },
  winner_updated: { label: "Penerima diubah", cls: "v-pertimbangkan" },
  winner_deleted: { label: "Penerima dihapus", cls: "v-diskualifikasi" },
  screening_created: { label: "Sesi dibuat", cls: "v-layak" },
  screening_updated: { label: "Sesi diubah", cls: "v-pertimbangkan" },
  screening_deleted: { label: "Sesi dihapus", cls: "v-diskualifikasi" },
  screening_exported: { label: "Ekspor Excel", cls: "v-layak" },
  files_added: { label: "Unggah PDF", cls: "v-layak" },
  proposal_decision: { label: "Keputusan proposal", cls: "v-pertimbangkan" },
  proposal_retried: { label: "Proses ulang proposal", cls: "v-pertimbangkan" },
  proposal_deleted: { label: "Proposal dihapus", cls: "v-diskualifikasi" },
  proposal_pdf_viewed: { label: "Lihat PDF proposal", cls: "v-tidak_layak" },
  chat_asked: { label: "Tanya Asisten AI", cls: "v-tidak_layak" },
  api_activity: { label: "Aktivitas API", cls: "v-tidak_layak" },
};
const auditInfo = (ev) => AUDIT_META[ev] || { label: ev, cls: "v-tidak_layak" };

async function viewLog() {
  const state = {
    q: "",
    event: "",
    page: 1,
    per: 20,
    total: 0,
    cursors: [null], // cursors[page - 1] = before_id untuk halaman tersebut
    cache: new Map(), // page -> { items, has_more, next_cursor }
  };
  setMain(`
    <div class="page-head">
      <div><h1>Log aktivitas</h1><p class="sub">Riwayat kejadian keamanan dan aktivitas pengguna yang tercatat oleh sistem.</p></div>
      <div class="head-actions"><button class="btn" id="logRefresh" type="button">Muat ulang</button></div>
    </div>
    <div class="toolbar">
      <div class="grow"><input id="lq" type="search" placeholder="Cari kejadian, username, IP, atau detail" aria-label="Cari log aktivitas"></div>
      <select id="lef" aria-label="Saring jenis kejadian"><option value="">Semua kejadian</option></select>
      <span class="count" id="lcount" aria-live="polite"></span>
    </div>
    <div class="panel flush">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Waktu</th><th>Kejadian</th><th>Pengguna</th><th>IP</th><th>Detail</th></tr></thead>
          <tbody id="lb"></tbody>
        </table>
      </div>
      <div id="log-pager"></div>
    </div>`);

  setChatContext({}, "Log aktivitas");

  let lastEventsKey = "";
  let syncingEvents = false;
  let reqSeq = 0;

  const renderPage = (items, hasMore) => {
    const filtered = !!(state.q.trim() || state.event);
    $("#lcount").textContent = filtered ? `${state.total} log cocok` : `${state.total} log`;
    $("#lb").innerHTML = items.map((row) => {
      const info = auditInfo(row.event);
      return `<tr>
        <td class="small muted">${esc(fdate(row.created_at))}</td>
        <td><span class="badge ${esc(info.cls)}" title="${esc(row.event)}">${esc(info.label)}</span></td>
        <td class="num">${row.actor_username ? `@${esc(row.actor_username)}` : `<span class="muted">–</span>`}</td>
        <td class="small num muted">${esc(row.ip || "–")}</td>
        <td class="small">${row.detail ? esc(row.detail) : `<span class="muted">–</span>`}</td>
      </tr>`;
    }).join("") || `<tr><td colspan="5" class="empty">${filtered ? "Tidak ada log yang cocok dengan filter." : "Belum ada catatan aktivitas."}</td></tr>`;

    const totalPages = Math.max(1, Math.ceil(state.total / state.per));
    const showPager = state.total > state.per || state.page > 1 || hasMore;
    if (!showPager) {
      $("#log-pager").innerHTML = "";
      return;
    }
    const start = (state.page - 1) * state.per + 1;
    const end = Math.min((state.page - 1) * state.per + items.length, state.total);
    $("#log-pager").innerHTML = `<div class="pager"><span>Menampilkan ${items.length ? `${start}–${end}` : 0} dari ${state.total}</span><div class="pages">
      <button class="btn sm" data-lp="${state.page - 1}" ${state.page <= 1 ? "disabled" : ""}>Sebelumnya</button><span>${state.page} / ${totalPages}</span>
      <button class="btn sm" data-lp="${state.page + 1}" ${!hasMore ? "disabled" : ""}>Berikutnya</button></div></div>`;
    $$("#log-pager [data-lp]").forEach((b) => b.addEventListener("click", () => {
      const next = +b.dataset.lp;
      if (next < 1 || next === state.page) return;
      state.page = next;
      load({ reset: false, forceEvents: false });
    }));
  };

  const load = async ({ reset = false, forceEvents = false } = {}) => {
    if (reset) {
      state.page = 1;
      state.cursors = [null];
      state.cache.clear();
    }

    // Pakai cache klien jika halaman sudah pernah dimuat (Sebelumnya jadi instan 0ms)
    const cached = state.cache.get(state.page);
    if (cached && !reset && !forceEvents) {
      renderPage(cached.items, cached.has_more);
      return;
    }

    const seq = ++reqSeq;
    const needTotal = reset || state.page === 1;
    const needEvents = forceEvents || !lastEventsKey;
    const beforeId = state.cursors[state.page - 1] ?? null;

    const params = new URLSearchParams({
      limit: String(state.per),
      include_total: needTotal ? "1" : "0",
      include_events: needEvents ? "1" : "0",
    });
    if (beforeId) params.set("before_id", String(beforeId));
    if (state.event) params.set("event", state.event);
    if (state.q.trim()) params.set("q", state.q.trim());

    try {
      const data = await api(`/audit-logs?${params.toString()}`);
      if (seq !== reqSeq) return;
      if (needEvents && Array.isArray(data.events)) {
        const key = data.events.join("|");
        if (key !== lastEventsKey) {
          lastEventsKey = key;
          const sel = $("#lef");
          const cur = state.event;
          sel.innerHTML = `<option value="">Semua kejadian</option>` + data.events.map((ev) => {
            const info = auditInfo(ev);
            return `<option value="${esc(ev)}" ${cur === ev ? "selected" : ""}>${esc(info.label)}</option>`;
          }).join("");
          syncingEvents = true;
          sel.dispatchEvent(new Event("change", { bubbles: false }));
          syncingEvents = false;
        }
      }
      if (typeof data.total === "number") state.total = data.total;
      const items = data.items || [];
      const hasMore = !!data.has_more;
      if (data.next_cursor) state.cursors[state.page] = data.next_cursor;
      state.cache.set(state.page, { items, has_more: hasMore, next_cursor: data.next_cursor });
      renderPage(items, hasMore);
    } catch (e) {
      if (seq !== reqSeq) return;
      $("#lb").innerHTML = `<tr><td colspan="5" class="empty">${esc(e.message)}</td></tr>`;
    }
  };

  let searchTimer = null;
  $("#lq").addEventListener("input", (e) => {
    state.q = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => load({ reset: true, forceEvents: false }), 220);
  });
  $("#lef").addEventListener("change", (e) => {
    if (syncingEvents) return;
    state.event = e.target.value;
    load({ reset: true, forceEvents: false });
  });
  $("#logRefresh").addEventListener("click", () => load({ reset: true, forceEvents: true }));
  await load({ reset: true, forceEvents: true });
}

/* ------------------------------------------------------------------ Profil akun */
async function viewProfil() {
  const u = AUTH.user;
  setMain(`
    <div class="page-head">
      <div>
        <h1>Profil akun</h1>
        <div class="meta"><span><b>@${esc(u.username)}</b></span><span>Peran <b>${u.role === "admin" ? "Admin" : "Reviewer"}</b></span><span>Terdaftar ${esc(fdate(u.created_at))}</span></div>
      </div>
      <div class="head-actions">
        <button class="btn danger" id="profLogout" type="button">Keluar</button>
      </div>
    </div>
    <div class="grid-2-eq">
      <section class="panel" aria-labelledby="prof-h">
        <h2 id="prof-h" class="panel-title">Informasi akun</h2>
        <form id="profForm" novalidate>
          <div class="field"><label for="pf_u">Username</label><input id="pf_u" type="text" value="${esc(u.username)}" disabled><span class="hint">Username tidak dapat diubah.</span></div>
          <div class="field"><label for="pf_n">Nama lengkap</label><input id="pf_n" type="text" value="${esc(u.full_name)}" required></div>
          <div class="field"><label for="pf_e">Email</label><input id="pf_e" type="email" value="${esc(u.email || "")}" required placeholder="nama@kampus.ac.id"></div>
          <button class="btn primary" id="pfSave" type="submit">Simpan perubahan</button>
        </form>
      </section>
      <section class="panel" aria-labelledby="pw-h">
        <h2 id="pw-h" class="panel-title">Ganti kata sandi</h2>
        <form id="pwForm" novalidate>
          <div class="field"><label for="pw_cur">Kata sandi saat ini</label><input id="pw_cur" type="password" autocomplete="current-password" required></div>
          <div class="field"><label for="pw_new">Kata sandi baru</label><input id="pw_new" type="password" autocomplete="new-password" required placeholder="Minimal 8 karakter"></div>
          <div class="field"><label for="pw_new2">Ulangi kata sandi baru</label><input id="pw_new2" type="password" autocomplete="new-password" required></div>
          <button class="btn primary" id="pwSave" type="submit">Perbarui kata sandi</button>
        </form>
      </section>
    </div>`);

  setChatContext({}, "Profil");
  $("#profLogout").addEventListener("click", logout);

  $("#profForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const full_name = $("#pf_n").value.trim();
    const email = $("#pf_e").value.trim();
    if (!full_name || !email) { toast("Nama lengkap dan email wajib diisi.", true); return; }
    const btn = $("#pfSave");
    btn.disabled = true;
    try {
      const res = await jpost("/auth/profile", { full_name, email }, "PATCH");
      AUTH.user = res.user;
      toast("Profil diperbarui.");
      await viewProfil();
    } catch (er) { toast(er.message, true); btn.disabled = false; }
  });

  $("#pwForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cur = $("#pw_cur").value, nw = $("#pw_new").value, nw2 = $("#pw_new2").value;
    if (!cur || !nw) { toast("Isi semua kolom kata sandi.", true); return; }
    if (nw.length < 8) { toast("Kata sandi baru minimal 8 karakter.", true); return; }
    if (nw !== nw2) { toast("Konfirmasi kata sandi tidak cocok.", true); return; }
    const btn = $("#pwSave");
    btn.disabled = true;
    try {
      await jpost("/auth/change-password", { current_password: cur, new_password: nw });
      toast("Kata sandi berhasil diperbarui.");
      $("#pwForm").reset();
    } catch (er) { toast(er.message, true); }
    finally { btn.disabled = false; }
  });
}

function dialogResetPassword(uid, uname) {
  const d = $("#dlg");
  d.innerHTML = `<h3>Reset kata sandi</h3>
    <p>Masukkan kata sandi baru untuk <b>@${esc(uname)}</b>.</p>
    <div class="field"><label for="rp_in">Kata sandi baru</label><input id="rp_in" type="password" placeholder="Minimal 8 karakter"></div>
    <div class="actions"><button class="btn" id="rpx">Batal</button><button class="btn primary" id="rpo">Simpan</button></div>`;
  enhancePasswords(d);
  d.showModal();
  $("#rpx").onclick = () => d.close();
  $("#rpo").onclick = async () => {
    const pw = $("#rp_in").value;
    if (pw.length < 8) { toast("Kata sandi minimal 8 karakter.", true); return; }
    try {
      await jpost(`/users/${uid}`, { password: pw }, "PATCH");
      d.close(); toast("Kata sandi berhasil direset.");
    } catch (e) { toast(e.message, true); }
  };
}

/* ------------------------------------------------------------------ Asisten AI */
function setChatContext(ctx, label) {
  chatState.ctx = ctx || {};
  chatState.ctxLabel = label || "Umum";
  if (chatState.open) renderChat();
}

function toggleChat(force) {
  chatState.open = typeof force === "boolean" ? force : !chatState.open;
  $("#chatDrawer").hidden = !chatState.open;
  $("#openChat")?.setAttribute("aria-expanded", chatState.open);
  if (chatState.open) {
    renderChat();
    $("#chatIn")?.focus();
  }
}

function chatPrompts() {
  if (chatState.ctx.proposal_id) return ["Ringkas proposal ini", "Apa kelemahan utamanya?", "Cek verifikasi keuangan"];
  if (chatState.ctx.screening_id) return ["Ringkas sesi ini", "Bandingkan proposal teratas", "Proposal mana yang perlu perhatian?"];
  return ["Bobot rubrik penilaian", "Ambang kelolosan saat ini", "Ringkasan data screening"];
}

function renderChat() {
  const el = $("#chatDrawer");
  const prompts = chatPrompts();
  el.innerHTML = `
    <div class="chat-head">
      <div><b>Asisten AI</b><span class="chat-ctx" title="${esc(chatState.ctxLabel)}">${esc(chatState.ctxLabel)}</span></div>
      <div class="chat-acts">
        ${chatState.messages.length ? `<button class="btn text sm" id="chatReset" type="button">Reset</button>` : ""}
        <button class="btn text sm" id="chatClose" type="button" aria-label="Tutup asisten AI">Tutup</button>
      </div>
    </div>
    <div class="chat-log" id="chatLog">
      ${chatState.messages.length
        ? chatState.messages.map((m) => `<div class="chat-msg ${m.role}">${esc(m.content)}</div>`).join("")
        : `<div class="chat-empty"><p>Pertanyaan cepat:</p>
            <div class="chat-quick">${prompts.map((p) => `<button type="button" data-qprompt="${esc(p)}">${esc(p)}</button>`).join("")}</div></div>`}
      ${chatState.busy ? `<div class="chat-msg assistant"><span class="spin"></span>Menjawab…</div>` : ""}
    </div>
    <form class="chat-form" id="chatForm">
      <input id="chatIn" type="text" placeholder="Tulis pertanyaan…" autocomplete="off" ${chatState.busy ? "disabled" : ""}>
      <button class="btn primary" type="submit" ${chatState.busy ? "disabled" : ""}>Kirim</button>
    </form>`;
  const log = $("#chatLog");
  log.scrollTop = log.scrollHeight;
  $("#chatClose").addEventListener("click", () => toggleChat(false));
  $("#chatReset")?.addEventListener("click", () => { chatState.messages = []; renderChat(); $("#chatIn")?.focus(); });
  $$("[data-qprompt]", el).forEach((b) => b.addEventListener("click", () => sendChat(b.dataset.qprompt)));
  $("#chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("#chatIn").value.trim();
    if (v) sendChat(v);
  });
}

async function sendChat(text) {
  if (chatState.busy || !text.trim()) return;
  const history = chatState.messages.slice(-8);
  chatState.messages.push({ role: "user", content: text.trim() });
  chatState.busy = true;
  renderChat();
  try {
    const res = await jpost("/chat", { message: text.trim(), history, context: chatState.ctx });
    chatState.messages.push({ role: "assistant", content: t(res.reply || "") });
  } catch (e) {
    chatState.messages.push({ role: "assistant", content: `Gagal memproses pertanyaan: ${e.message}` });
  } finally {
    chatState.busy = false;
    renderChat();
    $("#chatIn")?.focus();
  }
}
