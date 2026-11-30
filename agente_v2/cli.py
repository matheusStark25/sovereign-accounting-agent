"""Linha de comando de administração.

    python -m agente_v2.cli criar-usuario --usuario maria --tenant empresa_a --papeis accountant
    python -m agente_v2.cli desativar-2fa --usuario maria              # perdeu o celular e os códigos de recuperação
    python -m agente_v2.cli gerar-chaves-rpa --saida ./chaves
    python -m agente_v2.cli verificar-auditoria --tenant empresa_a
    python -m agente_v2.cli ancorar-auditoria                        # publica o cabeçalho das trilhas fora do servidor
    python -m agente_v2.cli conferir-ancoras                         # trilha contra as âncoras publicadas
    python -m agente_v2.cli gerar-segredo
    python -m agente_v2.cli gerar-chave-governanca
    python -m agente_v2.cli verificar-ia --env-file .env
    python -m agente_v2.cli calibrar-fgts --canal msedge --saida ./calibragem
    python -m agente_v2.cli baixar-extrato --portal pgmei --documento 11.222.333/0001-81 --ano 2026 --canal msedge
    python -m agente_v2.cli baixar-extrato --portal nfe --documento <chave 1> --documento <chave 2> --canal msedge   # NF-e, CT-e ou NFC-e
    python -m agente_v2.cli baixar-extrato --portal fgts --documento 529.982.247-25 --canal msedge
    python -m agente_v2.cli observar-pasta --usuario maria            # o PDF baixado no navegador normal entra sozinho
    python -m agente_v2.cli baixar-xml-nfe --pfx empresa.pfx --uf SP --chave <chave> --usuario maria   # XML pelo web service oficial
    python -m agente_v2.cli servidor-mcp                             # as ferramentas para Claude Desktop, Cursor e outros clientes MCP
    python -m agente_v2.cli baixar-modelos                           # modelos da busca na legislação (fixados por SHA-256)
    python -m agente_v2.cli atualizar-legislacao                     # baixa as leis do planalto.gov.br e regrava o corpus
    python -m agente_v2.cli indexar-legislacao                       # constrói o índice (BM25 + vetores) a partir do corpus
    python -m agente_v2.cli avaliar-legislacao                       # recall@k, MRR e latência de cada modo da busca
    python -m agente_v2.cli consultar-legislacao "prazo para pagar a rescisão"
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sys
from pathlib import Path


def _auth():
    from contabil_agente.security.auth import AuthService

    return AuthService()


def criar_usuario(args: argparse.Namespace) -> int:
    senha = os.environ.get("NOVA_SENHA") or getpass.getpass("Senha (mín. 10, misture maiúsculas, minúsculas, números ou símbolos): ")
    try:
        u = _auth().criar_usuario(args.usuario, senha, args.tenant, args.papeis.split(","))
    except ValueError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(u.to_dict(), ensure_ascii=False))
    return 0


def gerar_chaves_rpa(args: argparse.Namespace) -> int:
    from contabil_agente.security import pqc

    chaves = pqc.gerar_chaves_hibridas()
    pasta = Path(args.saida)
    pasta.mkdir(parents=True, exist_ok=True)
    pub, priv = pasta / "rpa_publica.json", pasta / "rpa_privada.json"
    pub.write_text(json.dumps(chaves.publica()), encoding="utf-8")
    priv.write_text(json.dumps(chaves.privada()), encoding="utf-8")
    try:
        os.chmod(priv, 0o600)
    except OSError:
        pass
    print(f"Chave pública:  {pub}\nChave privada:  {priv}  (guarde no Vault ou no worker; nunca versione)")
    print("RPA_PQC_PUBLIC_KEY=" + json.dumps(chaves.publica()))
    return 0


def desativar_2fa(args: argparse.Namespace) -> int:
    """Para quem perdeu o celular E os códigos de recuperação: o administrador desliga e a pessoa ativa de novo no painel."""
    if not _auth().redefinir_mfa(args.usuario):
        print(f"Erro: usuário {args.usuario!r} não encontrado.", file=sys.stderr)
        return 1
    print(f"Verificação em duas etapas desligada para {args.usuario}: o próximo login pede só a senha. Peça para ativar de novo no painel.")
    return 0


def verificar_auditoria(args: argparse.Namespace) -> int:
    from agente_v2.config import settings
    from contabil_agente.security.worm_audit import WormAudit

    worm = WormAudit.do_ambiente(settings.AUDIT_DIR)
    tenants = [args.tenant] if args.tenant else worm.tenants()
    ruim = 0
    for t in tenants:
        v = worm.verificar(t)
        print(json.dumps(v.to_dict(), ensure_ascii=False))
        ruim += 0 if v.ok else 1
    return 1 if ruim else 0


def _ancorador():
    from agente_v2.config import settings
    from contabil_agente.security.ancoragem import ancoragem_do_ambiente
    from contabil_agente.security.worm_audit import WormAudit

    worm = WormAudit.do_ambiente(settings.AUDIT_DIR)
    ancorador = ancoragem_do_ambiente(worm)
    if ancorador is None:
        print("Erro: defina AUDIT_ANCHOR_DIR (pasta em outro volume) e/ou AUDIT_ANCHOR_URL (serviço HTTPS).", file=sys.stderr)
    return worm, ancorador


def ancorar_auditoria(args: argparse.Namespace) -> int:
    """Publica o cabeçalho de cada trilha fora do servidor. Agende de hora em hora (cron ou agendador de tarefas)."""
    from contabil_agente.security.ancoragem import ErroDeAncora
    from contabil_agente.security.worm_audit import AuditoriaError

    worm, ancorador = _ancorador()
    if ancorador is None:
        return 2
    if args.tenant:
        try:
            saida = [{"tenant": args.tenant, **ancorador.ancorar(args.tenant)}]
        except (AuditoriaError, ErroDeAncora) as exc:
            saida = [{"tenant": args.tenant, "erro": str(exc)}]
    else:
        saida = ancorador.ancorar_todos()
    for item in saida:
        print(json.dumps(item, ensure_ascii=False))
    return 1 if any("erro" in item for item in saida) else 0


def conferir_ancoras(args: argparse.Namespace) -> int:
    """Confere cada trilha contra as âncoras publicadas: acusa cadeia refeita com a chave e trilha restaurada de backup."""
    worm, ancorador = _ancorador()
    if ancorador is None:
        return 2
    ruim = 0
    for tenant in [args.tenant] if args.tenant else worm.tenants():
        for c in ancorador.conferir(tenant):
            print(json.dumps({"tenant": tenant, **c.to_dict()}, ensure_ascii=False))
            ruim += 0 if c.ok else 1
    return 1 if ruim else 0


def gerar_chave_governanca(_: argparse.Namespace) -> int:
    import base64

    from contabil_agente.security import pqc

    par = pqc.DilithiumAssinatura.gerar_par()
    valor = json.dumps({"pub": base64.b64encode(par.publica).decode(), "priv": base64.b64encode(par.privada).decode()})
    print("Guarde no Vault (campo governanca_dsa_key) ou no ambiente do servidor; nunca versione:")
    print("GOVERNANCA_DSA_KEY=" + valor)
    return 0


def gerar_segredo(_: argparse.Namespace) -> int:
    print(secrets.token_urlsafe(48))
    return 0


def carregar_env(caminho: str) -> dict:
    """Lê um arquivo ``CHAVE=valor`` (comentários com #, aspas opcionais) sem exportar nada para o ambiente."""
    valores = {}
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valores[chave.strip()] = valor.strip().strip("\"'")
    return valores


def baixar_extrato(args: argparse.Namespace) -> int:
    """Baixa o extrato (FGTS por CPF, PGMEI por CNPJ) ou consulta o resumo de NF-e, CT-e ou NFC-e (uma ou várias chaves) com uma
    janela de navegador; a pessoa resolve só o captcha/login."""
    from contabil_agente.rpa import (
        ConfigPortalCTe, ConfigPortalFGTS, ConfigPortalNFCe, ConfigPortalNFe, ConfigPortalPGMEI, ErroDoRobo, HumanoNaoRespondeu,
        PortalBloqueouAutomacao, RoboConsultaNFe, RoboExtratoFGTS, RoboExtratoPGMEI, config_para_chave,
    )

    pgmei, nfe = args.portal == "pgmei", args.portal == "nfe"
    documentos = args.documento
    if not nfe and len(documentos) > 1:
        print(json.dumps({"status": "erro", "motivo": "um_documento_por_vez", "mensagem": "várias de uma vez só para --portal nfe"}, ensure_ascii=False))
        return 1

    def ajustar(cfg):
        return cfg.com(headless=bool(args.headless), **({"canal": args.canal} if args.canal else {}), **({"url": args.url} if args.url else {}))

    def carregar(cls):
        return ajustar(cls.carregar(args.config) if args.config else cls.carregar())

    def avisar(motivo: str, seletor: str, page) -> None:
        print(f"\n>>> Sua vez na janela do navegador: {motivo}", file=sys.stderr)

    def saida(status: str, codigo: int, **extra) -> int:
        print(json.dumps({"status": status, **extra}, ensure_ascii=False), flush=True)
        return codigo

    def um(documento: str) -> int:
        try:
            if nfe:  # o modelo gravado na chave (NF-e, CT-e ou NFC-e) escolhe o portal
                cfg = config_para_chave(documento, carregar(ConfigPortalNFe), carregar(ConfigPortalCTe), carregar(ConfigPortalNFCe))
                r = RoboConsultaNFe(cfg, args.saida, notificar_humano=avisar).executar(documento)
            elif pgmei:
                r = RoboExtratoPGMEI(carregar(ConfigPortalPGMEI), args.saida, notificar_humano=avisar).executar(documento, ano=args.ano)
            else:
                r = RoboExtratoFGTS(carregar(ConfigPortalFGTS), args.saida, notificar_humano=avisar).executar(documento)
        except PortalBloqueouAutomacao as exc:
            return saida("bloqueado", 3, mensagem=str(exc))
        except HumanoNaoRespondeu as exc:
            return saida("sem_resposta_da_pessoa", 4, mensagem=str(exc))
        except ErroDoRobo as exc:
            return saida("erro", 1, motivo=exc.motivo, mensagem=str(exc), diagnostico=str(Path(args.saida)))
        extra = {"modelo": r.dados.get("modelo"), "resumo": r.dados["resumo"]} if nfe else {}
        return saida("ok", 0, caminho=r.caminho, sha256=r.sha256, tamanho=r.tamanho, segundos_com_humano=round(r.segundos_com_humano, 1), **extra)

    codigos = [um(d) for d in documentos]  # várias chaves: uma linha de resultado por chave, na ordem
    return next((c for c in codigos if c), 0)


def calibrar_fgts(args: argparse.Namespace) -> int:
    """Abre o portal em um navegador de verdade; uma pessoa faz o caminho normal e o gravador anota só a estrutura."""
    from contabil_agente.rpa.calibracao import calibrar

    print("Vai abrir um navegador. Faça o caminho normal até baixar o extrato (login, captcha, menus, download).")
    print("Nada do que você digitar é gravado. Feche a janela quando terminar.")
    rel = calibrar(args.url, args.saida, canal=args.canal, user_data_dir=args.perfil)
    print(json.dumps({"hosts": rel["hosts"], "cliques": rel["cliques"], "downloads": len(rel["downloads"]),
                      "relatorio": str(Path(args.saida) / "calibragem.json")}, ensure_ascii=False))
    return 0


def verificar_ia(args: argparse.Namespace) -> int:
    """Chama de verdade cada provedor de IA configurado: a chave vale, o modelo existe e uma chamada mínima funciona."""
    from contabil_agente.chat.llm import GroqLLM, llm_do_ambiente
    from contabil_agente.pipeline.provedores import provedores_do_ambiente

    env = dict(os.environ)
    if args.env_file:
        env.update(carregar_env(args.env_file))
    verificados = []
    vistos = set()
    for p in provedores_do_ambiente(env).values():  # a Groq pode ocupar os dois papéis: verifica uma vez só
        if p is not None and id(p) not in vistos:
            vistos.add(id(p))
            verificados.append(p.verificar())
    groq = llm_do_ambiente(env)
    if isinstance(groq, GroqLLM):
        verificados.append(groq.verificar())
    from contabil_agente.voz import stt_do_ambiente

    whisper = stt_do_ambiente(env)
    if whisper is not None:
        verificados.append(whisper.verificar())
    if not verificados:
        print("Nenhuma chave de IA configurada (GROQ_API_KEY, DEEPSEEK_API_KEY, GEMINI_API_KEY).", file=sys.stderr)
        if args.env_file:
            em_branco = [n for n in ("GROQ_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY") if n in env and not env[n].strip()]
            if em_branco:
                print(f"No arquivo {args.env_file} estas chaves existem mas estão em branco: {', '.join(em_branco)}. "
                      "Cole o valor depois do '=' e salve (Ctrl+S).", file=sys.stderr)
        return 2
    for v in verificados:
        print(json.dumps(v, ensure_ascii=False))
    return 0 if all(v["chamada_ok"] for v in verificados) else 1


def baixar_xml_nfe(args: argparse.Namespace) -> int:
    """XML completo da NF-e pelo web service oficial (NFeDistribuicaoDFe), com o certificado A1 da empresa. Opcional: já envia ao sistema."""
    from contabil_agente.sefaz import CertificadoA1, ClienteDistribuicao, ErroDistribuicao

    from .observador import ClienteAPI, ErroDeEnvio

    def saida(status: str, **extra) -> None:
        print(json.dumps({"status": status, **extra}, ensure_ascii=False), flush=True)

    senha = os.environ.get("CERTIFICADO_SENHA") or getpass.getpass("Senha do certificado (.pfx): ")
    try:
        cert = CertificadoA1(args.pfx, senha)
        sefaz = ClienteDistribuicao(cert, args.uf, "homologacao" if args.homologacao else "producao", documento=args.cnpj,
                                    url=args.url, verificar=args.ca or True)
    except ErroDistribuicao as exc:
        saida("erro", motivo=exc.motivo, mensagem=str(exc))
        return 1
    api = None
    if args.usuario:
        api = ClienteAPI(args.api, args.usuario, os.environ.get("AGENTE_SENHA") or getpass.getpass(f"Senha de {args.usuario} no sistema: "))
    codigo = 0
    for chave in args.chave:
        try:
            xml, resp = sefaz.baixar_xml(chave, args.saida)
        except ErroDistribuicao as exc:
            saida("erro", final_da_chave=chave[-4:], motivo=exc.motivo, cstat=exc.cstat, mensagem=str(exc))
            codigo = 1
            continue
        extra = {}
        if api is not None:
            try:
                doc = api(Path(xml.caminho))
                extra = {"enviado": True, "tipo": doc.get("tipo"), "estado": doc.get("estado"), "requer_revisao": doc.get("requer_revisao")}
            except ErroDeEnvio as exc:
                extra, codigo = {"enviado": False, "erro_envio": str(exc)}, 1
        saida("ok", caminho=xml.caminho, sha256=xml.sha256, tamanho=xml.tamanho, cstat=resp.cstat, **extra)
    return codigo


def observar_pasta(args: argparse.Namespace) -> int:
    """Envia ao sistema cada PDF novo que aparecer na pasta (o extrato que você baixou no seu navegador normal)."""
    import time

    from .observador import ClienteAPI, ObservadorDePasta

    senha = os.environ.get("AGENTE_SENHA") or getpass.getpass(f"Senha de {args.usuario}: ")
    observador = ObservadorDePasta(Path(args.pasta).expanduser(), ClienteAPI(args.api, args.usuario, senha),
                                   desde=0.0 if args.incluir_existentes else None)
    print(f"Olhando {observador.pasta} (Ctrl+C para parar). Baixe o PDF no seu navegador e ele entra sozinho.", file=sys.stderr)
    try:
        voltas = 0
        while True:
            for item in observador.varrer():
                print(json.dumps(item, ensure_ascii=False), flush=True)
            voltas += 1
            if args.uma_vez and voltas >= 2:  # duas voltas: a primeira vê o arquivo, a segunda confirma que parou de crescer
                return 0
            time.sleep(args.intervalo)
    except KeyboardInterrupt:
        return 0


def servidor_mcp(args: argparse.Namespace) -> int:
    import logging

    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)  # a saída padrão é do protocolo: log só no stderr
    from contabil_agente.chat.mcp_servidor import servir

    return servir()


