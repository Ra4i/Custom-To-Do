// Потвърждение преди изтриване (CSP не позволява inline скриптове).
document.addEventListener("submit", (event) => {
  const message = event.target.dataset.confirm;
  if (message && !window.confirm(message)) event.preventDefault();
});
