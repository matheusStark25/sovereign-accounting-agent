"use strict";
// Páginas públicas do conector: botão de copiar o endereço e o contador público (só aparece a partir de 100 cálculos).
(function () {
  document.querySelectorAll("[data-copiar]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      var alvo = document.getElementById(botao.getAttribute("data-copiar"));
      if (!alvo || !navigator.clipboard) return;
      navigator.clipboard.writeText(alvo.textContent.trim()).then(function () {
        var original = botao.textContent;
        botao.textContent = botao.getAttribute("data-copiado") || "OK";
        setTimeout(function () { botao.textContent = original; }, 1600);
      });
    });
  });
  var contador = document.querySelector("[data-contador]");
  if (!contador || !window.fetch) return;
  fetch("/api/v1/conector/contador", { headers: { Accept: "application/json" } })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (dados) {
      if (!dados || typeof dados.chamadas_atendidas !== "number" || dados.chamadas_atendidas < 100) return;
      var local = document.documentElement.lang === "en" ? "en-US" : "pt-BR";
      contador.textContent = dados.chamadas_atendidas.toLocaleString(local) + " " + contador.getAttribute("data-texto");
      contador.hidden = false;
    })
    .catch(function () { /* sem contador, a página segue igual */ });
})();