def _log_da_legislacao() -> None:
    import logging

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # as URLs assinadas do CDN dos modelos não precisam ir para o log


def baixar_modelos(args: argparse.Namespace) -> int:
    """Baixa (se faltar) e confere pelo SHA-256 os dois modelos da busca na legislação, na variante deste processador."""
    from contabil_agente.rag.modelos import ErroDeModelo, arquitetura, garantir, modelos_da_maquina, pasta_de_modelos

    _log_da_legislacao()
    try:
        for modelo in modelos_da_maquina():
            onnx, tokenizador = garantir(modelo, pasta_de_modelos())
            print(json.dumps({"modelo": modelo.repositorio, "revisao": modelo.revisao, "arquitetura": arquitetura(),
                              "onnx": str(onnx), "sha256": modelo.onnx.sha256, "conferido": "sha256"}, ensure_ascii=False))
    except ErroDeModelo as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def atualizar_legislacao(args: argparse.Namespace) -> int:
    """Baixa de novo as páginas do planalto.gov.br e regrava o corpus (``contabil_agente/rag/corpus``)."""
    import httpx

    from contabil_agente.rag.corpus import ErroDeCorpus, atualizar_corpus

    _log_da_legislacao()
    try:
        for a in atualizar_corpus(forcar=args.forcar):
            print(json.dumps(a.__dict__, ensure_ascii=False))
    except (ErroDeCorpus, httpx.HTTPError) as exc:
        print(f"Nada foi gravado: {exc}", file=sys.stderr)
        return 1
    print("Reconstrua o índice: python -m agente_v2.cli indexar-legislacao", file=sys.stderr)
    return 0


