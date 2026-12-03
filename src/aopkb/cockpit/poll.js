const progress = document.querySelector("[data-status]");
const line = document.querySelector(".source-current") || document.querySelector(".source-next");
if (line) {
  line.closest(".source").scrollTop = Math.max(0, line.offsetTop - 80);
}

async function refresh() {
  try {
    const response = await fetch(progress.dataset.status, {cache: "no-store"});
    if (response.status === 401) {
      window.location.assign("/entrar");
      return;
    }
    if (response.ok) {
      const state = await response.json();
      if (!state.ativo || String(state.evento ?? "") !== progress.dataset.event) {
        window.location.reload();
        return;
      }
    }
  } catch {
    // The manual update link remains usable during a local connection interruption.
  }
  window.setTimeout(refresh, 2000);
}

if (progress) window.setTimeout(refresh, 2000);
