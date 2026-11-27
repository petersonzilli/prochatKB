// O pouco de JavaScript do painel (D-87): troca o papel ao mudar o seletor e avisa do fim da sessao.
document.addEventListener("DOMContentLoaded", () => {
  for (const select of document.querySelectorAll("[data-envia-ao-mudar]")) {
    select.addEventListener("change", () => select.form.submit());
  }
  const expira = document.body.dataset.expira;
  if (!expira) return;
  const restante = new Date(expira).getTime() - Date.now();
  const aviso = document.getElementById("aviso-sessao");
  if (aviso) setTimeout(() => { aviso.hidden = false; }, Math.max(0, restante - 2 * 60 * 1000));
  setTimeout(() => {
    if (aviso) {
      aviso.textContent = "A sessão terminou depois de 30 minutos sem uso. ";
      const link = document.createElement("a");
      link.href = "/entrar?sessao=expirou&volta=" + encodeURIComponent(location.pathname);
      link.textContent = "Entrar de novo";
      aviso.appendChild(link);
      aviso.hidden = false;
    }
  }, Math.max(0, restante + 1000));
});
