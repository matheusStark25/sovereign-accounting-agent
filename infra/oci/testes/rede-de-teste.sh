#!/bin/bash
# Funções comuns aos testes de rede do CI (firewall.sh e implantacao_e2e.sh), para rodar como root num runner do GitHub.

# Uma rede à parte (network namespace) ligada ao servidor por um par veth.
# Argumentos: nome, interface do lado do servidor, endereço do servidor, endereço da rede.
rede_a_parte() {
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

# Um "serviço de metadados" no endereço de verdade do OCI (169.254.169.254, porta 80), fora do servidor, como no OCI:
# o tráfego de um contêiner até ele passa pela cadeia FORWARD, que é onde a DOCKER-USER age.
metadados_falsos() {
  rede_a_parte metadados md 10.250.0.1 10.250.0.2
  ip netns exec metadados ip addr add 169.254.169.254/32 dev md-ns
  ip route add 169.254.169.254/32 via 10.250.0.2
  mkdir -p /tmp/metadados
  echo identidade-da-instancia > /tmp/metadados/index.html
  ip netns exec metadados python3 -m http.server 80 --bind 169.254.169.254 --directory /tmp/metadados >/dev/null 2>&1 &
  sleep 1
}

# Regras equivalentes às da imagem Ubuntu da Oracle: a documentação diz que ela só deixa entrar o SSH, e o rules.v4 dela
# termina o INPUT e o FORWARD com REJECT. O Docker já pôs as regras dele no começo do FORWARD, como acontece no servidor.
regras_da_imagem_da_oracle() {
  iptables -A INPUT -m state --state RELATED,ESTABLISHED -j ACCEPT
  iptables -A INPUT -p icmp -j ACCEPT
  iptables -A INPUT -i lo -j ACCEPT
  iptables -A INPUT -p tcp -m state --state NEW -m tcp --dport 22 -j ACCEPT
  iptables -A INPUT -j REJECT --reject-with icmp-host-prohibited
  iptables -A FORWARD -j REJECT --reject-with icmp-host-prohibited
}
