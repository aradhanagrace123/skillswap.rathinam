// SkillSwap front-end helpers. Everything important (validation, matching, data) happens on the server.
document.addEventListener("DOMContentLoaded", () => {
  // Mobile menu
  const toggle = document.querySelector(".nav-toggle"), links = document.querySelector(".nav-links");
  if (toggle) toggle.addEventListener("click", () => {
    const open = links.classList.toggle("open");
    toggle.setAttribute("aria-expanded", open);
  });

  // Dismiss flash messages (success messages fade after 6 s)
  document.querySelectorAll(".flash").forEach(el => {
    el.querySelector("button")?.addEventListener("click", () => el.remove());
    if (el.classList.contains("flash-success")) setTimeout(() => el.remove(), 6000);
  });

  // Ask before destructive actions: <form data-confirm="Are you sure?">
  document.querySelectorAll("form[data-confirm]").forEach(f =>
    f.addEventListener("submit", e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

  // Password match hint on the register form
  const pw = document.getElementById("password"), cf = document.getElementById("confirm_password");
  if (pw && cf) {
    const check = () => cf.setCustomValidity(cf.value && cf.value !== pw.value ? "Passwords do not match" : "");
    pw.addEventListener("input", check); cf.addEventListener("input", check);
  }

  // College email hint (the server is what actually enforces this)
  const email = document.querySelector("input[data-college-email]");
  if (email) email.addEventListener("input", () => email.setCustomValidity(
    email.value && !email.value.toLowerCase().endsWith("@rathinam.in") ? "Use your @rathinam.in email address" : ""));

  // Live profile-picture preview
  const pic = document.getElementById("profile_picture"), prev = document.getElementById("pic-preview");
  if (pic && prev) pic.addEventListener("change", () => {
    const f = pic.files[0];
    if (f) { prev.src = URL.createObjectURL(f); prev.hidden = false; }
  });

  // Count characters in textareas that have a maxlength
  document.querySelectorAll("textarea[maxlength]").forEach(t => {
    const c = t.parentElement.querySelector(".counter");
    if (c) { const u = () => c.textContent = `${t.value.length}/${t.maxLength}`; t.addEventListener("input", u); u(); }
  });
});
