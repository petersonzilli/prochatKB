const progress = document.querySelector("[data-status]");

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

window.setTimeout(refresh, 2000);