def indexar_legislacao(args: argparse.Namespace) -> int:
    """Constrói o índice da legislação a partir do corpus versionado (baixa os modelos se faltarem)."""
    from contabil_agente.rag.busca import caminho_do_indice
    from contabil_agente.rag.corpus import ErroDeCorpus
    from contabil_agente.rag.indexacao import indexar
    from contabil_agente.rag.indice import ErroDeIndice
    from contabil_agente.rag.modelos import ErroDeModelo, pasta_de_modelos

    _log_da_legislacao()
    destino = Path(args.saida) if args.saida else caminho_do_indice()
    try:
        meta = indexar(destino, raiz_dos_modelos=pasta_de_modelos())
    except (ErroDeCorpus, ErroDeIndice, ErroDeModelo) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps({"indice": str(destino), "indice_id": meta["indice_id"], "trechos": meta["trechos"],
                      "quarentena": len(meta["quarentena"]), "identificadores_mascarados": meta["identificadores_mascarados"]}, ensure_ascii=False))
    return 0


def avaliar_legislacao(args: argparse.Namespace) -> int:
    """Roda os conjuntos de avaliação (calibração e separado) e mostra a tabela de cada um (e as falhas, com --detalhes)."""
    from contabil_agente.rag.avaliacao import CONJUNTOS, TITULOS, avaliar, carregar_perguntas, limiar_sugerido, resumo, tabela_markdown
    from contabil_agente.rag.busca import MODO_PADRAO, MODOS, BaseLegislacao
    from contabil_agente.rag.indice import ErroDeIndice
    from contabil_agente.rag.modelos import ErroDeModelo

    _log_da_legislacao()
    try:
        base = BaseLegislacao.do_ambiente()
    except (ErroDeIndice, ErroDeModelo) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if base is None:
        print("Sem índice. Rode: python -m agente_v2.cli indexar-legislacao", file=sys.stderr)
        return 1
    for conjunto in (CONJUNTOS if args.conjunto == "ambos" else [args.conjunto]):
        resultados = avaliar(base, carregar_perguntas(CONJUNTOS[conjunto]), args.modo or MODOS, max(1, args.repeticoes))
        print(f"## {TITULOS[conjunto]}\n\n{tabela_markdown(resultados)}\n")
        if args.detalhes:
            for modo, r in resultados.items():
                for falha in r.falhas:
                    print(json.dumps({"conjunto": conjunto, "modo": modo, **falha}, ensure_ascii=False))
            com = resultados.get(MODO_PADRAO)
            if com is not None:
                print(json.dumps({"conjunto": conjunto, "limiar_sugerido": limiar_sugerido(com), **resumo(resultados)}, ensure_ascii=False))
    return 0


