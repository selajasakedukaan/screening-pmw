/* Inisialisasi tema sebelum CSS dirender (dipisah dari HTML demi strict CSP script-src 'self'). */
(function () {
  try {
    var saved = localStorage.getItem("pmw-theme");
    var dark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  } catch (e) {}
})();
