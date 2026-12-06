const $ = (id) => document.getElementById(id);
const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

//----- A 401 anywhere reloads the page, which then serves the login form
async function api(path, options) {
  const res = await fetch(path, options);
  if (res.status === 401) { location.reload(); throw new Error("login required"); }
  return res;
}
async function signOut(ev) {
  ev.preventDefault();
  try { await fetch("/api/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); }
  catch (e) {}
  location.href = "/";
}
//----- The AUTH OFF pill and the Sign out entry follow the switch
function authPill(s) {
  const off = s.auth && s.auth.enabled === false;
  $("authoff").style.display = off ? "" : "none";
  $("signout").style.display = off ? "none" : "";
}

function gb(n) { return Math.floor(Number(n || 0) / 1e9) + " GB"; }
function pill(el, text, cls) {
  el.textContent = text;
  el.className = "pill" + (cls ? " " + cls : "");
}
function gpuPill(el, gpu) {
  pill(el, gpu.available ? "gpu ready" : "gpu degraded", gpu.available ? "ok" : "warn");
  el.title = [gpu.backend, gpu.driver, gpu.reason].filter(Boolean).join("\n");
}
function libPill(el, label, lib) {
  el.style.display = lib ? "" : "none";
  if (!lib) return;
  if (lib.free_bytes == null) pill(el, label + " free unknown", "warn");
  else pill(el, label + " " + gb(lib.free_bytes) + " free");
}
function codecText(settings) {
  const oc = (settings && settings.output_codec) || {};
  if (!oc.movie && !oc.tv) return "output unknown";
  return oc.movie === oc.tv ? "output " + oc.movie : `output movies ${oc.movie}, tv ${oc.tv}`;
}

//----- The menu opens on its button and closes on a click elsewhere or Escape
$("menu-btn").addEventListener("click", (ev) => {
  ev.stopPropagation();
  const open = !$("menu-list").classList.contains("open");
  $("menu-list").classList.toggle("open", open);
  $("menu-btn").setAttribute("aria-expanded", open ? "true" : "false");
});
function closeMenu() {
  $("menu-list").classList.remove("open");
  $("menu-btn").setAttribute("aria-expanded", "false");
}
document.addEventListener("click", (ev) => { if (!ev.target.closest("#menu")) closeMenu(); });
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeMenu(); });
