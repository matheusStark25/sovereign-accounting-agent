/* Maria Helena: front-end sem dependências. Tudo que vem do servidor entra na página como texto (nunca como HTML). */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const estado = { token: null, usuario: null, sessao: null, ocupado: false };
  const CHAVE_TOKEN = "mh_token";

  /* ---------------------------------------------------------------- util */
  function el(tag, props = {}, ...filhos) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") e.className = v;
      else if (k === "texto") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
    for (const f of filhos) if (f != null) e.append(f);
    return e;
  }

  function avisar(texto, ms = 3500) {
    const a = $("aviso");
    a.textContent = texto;
    a.hidden = false;
    clearTimeout(avisar._t);
    avisar._t = setTimeout(() => (a.hidden = true), ms);
  }

  const brl = (n) => Number(n).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  const dataBr = (iso) => (/^\d{4}-\d{2}-\d{2}/.test(iso) ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : iso);

  async function api(caminho, { metodo = "GET", corpo, form, tipo } = {}) {
    const cab = {};
    if (estado.token) cab.Authorization = `Bearer ${estado.token}`;
    let body;
    if (corpo !== undefined) { cab["Content-Type"] = "application/json"; body = JSON.stringify(corpo); }
    if (form) body = form;
    const r = await fetch(caminho, { method: metodo, headers: cab, body });
    if (r.status === 401 && estado.token) { sair(false); throw new Error("Sua sessão expirou. Entre de novo."); }
    if (tipo === "blob" && r.ok) return r.blob();
    let dados = null;
    try { dados = await r.json(); } catch (_) { /* resposta sem JSON */ }
    if (!r.ok) {
      const d = dados && (dados.detail || dados.mensagem || dados.falha);
      const err = new Error(typeof d === "string" ? d : "Não foi possível concluir a operação.");
      err.status = r.status; err.dados = dados;
      throw err;
    }
    return dados;
  }

  /* --------------------------------------------------------------- sessão */
  function mostrarLogin() {
    $("app").hidden = true; $("tela-login").hidden = false;
    $("campo-2fa").hidden = true; $("codigo-2fa").value = "";
    $("usuario").focus();
  }
  function mostrarApp() { $("tela-login").hidden = true; $("app").hidden = false; }

  async function entrar(usuario, senha, codigo) {
    const corpo = new URLSearchParams({ username: usuario, password: senha });
    if (codigo) corpo.set("codigo_2fa", codigo);
    const r = await fetch("/token", { method: "POST", body: corpo });
    const dados = await r.json().catch(() => ({}));
    if (r.status === 401 && r.headers.get("X-MFA-Required")) {
      // senha certa e a conta tem verificação em duas etapas: aparece o campo do código
      $("campo-2fa").hidden = false; $("codigo-2fa").focus();
      throw new Error(dados.detail || "Digite o código do aplicativo autenticador.");
    }
    if (!r.ok) throw new Error(dados.detail || "Não consegui entrar.");
    $("campo-2fa").hidden = true; $("codigo-2fa").value = "";
    estado.token = dados.access_token;
    sessionStorage.setItem(CHAVE_TOKEN, estado.token);
    await carregarUsuario();
  }

  async function carregarUsuario() {
    estado.usuario = await api("/users/me");
    $("quem").textContent = `${estado.usuario.username} · ${estado.usuario.tenant_id}`;
    $("link-conector").hidden = !(estado.usuario.roles || []).includes("super_admin"); // o painel exige administrador
    mostrarApp();
    if (!$("mensagens").children.length) boasVindas();
    carregarPainel();
  }

  async function sair(chamarServidor = true) {
    if (chamarServidor && estado.token) { try { await api("/logout", { metodo: "POST" }); } catch (_) { /* já inválido */ } }
    encerrarVoz();
    estado.token = null; estado.usuario = null; estado.sessao = null;
    sessionStorage.removeItem(CHAVE_TOKEN);
    $("mensagens").replaceChildren();
    mostrarLogin();
  }

  /* ---------------------------------------------------------------- chat */
  function adicionar(classe, conteudo) {
    const m = el("div", { class: `msg ${classe}` });
    if (typeof conteudo === "string") m.textContent = conteudo; else m.append(conteudo);
    $("mensagens").append(m);
    $("mensagens").scrollTop = $("mensagens").scrollHeight;
    return m;
  }

  function boasVindas() {
    const hora = new Date().getHours();
    const saudacao = hora < 12 ? "Bom dia" : hora < 18 ? "Boa tarde" : "Boa noite";
    adicionar("ela", el("div", { class: "boas-vindas" },
      el("h2", { texto: `${saudacao}, ${estado.usuario.username}.` }),
      el("p", { texto: "Sou a Maria Helena, a assistente de Departamento Pessoal e contabilidade do escritório. O que eu faço por você:" }),
      el("ul", { class: "lista-feitos" },
        el("li", { texto: "calculo rescisão, férias, 13º, INSS, IRRF, FGTS, folha, pró-labore, GPS, DAS do MEI e DARF em atraso, com a tabela oficial da competência;" }),
        el("li", { texto: "confiro os documentos que você manda (holerite, TRCT, guias, SPED, NF-e) e explico cada divergência em reais;" }),
        el("li", { texto: "concilio a folha com as guias do FGTS, da GPS e do IRRF, e digo a lei que vale para cada caso." })),
      el("p", { class: "nota", texto: "Sou uma assistente virtual (IA). Em decisões importantes, confira com o contador responsável." })));
  }

  /* Texto da assistente: parágrafos, listas com "- " e **negrito**. Montado nó a nó (nada vira HTML). */
  function trechos(s) {
    return s.split(/\*\*(.+?)\*\*/g).map((p, i) => (i % 2 ? el("strong", { texto: p }) : document.createTextNode(p)));
  }

  function textoRico(texto) {
    const raiz = el("div", { class: "texto-rico" });
    for (const bloco of String(texto).replace(/\r/g, "").split(/\n{2,}/)) {
      let lista = null;
      for (const linha of bloco.split("\n")) {
        if (!linha.trim()) continue;
        const item = linha.match(/^(\s*)(?:[-•*]|\d+[.)])\s+(.*)$/);
        if (item) {
          if (!lista) { lista = el("ul"); raiz.append(lista); }
          lista.append(el("li", item[1].length >= 2 ? { class: "sub" } : {}, ...trechos(item[2])));
        } else {
          lista = null;
          raiz.append(el("p", {}, ...trechos(linha.trim())));
        }
      }
    }
    return raiz;
  }

  /* Resultado do motor de cálculo como demonstrativo: rubrica, pontilhado, valor; total com sublinhado duplo. */
  function demonstrativo(texto) {
    const linhas = String(texto).replace(/\r/g, "").split("\n");
    const raiz = el("div", { class: "demo" }, el("h3", { class: "demo-titulo", texto: (linhas.shift() || "").trim() }));
    let notas = null, secao = "";
    for (const bruta of linhas) {
      const linha = bruta.trim();
      if (!linha) { notas = null; continue; }
      if (/^tabelas?:/i.test(linha)) { raiz.append(el("p", { class: "fonte", texto: linha })); continue; }
      const cabeca = linha.match(/^([^•:]{2,70}):$/);
      if (cabeca) { secao = cabeca[1]; notas = null; raiz.append(el("h4", { texto: secao })); continue; }
      const m = linha.match(/^(•\s*)?(.{2,110}?):\s*(.{1,40})$/);
      if (m && /(R\$|%|\d)/.test(m[3]) && !/^premissa/i.test(secao)) {
        const total = !m[1] && /^(total|l[ií]quido|custo|valor a pagar)/i.test(m[2]);
        const destaque = !m[1] && /^(l[ií]quido|custo total|total a pagar|valor a pagar)/i.test(m[2]);
        raiz.append(el("div", { class: `row${destaque ? " destaque" : total ? " total" : ""}` },
          el("span", { class: "rotulo", texto: m[2] }), el("span", { class: "lider", "aria-hidden": "true" }), el("span", { class: "valor", texto: m[3] })));
        notas = null;
        continue;
      }
      if (linha.startsWith("•")) {
        if (!notas) { notas = el("ul", { class: "demo-notas" }); raiz.append(notas); }
        notas.append(el("li", { texto: linha.replace(/^•\s*/, "") }));
        continue;
      }
      raiz.append(el("p", { class: "demo-meta", texto: linha }));
    }
    raiz.append(el("span", { class: "autoria", texto: "Calculado pelo motor do sistema" }));
    return raiz;
  }

  const NOMES_FERRAMENTAS = {
    calcular: "motor de cálculo", tabela_vigente: "tabela oficial", documentos_recentes: "documentos da empresa",
    conciliar_fechamento: "conciliação", validar_identificadores: "validação", verificar_conformidade: "regras de conformidade",
    consultar_legislacao: "legislação",
  };
  const HOST_DAS_LEIS = "www.planalto.gov.br";

  /* Só vira link o endereço HTTPS do planalto (o texto oficial); qualquer outro não aparece. */
  function linkDaLei(link) {
    try { const u = new URL(link); return u.protocol === "https:" && u.hostname === HOST_DAS_LEIS; }
    catch (e) { return false; }
  }

  /* Os trechos de lei que a busca trouxe: a citação com o link do planalto (as citadas na resposta primeiro). */
  function fontes(lista) {
    const validas = (lista || []).filter((f) => typeof f.link === "string" && linkDaLei(f.link));
    if (!validas.length) return null;
    validas.sort((a, b) => Number(b.citada) - Number(a.citada));
    return el("div", { class: "fontes" }, "Fontes: ", ...validas.flatMap((f, i) => [i ? " · " : "",
      el("a", { href: f.link, target: "_blank", rel: "noopener noreferrer", class: f.citada ? "citada" : "", texto: f.citacao })]));
  }

  /* Monta a resposta da assistente dentro da mensagem ``m``. */
  function preencherResposta(m, texto, r) {
    m.replaceChildren(r && r.dados_calculados && !(r.ferramentas || []).length ? demonstrativo(texto) : textoRico(texto));
    const usadas = [...new Set((r && r.ferramentas || []).filter((f) => f.status === "ok").map((f) => NOMES_FERRAMENTAS[f.ferramenta] || f.ferramenta))];
    if (usadas.length) m.append(el("div", { class: "consultas" }, "Consultou: ", ...usadas.flatMap((u, i) => [i ? " · " : "", el("b", { texto: u })])));
    const lista = fontes(r && r.fontes);
    if (lista) m.append(lista);
    if (r && r.dados_calculados) m.append(el("div", { class: "acoes" }, botaoPdf()));
  }

  function baixar(blob, nome) {
    const url = URL.createObjectURL(blob);
    const a = el("a", { href: url, download: nome });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }

  function botaoPdf() {
    return el("button", {
      type: "button", class: "botao",
      onclick: async (ev) => {
        const b = ev.currentTarget; b.disabled = true;
        try { baixar(await api(`/api/chat/${estado.sessao}/pdf`, { tipo: "blob" }), "calculo.pdf"); }
        catch (e) { avisar(e.message); }
        finally { b.disabled = false; }
      },
    }, "Baixar PDF do cálculo");
  }

  async function enviar(texto) {
    texto = texto.trim();
    if (!texto || estado.ocupado) return;
    estado.ocupado = true; $("botao-enviar").disabled = true;
    adicionar("eu", texto);
    const pensando = adicionar("ela", el("span", { class: "digitando", "aria-label": "Digitando" }, el("i"), el("i"), el("i")));
    try {
      const r = await api("/api/chat", { metodo: "POST", corpo: { message: texto, session_id: estado.sessao } });
      estado.sessao = r.session_id;
      preencherResposta(pensando, r.response, r);
    } catch (e) {
      pensando.className = "msg erro-msg"; pensando.textContent = e.message;
    } finally {
      estado.ocupado = false; $("botao-enviar").disabled = false;
      $("mensagens").scrollTop = $("mensagens").scrollHeight;
      $("texto").focus();
    }
  }

  /* ----------------------------------------------------------------- voz */
  /* Microfone -> /ws/voz (WebSocket, o token vai no 1º quadro, não na URL) -> Whisper -> chat. A fala das respostas sai pela voz do navegador. */
  const voz = { ws: null, pronto: false, stt: false, gravador: null, fluxo: null, gravando: false, falar: false, envio: Promise.resolve(), eu: null, ela: null, resposta: [] };

  function falarTexto(frase) {
    if (!voz.falar || !("speechSynthesis" in window)) return;
    const u = new SpeechSynthesisUtterance(frase.replace(/\*\*/g, "").replace(/^\s*[-•]\s+/gm, ""));  // a voz não lê marcação
    u.lang = "pt-BR";
    const v = speechSynthesis.getVoices().find((x) => x.lang === "pt-BR") || speechSynthesis.getVoices().find((x) => x.lang.startsWith("pt"));
    if (v) u.voice = v;
    speechSynthesis.speak(u);
  }

  function formatoDoGravador(mime) { return /ogg/.test(mime) ? "ogg" : /mp4/.test(mime) ? "mp4" : "webm"; }

  function falhaDeVoz(msg) {
    if (voz.ela) { voz.ela.className = "msg erro-msg"; voz.ela.textContent = msg; } else avisar(msg);
    voz.eu = voz.ela = null; voz.resposta = [];
    estado.ocupado = false; $("botao-enviar").disabled = false;
  }

  function tratarQuadro(q, resolver, rejeitar) {
    if (q.tipo === "pronto") { voz.pronto = true; voz.stt = !!q.stt; resolver && resolver(voz.ws); return; }
    if (q.tipo === "transcricao") { if (voz.eu) voz.eu.textContent = `🎤 ${q.texto}`; return; }
    if (q.tipo === "fala") {
      voz.resposta.push(q.texto);
      if (voz.ela) { voz.ela.textContent = voz.resposta.join("\n"); $("mensagens").scrollTop = $("mensagens").scrollHeight; }
      falarTexto(q.texto);
      return;
    }
    if (q.tipo === "fim_resposta") {
      estado.sessao = q.sessao;
      if (voz.ela) preencherResposta(voz.ela, q.texto, q);
      voz.eu = voz.ela = null; voz.resposta = [];
      estado.ocupado = false; $("botao-enviar").disabled = false;
      $("mensagens").scrollTop = $("mensagens").scrollHeight;
      return;
    }
    if (q.tipo === "erro") {
      if (q.codigo === "nao_autenticado") { rejeitar && rejeitar(new Error(q.mensagem)); sair(false); return; }
      if (rejeitar && !voz.pronto) { rejeitar(new Error(q.mensagem)); return; }
      falhaDeVoz(q.mensagem);
    }
  }

  function abrirCanalVoz() {
    return new Promise((resolver, rejeitar) => {
      if (voz.ws && voz.pronto && voz.ws.readyState === WebSocket.OPEN) { resolver(voz.ws); return; }
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/voz`);
      voz.ws = ws; voz.pronto = false;
      ws.onopen = () => ws.send(JSON.stringify({ tipo: "autenticar", token: estado.token }));
      ws.onmessage = (ev) => { try { tratarQuadro(JSON.parse(ev.data), resolver, rejeitar); } catch (_) { /* quadro que não é JSON: ignora */ } };
      ws.onerror = () => rejeitar(new Error("Não consegui abrir o canal de voz."));
      ws.onclose = () => { voz.pronto = false; if (voz.gravando) pararGravacao(true); };
    });
  }

  async function iniciarGravacao() {
    if (estado.ocupado) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      avisar("Este navegador não grava áudio aqui (é preciso HTTPS ou localhost)."); return;
    }
    try {
      await abrirCanalVoz();
      if (!voz.stt) { avisar("A voz não está configurada neste servidor (falta a chave do Whisper)."); return; }
      voz.fluxo = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      avisar(e && e.name === "NotAllowedError" ? "Sem permissão para usar o microfone." : (e.message || "Não consegui abrir o microfone."));
      return;
    }
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m)) || "";
    voz.gravador = new MediaRecorder(voz.fluxo, mime ? { mimeType: mime } : {});
    voz.envio = Promise.resolve();
    voz.ws.send(JSON.stringify({ tipo: "inicio", formato: formatoDoGravador(voz.gravador.mimeType), idioma: "pt", sessao: estado.sessao }));
    // os pedaços sobem na ordem: cada um espera o anterior terminar de virar ArrayBuffer
    voz.gravador.ondataavailable = (ev) => { if (ev.data && ev.data.size) voz.envio = voz.envio.then(() => ev.data.arrayBuffer()).then((b) => { if (voz.ws.readyState === WebSocket.OPEN) voz.ws.send(b); }); };
    voz.gravador.start(250);
    voz.gravando = true;
    $("botao-voz").classList.add("gravando"); $("botao-voz").setAttribute("aria-pressed", "true"); $("botao-voz").title = "Parar e enviar";
  }

  function pararGravacao(descartar = false) {
    if (!voz.gravando) return;
    voz.gravando = false;
    $("botao-voz").classList.remove("gravando"); $("botao-voz").setAttribute("aria-pressed", "false"); $("botao-voz").title = "Falar";
    const g = voz.gravador;
    g.onstop = async () => {
      voz.fluxo.getTracks().forEach((t) => t.stop());
      await voz.envio;
      if (descartar || voz.ws.readyState !== WebSocket.OPEN) return;
      estado.ocupado = true; $("botao-enviar").disabled = true;
      voz.eu = adicionar("eu", "🎤 …");
      voz.ela = adicionar("ela", el("span", { class: "digitando", "aria-label": "Digitando" }, el("i"), el("i"), el("i")));
      voz.resposta = [];
      voz.ws.send(JSON.stringify({ tipo: "fim" }));
    };
    g.stop();
  }

  function alternarGravacao() { if (voz.gravando) pararGravacao(); else iniciarGravacao(); }

  function alternarFala() {
    voz.falar = !voz.falar;
    $("alternar-fala").setAttribute("aria-pressed", String(voz.falar));
    if (!voz.falar && "speechSynthesis" in window) speechSynthesis.cancel();
  }

  function encerrarVoz() {
    if (voz.gravando) pararGravacao(true);
    if (voz.ws) { try { voz.ws.close(); } catch (_) { /* já fechado */ } }
    voz.ws = null; voz.pronto = false;
    if ("speechSynthesis" in window) speechSynthesis.cancel();
  }

  /* ----------------------------------------------------------- documentos */
  const SIGLAS = new Set(["inss", "irrf", "fgts", "cnpj", "cpf", "pis", "das", "darf", "gps", "nfe", "ie", "uf", "cbo", "ctps", "dsr", "cnae", "ncm", "cfop", "icms", "ipi", "iss", "mei", "trct"]);
  const ACENTOS = {
    liquido: "líquido", salario: "salário", competencia: "competência", emissao: "emissão", numero: "número", serie: "série",
    contribuicao: "contribuição", inscricao: "inscrição", razao: "razão", periodo: "período", codigo: "código", referencia: "referência",
    previdencia: "previdência", rescisao: "rescisão", ferias: "férias", admissao: "admissão", demissao: "demissão", funcao: "função",
    deducao: "dedução", apuracao: "apuração", calendario: "calendário", tributaveis: "tributáveis", servicos: "serviços", destinatario: "destinatário",
  };
  function rotuloCampo(chave) {
    const palavras = chave.split("_").map((p) => (SIGLAS.has(p) ? p.toUpperCase() : ACENTOS[p] || p));
    if (palavras.length && palavras[0] === palavras[0].toLowerCase()) palavras[0] = palavras[0].charAt(0).toUpperCase() + palavras[0].slice(1);
    return palavras.join(" ");
  }

  function cartaoDocumento(d) {
    const raiz = el("div", { class: "doc" });
    const rotulo = d.nome_tipo || "Documento não identificado";
    const sev = (d.alertas || []).map((a) => a.severidade);
    const selo = d.falha ? el("span", { class: "selo erro", texto: "falhou" })
      : sev.includes("erro") ? el("span", { class: "selo erro", texto: "erro de conferência" })
      : d.requer_revisao || sev.includes("aviso") ? el("span", { class: "selo aviso", texto: "conferir" })
      : el("span", { class: "selo ok", texto: "ok" });
    raiz.append(el("h3", {}, rotulo, " ", selo));
    raiz.append(el("div", { class: "meta", texto: `${d.formato.toUpperCase()}${d.paginas ? ` · ${d.paginas} pág.` : ""} · confiança ${Math.round((d.confianca || 0) * 100)}% · SHA-256 ${d.sha256.slice(0, 12)}…` }));
    if (d.resumo) raiz.append(el("p", { texto: d.resumo }));
    const linhas = Object.entries(d.extracted_data || {}).filter(([, v]) => typeof v !== "object");
    if (linhas.length) {
      const tb = el("table");
      for (const [k, v] of linhas) {
        const valor = /^\d+\.\d{2}$/.test(String(v)) ? brl(v) : dataBr(String(v));
        tb.append(el("tr", {}, el("td", { texto: rotuloCampo(k) }), el("td", { texto: valor })));
      }
      raiz.append(tb);
    }
    if ((d.alertas || []).length) {
      raiz.append(el("div", { class: "alertas" }, ...d.alertas.map((a) => el("div", { class: `alerta ${a.severidade}`, texto: a.mensagem }))));
    }
    if (d.falha) raiz.append(el("div", { class: "alerta erro", texto: d.falha }));
    if ((d.avisos || []).length) raiz.append(el("div", { class: "meta", texto: d.avisos.join(" ") }));
    if (d.audit_trail_id) raiz.append(el("div", { class: "meta", texto: `Trilha de auditoria: ${d.audit_trail_id}` }));
    return raiz;
  }

  async function enviarDocumento(arquivo) {
    if (!arquivo) return;
    adicionar("eu", `📎 ${arquivo.name}`);
    const m = adicionar("ela", el("span", { class: "digitando" }, el("i"), el("i"), el("i")));
    try {
      const form = new FormData();
      form.append("arquivo", arquivo);
      const d = await api("/api/v1/documentos", { metodo: "POST", form });
      m.replaceChildren(cartaoDocumento(d));
    } catch (e) {
      if (e.dados && e.dados.sha256) { m.replaceChildren(cartaoDocumento(e.dados)); }
      else { m.className = "msg erro-msg"; m.textContent = e.message; }
    } finally {
      $("arquivo").value = "";
      $("mensagens").scrollTop = $("mensagens").scrollHeight;
    }
  }

  /* --------------------------------------------------------------- painel */
  async function carregarPainel() {
    carregarPendentes();
    carregarConsentimento();
    carregarSegundoFator();
  }

  /* Verificação em duas etapas (TOTP): o QR code vem pronto do servidor (imagem data:, nada de fora), a pessoa confirma
     com a senha e um código do aplicativo e recebe os códigos de recuperação uma vez só. */
  async function carregarSegundoFator() {
    const area = $("area-2fa");
    try {
      const e = await api("/users/me/2fa");
      if (e.ativo) {
        area.replaceChildren(
          el("p", { class: "status ok", texto: `Ativa · ${e.codigos_de_recuperacao_restantes} código(s) de recuperação sobrando.` }),
          formularioSegundoFator("Desativar", "/users/me/2fa/desativar", "Código do aplicativo ou de recuperação",
            () => { avisar("Verificação em duas etapas desativada."); carregarSegundoFator(); }));
      } else {
        area.replaceChildren(
          el("p", { class: "status", texto: "Desligada: hoje basta a senha para entrar." }),
          el("button", { class: "botao primario", type: "button", id: "botao-ativar-2fa", texto: "Ativar", onclick: iniciarSegundoFator }));
      }
    } catch (err) { area.replaceChildren(el("p", { class: "nota", texto: err.message })); }
  }

  function formularioSegundoFator(rotulo, rota, dica, aoConcluir) {
    const senha = el("input", { type: "password", autocomplete: "current-password", placeholder: "Sua senha", "aria-label": "Sua senha", required: "" });
    const codigo = el("input", { inputmode: "numeric", autocomplete: "one-time-code", maxlength: "12", placeholder: dica, "aria-label": dica, required: "" });
    const form = el("form", { class: "linha quebra form-2fa" }, senha, codigo, el("button", { class: "botao primario", type: "submit", texto: rotulo }));
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const st = $("status-2fa"); st.className = "status"; st.textContent = "Conferindo…";
      try {
        const r = await api(rota, { metodo: "POST", corpo: { senha: senha.value, codigo: codigo.value.trim() } });
        st.textContent = "";
        aoConcluir(r);
      } catch (err) { st.className = "status falha"; st.textContent = err.message; }
      finally { senha.value = ""; }
    });
    return form;
  }

  async function iniciarSegundoFator() {
    const st = $("status-2fa"); st.className = "status"; st.textContent = "";
    try {
      const d = await api("/users/me/2fa/iniciar", { metodo: "POST" });
      $("area-2fa").replaceChildren(
        el("ol", { class: "passos-2fa" },
          el("li", { texto: "No aplicativo autenticador, adicione uma conta lendo o QR code (ou digitando a chave abaixo)." }),
          el("li", { texto: "Digite a sua senha e o código de 6 dígitos que o aplicativo mostrar." })),
        d.qr_code ? el("img", { class: "qr-2fa", src: d.qr_code, alt: "QR code para o aplicativo autenticador", width: "180", height: "180" }) : null,
        el("p", { class: "segredo-2fa", id: "segredo-2fa", texto: d.segredo.match(/.{1,4}/g).join(" ") }),
        el("a", { class: "nota", href: d.uri, texto: "Está no celular? Toque aqui para abrir no aplicativo." }),
        formularioSegundoFator("Confirmar", "/users/me/2fa/ativar", "Código de 6 dígitos", mostrarCodigosDeRecuperacao));
    } catch (err) { st.className = "status falha"; st.textContent = err.message; }
  }

  function mostrarCodigosDeRecuperacao(r) {
    $("area-2fa").replaceChildren(
      el("p", { class: "status ok", texto: "Pronto: a partir de agora o login pede o código do aplicativo." }),
      el("p", { class: "nota", texto: "Guarde estes códigos de recuperação num lugar seguro. Cada um entra uma vez se você perder o celular, e eles não aparecem de novo." }),
      el("ul", { class: "codigos-2fa", id: "codigos-2fa" }, ...r.codigos_de_recuperacao.map((c) => el("li", { texto: c }))),
      el("button", { class: "botao", type: "button", texto: "Já guardei", onclick: carregarSegundoFator }));
  }

  async function carregarPendentes() {
    const lista = $("lista-pendentes");
    try {
      const { pendentes } = await api("/api/v1/governanca/pendentes");
      if (!pendentes.length) { lista.replaceChildren(el("p", { class: "nota", texto: "Nenhuma decisão aguardando aprovação." })); return; }
      lista.replaceChildren(...pendentes.map((p) => {
        const resolver = (acao) => async (ev) => {
          ev.currentTarget.disabled = true;
          try { await api(`/api/v1/governanca/decisoes/${p.id}/${acao}`, { metodo: "POST", corpo: { comentario: "" } }); avisar(acao === "aprovar" ? "Decisão aprovada." : "Decisão rejeitada."); }
          catch (e) { avisar(e.message); }
          carregarPendentes();
        };
        return el("div", { class: "item" },
          el("strong", { texto: `${p.tipo} · ${brl(p.valor)}` }),
          el("span", { class: "nota", texto: `${p.descricao || "sem descrição"} · pedido por ${p.solicitante.slice(0, 12)}…` }),
          el("div", { class: "acoes" }, el("button", { class: "botao primario", type: "button", onclick: resolver("aprovar") }, "Aprovar"), el("button", { class: "botao", type: "button", onclick: resolver("rejeitar") }, "Rejeitar")));
      }));
    } catch (e) {
      lista.replaceChildren(el("p", { class: "nota", texto: e.status === 403 ? "Seu perfil não aprova decisões." : e.message }));
    }
  }

  async function carregarConsentimento() {
    const caixa = $("consentimento-ia");
    try {
      const { historico } = await api("/api/v1/lgpd/consentimentos");
      const ultimo = historico.filter((h) => h.finalidade === "envio_a_provedor_de_ia").pop();
      caixa.checked = !!(ultimo && ultimo.concedido);
    } catch (_) { caixa.checked = false; }
    caixa.disabled = !/tenant_admin|super_admin/.test((estado.usuario.roles || []).join(","));
  }

  async function alterarConsentimento(ev) {
    const caixa = ev.currentTarget, st = $("status-lgpd");
    try {
      await api("/api/v1/lgpd/consentimentos", { metodo: "POST", corpo: { finalidade: "envio_a_provedor_de_ia", concedido: caixa.checked } });
      st.className = "status ok"; st.textContent = caixa.checked ? "Consentimento registrado." : "Consentimento revogado.";
    } catch (e) { caixa.checked = !caixa.checked; st.className = "status falha"; st.textContent = e.message; }
  }

  // Cada robô: rota da API, corpo do pedido, campo a limpar e a mensagem de pronto.
  const ROBOS = {
    fgts: { rota: "/api/v1/rpa/fgts", corpo: () => ({ cpf: $("cpf-fgts").value }), campo: "cpf-fgts", pronto: "Concluído: extrato baixado e arquivado." },
    pgmei: {
      rota: "/api/v1/rpa/pgmei", campo: "cnpj-pgmei", pronto: "Concluído: extrato/DAS baixado e arquivado.",
      corpo: () => { const ano = parseInt($("ano-pgmei").value, 10); return ano ? { cnpj: $("cnpj-pgmei").value, ano } : { cnpj: $("cnpj-pgmei").value }; },
    },
    nfe: { rota: "/api/v1/rpa/nfe", corpo: () => ({ chave: $("chave-nfe").value }), campo: "chave-nfe", pronto: "Concluído: nota consultada." },
  };

  function mostrarResumoNFe(resumo, titulo) {
    // um bloco por nota consultada; null limpa a lista
    const lista = $("resumo-nfe");
    if (resumo === null) { lista.replaceChildren(); lista.hidden = true; return; }
    const r = resumo || {}, dl = el("dl", { class: "resumo-nfe" });
    const linhas = [["Número", r.numero], ["Série", r.serie], ["Emissão", r.data_emissao], ["Valor total", r.valor_total], ["Situação", r.situacao],
      ["Emitente", (r.emitente || {}).nome], ["CNPJ do emitente", (r.emitente || {}).documento], ["Destinatário", (r.destinatario || {}).nome],
      ["Tomador", (r.tomador || {}).nome || (r.tomador || {}).documento]];
    for (const [rotulo, valor] of linhas) if (valor) dl.append(el("dt", { texto: rotulo }), el("dd", { texto: valor }));
    if (!dl.children.length) return;
    lista.append(el("div", { class: "nota-nfe" }, titulo ? el("p", { class: "nota", texto: titulo }) : null, dl));
    lista.hidden = false;
  }

  function chavesDigitadas() {
    return $("chave-nfe").value.split(/[\n,;]+/).map((c) => c.trim()).filter(Boolean);
  }

  function botaoEnviarPdf() {
    // o portal recusou o robô: o PDF baixado no navegador normal entra pelo mesmo envio de documentos da conversa
    return el("button", { class: "botao", type: "button", texto: "Enviar o PDF que baixei", onclick: () => { trocarAba("chat"); $("arquivo").click(); } });
  }

  async function acompanharJob(id, robo, prefixo = "") {
    const st = $(`status-${robo}`);
    for (let i = 0; i < 400; i++) {
      const j = await api(`/api/v1/rpa/jobs/${id}`);
      const rotulos = { ENFILEIRADO: "Na fila…", EXECUTANDO: "Executando…", AGUARDANDO_HUMANO: j.mensagem || "Aguardando uma pessoa resolver o desafio na janela do navegador.", CONCLUIDO: ROBOS[robo].pronto, FALHOU: `Falhou: ${j.mensagem}` };
      st.className = `status ${j.estado === "CONCLUIDO" ? "ok" : j.estado === "FALHOU" ? "falha" : "espera"}`;
      st.textContent = prefixo + (rotulos[j.estado] || j.estado);
      if (j.estado === "FALHOU" && robo !== "nfe" && /navegador normal/.test(j.mensagem || "")) st.append(" ", botaoEnviarPdf());
      if (j.estado === "CONCLUIDO" || j.estado === "FALHOU") return j;
      await new Promise((r) => setTimeout(r, 2000));
    }
    return null;
  }

  async function consultarNotas(st) {
    // uma chave vai para /nfe; várias, para /nfe/lote (um trabalho por chave, acompanhados um depois do outro)
    const chaves = chavesDigitadas();
    mostrarResumoNFe(null);
    const r = chaves.length === 1 ? { trabalhos: [{ posicao: 1, ...(await api("/api/v1/rpa/nfe", { metodo: "POST", corpo: { chave: chaves[0] } })) }] }
      : await api("/api/v1/rpa/nfe/lote", { metodo: "POST", corpo: { chaves } });
    $("chave-nfe").value = "";
    let ok = 0;
    for (const t of r.trabalhos) {
      const prefixo = r.trabalhos.length > 1 ? `Nota ${t.posicao} de ${r.trabalhos.length}: ` : "";
      const j = await acompanharJob(t.job_id, "nfe", prefixo);
      if (j && j.estado === "CONCLUIDO") {
        ok += 1;
        mostrarResumoNFe(j.resultado && j.resultado.resumo, r.trabalhos.length > 1 ? `Nota ${t.posicao} (chave …${t.final_da_chave}) · ${j.resultado.modelo || ""}` : "");
      }
    }
    if (r.trabalhos.length > 1) { st.className = `status ${ok === r.trabalhos.length ? "ok" : "falha"}`; st.textContent = `${ok} de ${r.trabalhos.length} nota(s) consultada(s).`; }
  }

  async function pedirRobo(ev) {
    ev.preventDefault();
    const robo = ev.currentTarget.dataset.robo, cfg = ROBOS[robo];
    const st = $(`status-${robo}`); st.className = "status"; st.textContent = "Enviando…";
    try {
      if (robo === "nfe") return await consultarNotas(st);
      const r = await api(cfg.rota, { metodo: "POST", corpo: cfg.corpo() });
      $(cfg.campo).value = "";
      await acompanharJob(r.job_id, robo);
    } catch (e) { st.className = "status falha"; st.textContent = e.message; }
  }

  async function verificarAuditoria() {
    const st = $("status-auditoria"); st.className = "status"; st.textContent = "Verificando…";
    try {
      const r = await api("/api/v1/auditoria/verificar");
      const anc = r.ancoragem && r.ancoragem.configurada
        ? ` Âncora externa: ${r.ancoragem.destinos.reduce((s, d) => s + d.conferidas, 0)} conferida(s).` : "";
      st.className = `status ${r.ok ? "ok" : "falha"}`;
      st.textContent = r.ok ? `Íntegra: ${r.entradas} registro(s) encadeados.${anc}` : `ADULTERAÇÃO DETECTADA: ${r.problemas[0]}`;
    } catch (e) { st.className = "status falha"; st.textContent = e.status === 403 ? "Seu perfil não consulta a trilha de auditoria." : e.message; }
  }

  /* ---------------------------------------------------------------- abas */
  function trocarAba(nome) {
    for (const b of document.querySelectorAll(".aba")) { const ativa = b.dataset.aba === nome; b.classList.toggle("ativa", ativa); b.setAttribute("aria-selected", String(ativa)); }
    $("aba-chat").hidden = nome !== "chat"; $("aba-painel").hidden = nome !== "painel";
    if (nome === "painel") carregarPainel();
  }

  /* ----------------------------------------------------------------- init */
  function ajustarAltura() { const t = $("texto"); t.style.height = "auto"; t.style.height = `${Math.min(t.scrollHeight, 144)}px`; }

  function iniciar() {
    $("form-login").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const erro = $("erro-login"), botao = $("botao-entrar");
      erro.hidden = true; botao.disabled = true; botao.textContent = "Entrando…";
      const codigo = $("campo-2fa").hidden ? "" : $("codigo-2fa").value.trim();
      try { await entrar($("usuario").value.trim(), $("senha").value, codigo); $("senha").value = ""; }
      catch (e) { erro.textContent = e.message; erro.hidden = false; }
      finally { botao.disabled = false; botao.textContent = "Entrar"; }
    });
    $("botao-sair").addEventListener("click", () => sair(true));
    $("form-chat").addEventListener("submit", (ev) => { ev.preventDefault(); const t = $("texto"); const v = t.value; t.value = ""; ajustarAltura(); enviar(v); });
    $("texto").addEventListener("input", ajustarAltura);
    $("texto").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("form-chat").requestSubmit(); } });
    $("botao-anexo").addEventListener("click", () => $("arquivo").click());
    $("botao-voz").addEventListener("click", alternarGravacao);
    $("alternar-fala").addEventListener("click", alternarFala);
    $("arquivo").addEventListener("change", (ev) => enviarDocumento(ev.target.files[0]));
    $("atalhos").addEventListener("click", (ev) => { const c = ev.target.closest(".chip[data-texto]"); if (c) enviar(c.dataset.texto); });
    for (const b of document.querySelectorAll(".aba")) b.addEventListener("click", () => trocarAba(b.dataset.aba));
    for (const robo of Object.keys(ROBOS)) $(`form-${robo}`).addEventListener("submit", pedirRobo);
    $("consentimento-ia").addEventListener("change", alterarConsentimento);
    $("botao-auditoria").addEventListener("click", verificarAuditoria);

    const guardado = sessionStorage.getItem(CHAVE_TOKEN);
    if (guardado) { estado.token = guardado; carregarUsuario().catch(() => sair(false)); }
    else mostrarLogin();
  }

  iniciar();
})();
