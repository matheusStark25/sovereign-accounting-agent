# API + worker de documentos (mesma imagem; o compose troca o comando).
# O worker do RPA do FGTS NÃO roda aqui: ele abre um navegador para uma pessoa resolver captcha/login
# e por isso roda numa máquina com tela (veja o README, seção RPA).
FROM python:3.12-slim

# liga o pacote do GitHub Container Registry a este repositório (ele herda as permissões de acesso do repositório)
LABEL org.opencontainers.image.source="https://github.com/matheusStark25/sovereign-accounting-agent"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    AGENTE_ENV=production \
    RAG_MODELOS_DIR=/opt/rag/modelos \
    RAG_INDICE=/opt/rag/legislacao.sqlite

WORKDIR /app
# correções de segurança do sistema base (o CI passa o trivy na imagem pronta)
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
# As versões exatas testadas (requirements.lock) entram como restrição: dependência nova não chega à imagem sem teste.
# O pip só serve para montar a imagem e sai no fim: ele traz uma cópia antiga do setuptools (CVE-2025-47273, achada pelo
# trivy) e não é usado em produção.
COPY requirements.txt requirements.lock ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt -c requirements.lock \
    && pip uninstall -y pip

COPY agente_v2 ./agente_v2
COPY contabil_agente ./contabil_agente
COPY rules ./rules

# Busca na legislação (RAG): os dois modelos (baixados da revisão fixa e conferidos pelo SHA-256) e o índice das leis do
# corpus versionado entram na imagem. Ela sobe e busca sem internet, e o índice que roda é o que foi construído aqui. Fica
# fora de /data (volume) e é do root: o usuário da aplicação só lê. O baixar-modelos vem antes porque a indexação só usa o
# modelo de embeddings, e a busca padrão precisa também do cross-encoder (sem ele, a API sobe com a busca desligada).
RUN python -m agente_v2.cli baixar-modelos \
    && python -m agente_v2.cli indexar-legislacao

# Pacote de execução da demonstração na nuvem (compose de produção, Caddyfile e a configuração da observabilidade): o
# agente do servidor tira esta pasta da própria imagem assinada, então o que roda e como roda vêm do mesmo commit. É do
# root e só para leitura; a aplicação não usa.
COPY implantacao /opt/implantacao
COPY observabilidade /opt/implantacao/observabilidade

RUN useradd --system --uid 10001 --create-home app \
    && mkdir -p /data \
    && chown -R app:app /data /app
USER app
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# sem log de acesso: o IP de quem chama não fica guardado (o Caddy também não grava); o resto sai nas métricas
CMD ["uvicorn", "agente_v2.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-access-log"]
