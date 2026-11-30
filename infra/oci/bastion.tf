# Acesso de administração sem SSH aberto para a internet: o OCI Bastion (grátis) abre sessões de até 3 horas, depois do
# login na Oracle, para a porta 22 do endereço privado do servidor. Pela mesma sessão passam os túneis para o Grafana
# (127.0.0.1:3000), o Prometheus e o Alertmanager, que nunca ficam na internet.

resource "oci_bastion_bastion" "acesso" {
  compartment_id               = local.compartimento
  bastion_type                 = "STANDARD"
  name                         = "${local.nome}bastion"
  target_subnet_id             = oci_core_subnet.publica.id
  client_cidr_block_allow_list = var.bastion_origens
  max_session_ttl_in_seconds   = 10800
  freeform_tags                = local.etiquetas
}
