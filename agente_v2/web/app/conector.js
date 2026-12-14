"use strict";
// Painel privado do uso do conector. Usa o login do sistema (o token fica no sessionStorage desta aba, em "mh_token").
// A API só responde para administrador com a verificação em duas etapas ativa. Todo elemento é criado com
// createElement e o texto entra por textContent.
(function () {
  const SVG = "http://www.w3.org/2000/svg";
  const $ = (id) => document.getElementById(id);
  const numero = (n) => Number(n || 0).toLocaleString("pt-BR");
  const porcento = (n) => `${Number(n || 0).toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;
  const contagem = (n, um, varios) => `${numero(n)} ${Number(n) === 1 ? um : varios}`;
  const diaCurto = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
  const mesCurto = (iso) => `${["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"][Number(iso.slice(5, 7)) - 1]}/${iso.slice(0, 4)}`;
  const dataCurta = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "—");
  const NOMES_DE_CLIENTE = {
    claude: "Claude", chatgpt: "ChatGPT", nao_verificada: "Plataforma não verificada", outro: "Conexões diretas", teste: "Testes",
  };
  const NOMES_DE_RESULTADO = {
    erro: "erro", entrada_invalida: "entrada inválida", falha_interna: "falha interna", limite: "limite de uso",
    ocupado: "serviço ocupado", tempo_esgotado: "tempo esgotado",
  };

  function el(tag, atributos, ...filhos) {
    const e = document.createElement(tag);
    Object.entries(atributos || {}).forEach(([k, v]) => { if (v !== undefined && v !== null) e.setAttribute(k, v); });
    filhos.flat().forEach((f) => e.append(f instanceof Node ? f : document.createTextNode(String(f))));
    return e;
  }

  function svg(tag, atributos, ...filhos) {
    const e = document.createElementNS(SVG, tag);
    Object.entries(atributos || {}).forEach(([k, v]) => e.setAttribute(k, v));
    filhos.flat().forEach((f) => e.append(f instanceof Node ? f : document.createTextNode(String(f))));
    return e;
  }

  function tabela(cabecalho, linhas) {
    return el("table", {}, el("thead", {}, el("tr", {}, cabecalho.map((t) => el("th", {}, t)))),
      el("tbody", {}, linhas.map((l) => el("tr", {}, l.map((v) => el("td", {}, v))))));
  }

  function avisar(texto, comLinkDeEntrada) {
    const aviso = $("aviso");
    aviso.replaceChildren(texto);
    if (comLinkDeEntrada) aviso.append(" ", el("a", { href: "./" }, "Entrar no sistema"));
    aviso.hidden = false;
    $("painel").hidden = true;
  }

  async function api(caminho) {
    const token = sessionStorage.getItem("mh_token");
    if (!token) {
      const erro = new Error("Entre no sistema com a conta de administrador para ver o painel.");
      erro.entrar = true;
      throw erro;
    }
    const r = await fetch(caminho, { headers: { Authorization: `Bearer ${token}` } });
    if (r.status === 401) {
      const erro = new Error("A sessão expirou. Entre de novo para ver o painel.");
      erro.entrar = true;
      throw erro;
    }
    if (!r.ok) {
      let detalhe = `Não consegui carregar o painel (erro ${r.status}).`;
      try { detalhe = (await r.json()).detail || detalhe; } catch (_) { /* resposta sem JSON */ }
      throw new Error(detalhe);
    }
    return r;
  }

  function tile(nome, valor, nota) {
    return el("div", { class: "tile" }, el("div", { class: "valor" }, valor), el("div", { class: "nome" }, nome),
      nota ? el("div", { class: "nota" }, nota) : []);
  }

  // Barras horizontais: uma série, rótulo à esquerda, número à direita e, se houver, uma linha de detalhe embaixo.
  function barras(destino, itens, { nome, valor, detalhe = () => "", vazio = "Nenhuma chamada no período." }) {
    if (!itens.length || !itens.some((i) => valor(i) > 0)) {
      destino.replaceChildren(el("p", { class: "vazio" }, vazio));
      return;
    }
    const maior = Math.max(...itens.map(valor), 1);
    const lista = el("div", { class: "barras" });
    itens.forEach((item) => {
      const cheio = el("span", { class: "cheio" });
      cheio.style.width = `${(100 * valor(item)) / maior}%`;
      if (!valor(item)) cheio.style.minWidth = "0";
      lista.append(el("div", { class: "linha" }, el("span", { class: "rotulo", title: nome(item) }, nome(item)),
        el("span", { class: "trilho" }, cheio), el("span", { class: "numero" }, numero(valor(item)))));
      const texto = detalhe(item);
      if (texto) lista.append(el("div", { class: "linha" }, el("span", { class: "detalhe" }, texto)));
    });
    destino.replaceChildren(lista);
  }

  function mostrarVolta(v) {
    $("tiles-volta").replaceChildren(
      tile(`pessoas em ${mesCurto(v.mes)}`, numero(v.pessoas), "estimativa"),
      tile("voltaram", numero(v.voltaram), "usaram em 2 dias ou mais"),
      tile("taxa de volta", v.taxa === null ? "—" : porcento(v.taxa),
        v.pessoas ? `${numero(v.voltaram)} de ${contagem(v.pessoas, "pessoa", "pessoas")}` : "ninguém usou neste mês ainda"),
    );
    barras($("frequencia"), v.frequencia, {
      nome: (f) => f.faixa, valor: (f) => f.pessoas, vazio: "Ninguém usou neste mês ainda.",
    });
    barras($("meses"), v.meses.slice().reverse(), {
      nome: (m) => mesCurto(m.mes), valor: (m) => m.voltaram, vazio: "Ninguém voltou no período.",
      detalhe: (m) => (m.pessoas ? `${m.voltaram === 1 ? "voltou" : "voltaram"}, de ${contagem(m.pessoas, "pessoa", "pessoas")} ` +
        `(${porcento(m.taxa)})` : "ninguém usou"),
    });
  }

  function mostrarFerramentas(d) {
    $("explica-ferramentas").textContent = `Chamadas nos últimos ${d.periodo.dias} dias. Pessoas e volta contam o mês de ` +
      `${mesCurto(d.periodo.mes)}: quem usou a ferramenta e quem a usou em 2 dias ou mais.`;
    const ms = (v) => (v === null || v === undefined ? "—" : numero(v));
    barras($("por-ferramenta"), d.por_ferramenta, {
      nome: (i) => i.ferramenta, valor: (i) => i.chamadas,
      detalhe: (i) => {
        const partes = [`${porcento(i.fatia)} das chamadas`, `${contagem(i.pessoas_no_mes, "pessoa", "pessoas")} no mês`,
          contagem(i.voltaram_no_mes, "voltou", "voltaram")];
        if (i.erros) partes.push(`${numero(i.erros)} com erro`);
        if (i.faltam_dados) partes.push(contagem(i.faltam_dados, "pediu dado", "pediram dado"));
        if (i.mediana_ms !== null && i.mediana_ms !== undefined) partes.push(`mediana ${numero(i.mediana_ms)} ms`);
        return partes.join(" · ");
      },
    });
    $("tabela-ferramentas").replaceChildren(tabela(
      ["Ferramenta", "Chamadas", "% das chamadas", "Pessoas no mês", "Voltaram", "Com erro", "Pediram dado", "Mediana (ms)", "p95 (ms)"],
      d.por_ferramenta.map((i) => [i.ferramenta, numero(i.chamadas), porcento(i.fatia), numero(i.pessoas_no_mes),
        numero(i.voltaram_no_mes), numero(i.erros), numero(i.faltam_dados), ms(i.mediana_ms), ms(i.p95_ms)])));
  }

  function mostrarTiles(t) {
    const taxa = t.chamadas ? `${porcento((100 * t.erros) / t.chamadas)} das chamadas` : "";
    $("tiles").replaceChildren(
      tile("chamadas no período", numero(t.chamadas)),
      tile("erros no período", numero(t.erros), taxa),
      tile("conexões no período", numero(t.conexoes)),
      tile("pessoas hoje", numero(t.pessoas_hoje), "só ChatGPT, estimativa"),
    );
  }

  // Muitos dias viram semanas: 365 barras finas não se leem.
  function agrupar(porDia) {
    if (porDia.length <= 62) return { titulo: "Chamadas por dia", pontos: porDia.map((p) => ({ ...p, rotulo: diaCurto(p.dia) })) };
    const pontos = [];
    for (let i = 0; i < porDia.length; i += 7) {
      const semana = porDia.slice(i, i + 7);
      pontos.push({
        dia: semana[0].dia, rotulo: diaCurto(semana[0].dia),
        chamadas: semana.reduce((s, p) => s + p.chamadas, 0), erros: semana.reduce((s, p) => s + p.erros, 0),
        fim: semana[semana.length - 1].dia,
      });
    }
    return { titulo: "Chamadas por semana", pontos };
  }

  function teto(maximo) {
    if (maximo <= 4) return 4;
    const ordem = 10 ** Math.floor(Math.log10(maximo));
    for (const passo of [1, 2, 2.5, 5, 10]) if (passo * ordem >= maximo) return passo * ordem;
    return 10 * ordem;
  }

  function graficoNoTempo(porDia) {
    const { titulo, pontos } = agrupar(porDia);
    $("titulo-grafico").textContent = titulo;
    const L = 720, A = 220, esq = 40, dir = 8, topo = 10, base = 190;
    const maior = teto(Math.max(0, ...pontos.map((p) => p.chamadas)));
    const passo = (L - esq - dir) / pontos.length;
    const largura = Math.max(1, passo - 2); // 2px de folga entre as barras
    const y = (v) => base - ((base - topo) * v) / maior;
    const periodo = (p) => (p.fim ? `${diaCurto(p.dia)} a ${diaCurto(p.fim)}` : diaCurto(p.dia));
    const figura = svg("svg", { viewBox: `0 0 ${L} ${A}`, role: "img", "aria-label": `${titulo}: gráfico de barras` });
    [0, maior / 2, maior].forEach((v) => {
      figura.append(svg("line", { class: "grade", x1: esq, x2: L - dir, y1: y(v), y2: y(v) }));
      figura.append(svg("text", { class: "eixo", x: esq - 6, y: y(v) + 4, "text-anchor": "end" }, numero(v)));
    });
    pontos.forEach((p, i) => {
      const x = esq + i * passo + 1;
      const h = base - y(p.chamadas);
      const g = svg("g", {});
      g.append(svg("title", {}, `${periodo(p)}: ${numero(p.chamadas)} chamadas, ${numero(p.erros)} com erro`));
      g.append(svg("rect", { class: "alvo", x: esq + i * passo, y: topo, width: passo, height: base - topo }));
      if (h > 0) {
        const r = Math.min(4, h, largura / 2); // ponta arredondada só em cima; a base fica reta no eixo
        g.append(svg("path", {
          class: "barra",
          d: `M${x},${base} V${base - h + r} Q${x},${base - h} ${x + r},${base - h} H${x + largura - r} ` +
             `Q${x + largura},${base - h} ${x + largura},${base - h + r} V${base} Z`,
        }));
      }
      figura.append(g);
    });
    const marcas = [0, Math.floor((pontos.length - 1) / 2), pontos.length - 1].filter((v, i, a) => a.indexOf(v) === i);
    marcas.forEach((i) => figura.append(svg("text", {
      class: "eixo", x: esq + i * passo + passo / 2, y: A - 8, "text-anchor": "middle",
    }, pontos[i].rotulo)));
    $("grafico").replaceChildren(figura);
    $("tabela-tempo").replaceChildren(tabela(["Período", "Chamadas", "Com erro"],
      pontos.map((p) => [periodo(p), numero(p.chamadas), numero(p.erros)])));
  }

  function detalheDoCliente(i) {
    const conexoes = contagem(i.conexoes, "conexão", "conexões");
    if (i.cliente === "chatgpt") return `${conexoes} · ${contagem(i.pessoas_no_mes, "pessoa", "pessoas")} no mês (estimativa)`;
    if (i.cliente === "claude") return `${conexoes} · ${contagem(i.sessoes_no_mes, "conversa", "conversas")} no mês`;
    return `${conexoes} · ${contagem(i.sessoes_no_mes, "sessão", "sessões")} no mês, sem contar pessoas`;
  }

  function mostrarDiretas(x) {
    $("diretas").replaceChildren(
      tile("chamadas diretas", numero(x.chamadas), "no período"),
      tile("sessões diretas", numero(x.sessoes), "no período"),
      tile("chamadas sem sessão", numero(x.chamadas_sem_sessao), "não dá para agrupar"),
    );
  }

  function mostrarConferencia(c, listas) {
    const itens = [];
    if (!c.alegaram) {
      itens.push(el("li", {}, "Nenhuma chamada disse vir do Claude ou do ChatGPT no período."));
    } else {
      itens.push(el("li", {}, `${porcento(c.fatia_fora)} das chamadas que disseram vir do Claude ou do ChatGPT ` +
        `(${numero(c.fora_das_faixas)} de ${numero(c.alegaram)}) vieram de fora das faixas oficiais e contaram como plataforma ` +
        "não verificada."));
      c.por_plataforma.forEach((p) => itens.push(el("li", {}, `${NOMES_DE_CLIENTE[p.plataforma] || p.plataforma}: ` +
        `${numero(p.fora_das_faixas)} de ${numero(p.alegaram)} fora das faixas.`)));
    }
    $("conferencia").replaceChildren(...itens);
    $("listas").replaceChildren(...listas.map((l) => {
      const nome = NOMES_DE_CLIENTE[l.plataforma] || l.plataforma;
      if (!l.tem_lista) {
        return el("li", {}, `${nome}: a ${l.empresa} não publica lista de IP. Quem diz vir de lá conta pela declaração, ` +
          "sem conferência.");
      }
      const origem = l.origem === "imagem" ? ", cópia que veio na imagem" : "";
      const item = el("li", {}, `${nome}: ${contagem(l.faixas, "faixa", "faixas")} da ${l.empresa}, conferidas em ` +
        `${dataCurta(l.conferida_em)}${origem} · `, el("a", { href: l.pagina, rel: "noopener noreferrer", target: "_blank" }, "fonte"));
      if (l.ultima_falha) {
        item.append(el("div", { class: "nota" }, `A última atualização falhou em ${dataCurta(l.ultima_falha.quando)} ` +
          `(${l.ultima_falha.motivo}). Vale a lista anterior.`));
      }
      return item;
    }));
  }

  function mostrar(d) {
    mostrarVolta(d.retencao);
    mostrarFerramentas(d);
    mostrarTiles(d.totais);
    graficoNoTempo(d.por_dia);
    barras($("por-cliente"), d.por_cliente, {
      nome: (i) => NOMES_DE_CLIENTE[i.cliente] || i.cliente, valor: (i) => i.chamadas, detalhe: detalheDoCliente,
    });
    mostrarDiretas(d.diretas);
    mostrarConferencia(d.conferencia, d.listas_de_ip || []);
    $("erros").replaceChildren(d.erros_recentes.length
      ? tabela(["Dia", "Ferramenta", "Cliente", "Tipo", "Quantas"], d.erros_recentes.map((e) => [diaCurto(e.dia),
        e.ferramenta || "—", NOMES_DE_CLIENTE[e.cliente] || e.cliente, NOMES_DE_RESULTADO[e.resultado] || e.resultado,
        numero(e.quantas)]))
      : el("p", { class: "vazio" }, "Nenhum erro nos últimos 7 dias."));
    $("bases").replaceChildren(...d.estimativas.map((b) => el("li", {},
      `${contagem(b.quantidade, b.o_que[0], b.o_que[1])} no mês` +
      (b.voltaram === null ? "" : `, ${contagem(b.voltaram, "voltou", "voltaram")}`) + `: ${b.explicacao}.`)));
    $("observacoes").replaceChildren(...d.observacoes.map((o) => el("li", {}, o)));
    $("atualizado").textContent = `Atualizado às ${new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`;
    $("aviso").hidden = true;
    $("painel").hidden = false;
  }

  async function carregar() {
    try {
      const r = await api(`/api/v1/conector/uso?dias=${$("dias").value}&testes=${$("testes").checked}`);
      $("filtros").hidden = false;
      mostrar(await r.json());
    } catch (e) {
      avisar(e.message, e.entrar);
      if (!e.entrar) $("filtros").hidden = false;
    }
  }

  async function exportar() {
    try {
      const r = await api(`/api/v1/conector/uso.csv?dias=${Math.max(Number($("dias").value), 1)}`);
      const url = URL.createObjectURL(await r.blob());
      const link = el("a", { href: url, download: "uso-do-conector.csv" });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      avisar(e.message, e.entrar);
    }
  }

  $("dias").addEventListener("change", carregar);
  $("testes").addEventListener("change", carregar);
  $("csv").addEventListener("click", exportar);
  carregar();
})();
