// Потвърждение преди изтриване (CSP не позволява inline скриптове).
document.addEventListener("submit", (event) => {
  const message = event.target.dataset.confirm;
  if (message && !window.confirm(message)) event.preventDefault();
});

// Копиране на кода за вход. Clipboard работи само през HTTPS или localhost.
for (const button of document.querySelectorAll("[data-copy]")) {
  if (!navigator.clipboard) continue;
  button.hidden = false;
  button.addEventListener("click", async () => {
    await navigator.clipboard.writeText(document.getElementById(button.dataset.copy).textContent);
    button.textContent = "Копирано";
  });
}

// Твърде голям файл се спира преди изпращане (хостингът иначе връща своя грешка).
document.addEventListener("change", (event) => {
  const input = event.target;
  const max = Number(input.dataset.maxMb);
  if (max && input.files[0] && input.files[0].size > max * 1024 * 1024) {
    window.alert(`Файлът е по-голям от ${max} MB.`);
    input.value = "";
  }
});
