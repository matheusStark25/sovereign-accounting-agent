#!/bin/bash
# Ponta a ponta da implantação num runner do CI, como root, na arquitetura do runner (o CI roda em amd64 e em arm64, o
# processador do servidor). Monta em volta da pilha o que o servidor da Oracle tem e então roda implantacao_e2e.py:
# - um "serviço de metadados" numa rede à parte, no endereço de verdade do OCI, e o controle de que um contêiner chega a
#   ele antes do firewall (sem o controle, o "não alcança" do teste de fumaça poderia passar por acaso);
# - um cliente da "internet" numa rede à parte (o servidor é 10.251.0.1 para ele);
# - as regras da imagem da Oracle (só o SSH entra; REJECT no fim do INPUT e do FORWARD);
# - o firewall dos contêineres, tirado do modelo do cloud-init.
# Uso: implantacao_e2e.sh <registro/repositório>, com a imagem do CI já enviada ao registro com a tag "teste".
set -euo pipefail

repositorio="$1"
pasta="$(dirname "$0")"
imagem="busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
firewall="$(mktemp)"

# rede_a_parte, metadados_falsos e regras_da_imagem_da_oracle (o shellcheck confere o arquivo à parte)
# shellcheck source=/dev/null
. "$pasta/rede-de-teste.sh"

python3 "$pasta/implantacao_e2e.py" firewall > "$firewall"
metadados_falsos
rede_a_parte internet net 10.251.0.1 10.251.0.2
docker run --rm "$imagem" wget -q -T 5 -O - http://169.254.169.254/ | grep -q identidade-da-instancia \
  || { echo "FALHOU: controle: sem o firewall, o contêiner não chegou aos metadados falsos" >&2; exit 1; }
regras_da_imagem_da_oracle
bash "$firewall" --aplicar
python3 "$pasta/implantacao_e2e.py" pilha "$repositorio"
