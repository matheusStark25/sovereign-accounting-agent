#!/bin/bash
# Confere o firewall do servidor num runner do GitHub (Ubuntu com Docker), contra regras equivalentes às da imagem da
# Oracle. A documentação diz que a imagem só deixa entrar o SSH, e o rules.v4 dela termina o INPUT e o FORWARD com REJECT;
# é o que se monta aqui. Os metadados e um "cliente da internet" ficam em redes à parte (network namespaces), como no
# OCI, onde o 169.254.169.254 não é endereço do servidor. O que se prova:
# - a porta publicada de um contêiner (o caminho do Caddy) chega de fora, e uma porta do próprio servidor não;
# - um contêiner não alcança os metadados, e o próprio servidor alcança;
# - a saída dos contêineres para a internet continua.
# Uso, como root: firewall.sh <o sovereign-firewall-conteineres gerado pelo cloud-init>
set -euo pipefail

script="$1"
imagem="busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"

falha() {
  echo "FALHOU: $*" >&2
  iptables -S >&2 || true
  exit 1
}

rede_a_parte() { # nome, interface do lado do servidor, endereço do servidor, endereço da rede
  ip netns add "$1"
  ip link add "$2" type veth peer name "$2-ns"
  ip link set "$2-ns" netns "$1"
  ip addr add "$3/30" dev "$2"
  ip link set "$2" up
  ip netns exec "$1" ip link set lo up
  ip netns exec "$1" ip addr add "$4/30" dev "$2-ns"
  ip netns exec "$1" ip link set "$2-ns" up
  ip netns exec "$1" ip route add default via "$3"
}

# os metadados fora do servidor, com o endereço de verdade do OCI
rede_a_parte metadados md 10.250.0.1 10.250.0.2
ip netns exec metadados ip addr add 169.254.169.254/32 dev md-ns
ip route add 169.254.169.254/32 via 10.250.0.2
mkdir -p /tmp/metadados /tmp/servidor
echo identidade-da-instancia > /tmp/metadados/index.html
echo porta-do-servidor > /tmp/servidor/index.html
ip netns exec metadados python3 -m http.server 80 --bind 169.254.169.254 --directory /tmp/metadados >/dev/null 2>&1 &

# um cliente da internet
rede_a_parte internet net 10.251.0.1 10.251.0.2

# o "Caddy" (um contêiner com a porta 80 publicada) e um serviço do próprio servidor, fora do Docker
docker run -d --rm --name web -p 80:8080 "$imagem" \
  sh -c 'mkdir -p /www && echo caddy > /www/index.html && exec httpd -f -p 8080 -h /www' >/dev/null
python3 -m http.server 8081 --bind 0.0.0.0 --directory /tmp/servidor >/dev/null 2>&1 &
sleep 3

de_fora() { ip netns exec internet curl -fsS -m 5 "$1"; }
do_conteiner() { docker run --rm "$imagem" wget -q -T 5 -O - "$1"; }

# controles: sem firewall nenhum, a montagem funciona (de fora chegam as duas portas, o contêiner chega aos metadados)
de_fora http://10.251.0.1/ | grep -q caddy || falha "controle: a porta publicada não chegou de fora"
de_fora http://10.251.0.1:8081/ | grep -q porta-do-servidor || falha "controle: a porta do servidor não chegou de fora"
do_conteiner http://169.254.169.254/ | grep -q identidade-da-instancia || falha "controle: o contêiner não chegou aos metadados"

# regras equivalentes às da imagem da Oracle (o Docker já pôs as dele no começo do FORWARD, como acontece no servidor)
iptables -A INPUT -m state --state RELATED,ESTABLISHED -j ACCEPT
iptables -A INPUT -p icmp -j ACCEPT
iptables -A INPUT -i lo -j ACCEPT
iptables -A INPUT -p tcp -m state --state NEW -m tcp --dport 22 -j ACCEPT
iptables -A INPUT -j REJECT --reject-with icmp-host-prohibited
iptables -A FORWARD -j REJECT --reject-with icmp-host-prohibited

# o firewall do servidor, o mesmo script do cloud-init
bash "$script" --aplicar

de_fora http://10.251.0.1/ | grep -q caddy || falha "a porta publicada (o caminho do Caddy) não chega de fora"
if de_fora http://10.251.0.1:8081/ >/dev/null 2>&1; then
  falha "uma porta do próprio servidor chegou de fora: as regras da imagem não estão valendo"
fi
if do_conteiner http://169.254.169.254/ >/dev/null 2>&1; then
  falha "um contêiner chegou aos metadados (a identidade da instância lê os segredos do Vault)"
fi
curl -fsS -m 5 http://169.254.169.254/ | grep -q identidade-da-instancia || falha "o próprio servidor deixou de chegar aos metadados"
docker run --rm "$imagem" wget -q -T 15 -O /dev/null http://example.com/ || falha "a saída dos contêineres para a internet parou"
bash "$script" --conferir || falha "a regra dos metadados não está no lugar"
docker stop web >/dev/null
echo "firewall conferido: Caddy alcançável de fora, porta do servidor fechada, metadados fora do alcance dos contêineres"