def consultar_legislacao(args: argparse.Namespace) -> int:
    """Os trechos de lei que respondem à pergunta, com a citação e o link (sem IA)."""
    from contabil_agente.rag.busca import BaseLegislacao, ErroDeBusca
    from contabil_agente.rag.indice import ErroDeIndice
    from contabil_agente.rag.modelos import ErroDeModelo

    try:
        base = BaseLegislacao.do_ambiente()
        if base is None:
            print("Sem índice. Rode: python -m agente_v2.cli indexar-legislacao", file=sys.stderr)
            return 1
        busca = base.buscar(args.pergunta, k=args.quantidade, fonte=args.fonte)
    except (ErroDeIndice, ErroDeModelo, ErroDeBusca) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    relevantes = [r for r in busca.resultados if r.relevante]
    if not relevantes:
        print("Nenhum trecho da legislação consultada responde a esta pergunta.")
    for r in relevantes:
        print(f"{r.trecho.citacao}  ({r.trecho.url})\n{r.trecho.texto}\n")
    print(f"[{busca.modo}, {busca.tempos['total'] * 1000:.0f} ms]", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="agente_v2.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("criar-usuario")
    c.add_argument("--usuario", required=True)
    c.add_argument("--tenant", required=True)
    c.add_argument("--papeis", required=True, help="separados por vírgula: super_admin,tenant_admin,accountant,auditor,viewer")
    c.set_defaults(func=criar_usuario)
    d = sub.add_parser("desativar-2fa", help="desliga a verificação em duas etapas de quem perdeu o celular e os códigos de recuperação")
    d.add_argument("--usuario", required=True)
    d.set_defaults(func=desativar_2fa)
    k = sub.add_parser("gerar-chaves-rpa")
    k.add_argument("--saida", default="./chaves")
    k.set_defaults(func=gerar_chaves_rpa)
    a = sub.add_parser("verificar-auditoria")
    a.add_argument("--tenant")
    a.set_defaults(func=verificar_auditoria)
    an = sub.add_parser("ancorar-auditoria", help="publica o cabeçalho das trilhas em AUDIT_ANCHOR_DIR/AUDIT_ANCHOR_URL (agende de hora em hora)")
    an.add_argument("--tenant")
    an.set_defaults(func=ancorar_auditoria)
    ca = sub.add_parser("conferir-ancoras", help="confere as trilhas contra as âncoras publicadas fora do servidor")
    ca.add_argument("--tenant")
    ca.set_defaults(func=conferir_ancoras)
    s = sub.add_parser("gerar-segredo")
    s.set_defaults(func=gerar_segredo)
    g = sub.add_parser("gerar-chave-governanca")
    g.set_defaults(func=gerar_chave_governanca)
    v = sub.add_parser("verificar-ia", help="testa de verdade as chaves e os modelos de IA configurados")
    v.add_argument("--env-file", help="arquivo CHAVE=valor com as chaves (ex.: .env)")
    v.set_defaults(func=verificar_ia)
    e = sub.add_parser("baixar-extrato", help="baixa o extrato do FGTS (CPF) ou do PGMEI (CNPJ) ou consulta NF-e, CT-e e NFC-e (chave); a pessoa resolve só o captcha/login")
    e.add_argument("--portal", choices=("fgts", "pgmei", "nfe"), required=True)
    e.add_argument("--documento", required=True, action="append",
                   help="CPF (fgts), CNPJ (pgmei) ou chave de acesso de 44 dígitos de NF-e, CT-e ou NFC-e (nfe; repita para várias)")
    e.add_argument("--ano", type=int, help="ano do extrato (só pgmei; padrão: o ano atual)")
    e.add_argument("--saida", default="./extratos", help="pasta de trabalho: PDFs, perfil do navegador e diagnósticos")
    e.add_argument("--canal", help="msedge ou chrome (navegador já instalado)")
    e.add_argument("--url", help="página inicial do portal (padrão: a da configuração)")
    e.add_argument("--config", help="YAML com seletores, rótulos e tempos (sobrescreve o padrão)")
    e.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)  # sem janela: só para testes; a pessoa precisa ver a tela
    e.set_defaults(func=baixar_extrato)
    f = sub.add_parser("calibrar-fgts", help="grava a estrutura do portal do FGTS enquanto uma pessoa o percorre")
    f.add_argument("--url", default="https://www.caixa.gov.br", help="página inicial do caminho")
    f.add_argument("--saida", default="./calibragem")
    f.add_argument("--canal", help="msedge ou chrome (navegador já instalado); padrão: Chromium do Playwright")
    f.add_argument("--perfil", help="pasta do perfil do navegador (a sessão logada fica guardada nela)")
    f.set_defaults(func=calibrar_fgts)
    x = sub.add_parser("baixar-xml-nfe", help="XML completo da NF-e pelo web service oficial da SEFAZ, com o certificado A1 da empresa")
    x.add_argument("--pfx", required=True, help="certificado A1 (.pfx/.p12); a senha vem de CERTIFICADO_SENHA ou é perguntada")
    x.add_argument("--uf", required=True, help="UF da empresa (sigla, como SP)")
    x.add_argument("--chave", required=True, action="append", help="chave de acesso de 44 dígitos (repita para várias)")
    x.add_argument("--cnpj", help="CNPJ da empresa (padrão: o que está no certificado)")
    x.add_argument("--saida", default="./xmls", help="pasta onde o XML é gravado")
    x.add_argument("--homologacao", action="store_true", help="usa o ambiente de homologação da SEFAZ")
    x.add_argument("--usuario", help="se informado, já envia o XML ao sistema (pipeline de documentos) com este usuário")
    x.add_argument("--api", default="http://127.0.0.1:8000", help="endereço da API do sistema (com --usuario)")
    x.add_argument("--url", help=argparse.SUPPRESS)  # endereço do web service: só para testes
    x.add_argument("--ca", help=argparse.SUPPRESS)  # CA para conferir o servidor: só para testes
    x.set_defaults(func=baixar_xml_nfe)
    o = sub.add_parser("observar-pasta", help="envia ao sistema cada PDF novo da pasta (o extrato baixado no seu navegador normal)")
    o.add_argument("--pasta", default=str(Path.home() / "Downloads"))
    o.add_argument("--api", default="http://127.0.0.1:8000", help="endereço da API do sistema")
    o.add_argument("--usuario", required=True, help="usuário do sistema (a senha vem de AGENTE_SENHA ou é perguntada)")
    o.add_argument("--intervalo", type=float, default=2.0, help="segundos entre uma olhada e outra")
    o.add_argument("--incluir-existentes", action="store_true", help="envia também os PDFs que já estavam na pasta")
    o.add_argument("--uma-vez", action="store_true", help="olha a pasta, envia o que estiver pronto e sai")
    o.set_defaults(func=observar_pasta)
    mc = sub.add_parser("servidor-mcp", help="servidor MCP (stdio) com as ferramentas de cálculo e validação, para assistentes de IA compatíveis")
    mc.set_defaults(func=servidor_mcp)
    bm = sub.add_parser("baixar-modelos", help="baixa e confere (SHA-256) os modelos da busca na legislação, em RAG_MODELOS_DIR")
    bm.set_defaults(func=baixar_modelos)
    al = sub.add_parser("atualizar-legislacao", help="baixa as leis do planalto.gov.br e regrava o corpus versionado")
    al.add_argument("--forcar", action="store_true", help="grava mesmo se uma lei perder mais de 10%% dos artigos")
    al.set_defaults(func=atualizar_legislacao)
    il = sub.add_parser("indexar-legislacao", help="constrói o índice da legislação (BM25 + vetores) a partir do corpus")
    il.add_argument("--saida", help="arquivo do índice (padrão: RAG_INDICE ou DATA_DIR/rag/legislacao.sqlite)")
    il.set_defaults(func=indexar_legislacao)
    av = sub.add_parser("avaliar-legislacao", help="recall@k, MRR e latência da busca com as perguntas de avaliação")
    av.add_argument("--modo", action="append", choices=("bm25", "vetor", "hibrido", "vetor+reclassificacao", "hibrido+reclassificacao"),
                    help="repita para vários")
    av.add_argument("--conjunto", choices=("calibracao", "separado", "ambos"), default="ambos",
                    help="calibracao: onde os parâmetros foram escolhidos; separado: nunca usado para ajustar (padrão: os dois)")
    av.add_argument("--repeticoes", type=int, default=3,
                    help="voltas por modo; a latência (p50, p95) sai de todas as medidas, a qualidade da primeira (padrão: 3)")
    av.add_argument("--detalhes", action="store_true", help="mostra as perguntas que falharam e a separação das notas")
    av.set_defaults(func=avaliar_legislacao)
    cl = sub.add_parser("consultar-legislacao", help="mostra os trechos de lei que respondem a uma pergunta, com a citação")
    cl.add_argument("pergunta")
    cl.add_argument("--fonte", help="só uma lei (id do corpus/fontes.yaml, como clt ou lgpd)")
    cl.add_argument("--quantidade", type=int, default=5)
    cl.set_defaults(func=consultar_legislacao)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
