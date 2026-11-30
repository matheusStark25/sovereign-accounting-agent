# Rede: uma VCN com uma sub-rede pública. Da internet só entram as portas 80 (redirecionamento para HTTPS e o desafio do
# Let's Encrypt) e 443. O SSH (22) só aceita o endereço privado do Bastion, de dentro da sub-rede. A saída também é
# restrita: 80 (espelhos do Ubuntu e OCSP), 443 (GHCR, Groq, Let's Encrypt, APIs da Oracle) e 587 (e-mail dos alertas).
#
# A lista de segurança da sub-rede vale para todo cartão de rede nela (inclusive o do Bastion) e soma com o grupo de
# segurança do servidor: por isso ela só tem o ICMP de descoberta de MTU e a ida do Bastion à porta 22.

locals {
  cidr_da_vcn       = "10.42.0.0/16"
  cidr_da_sub_rede  = "10.42.1.0/24"
  portas_de_entrada = { http = 80, https = 443 }
  portas_de_saida   = { http = 80, https = 443, smtp_submissao = 587 }
}

resource "oci_core_vcn" "rede" {
  compartment_id = local.compartimento
  cidr_blocks    = [local.cidr_da_vcn]
  display_name   = "${local.nome}-vcn"
  dns_label      = local.nome
  freeform_tags  = local.etiquetas
}

resource "oci_core_internet_gateway" "internet" {
  compartment_id = local.compartimento
  vcn_id         = oci_core_vcn.rede.id
  display_name   = "${local.nome}-internet"
  enabled        = true
  freeform_tags  = local.etiquetas
}

resource "oci_core_route_table" "publica" {
  compartment_id = local.compartimento
  vcn_id         = oci_core_vcn.rede.id
  display_name   = "${local.nome}-rotas"
  freeform_tags  = local.etiquetas

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.internet.id
  }
}

# A lista padrão da VCN (que a Oracle cria com o SSH aberto para 0.0.0.0/0) fica vazia e sem uso.
resource "oci_core_default_security_list" "padrao_fechada" {
  manage_default_resource_id = oci_core_vcn.rede.default_security_list_id
  display_name               = "${local.nome}-padrao-sem-regras"
  freeform_tags              = local.etiquetas
}

resource "oci_core_security_list" "sub_rede" {
  compartment_id = local.compartimento
  vcn_id         = oci_core_vcn.rede.id
  display_name   = "${local.nome}-sub-rede"
  freeform_tags  = local.etiquetas

  # Sem esta mensagem ICMP (tipo 3, código 4) a conexão trava quando um caminho tem MTU menor. Sem estado: a mensagem não
  # tem resposta, então não precisa ocupar a tabela de conexões.
  ingress_security_rules {
    description = "Descoberta de MTU do caminho"
    protocol    = "1"
    source      = "0.0.0.0/0"
    source_type = "CIDR_BLOCK"
    stateless   = true

    icmp_options {
      type = 3
      code = 4
    }
  }

  # O Bastion fica nesta sub-rede e sai daqui para a porta 22 do servidor (a entrada é conferida no grupo do servidor).
  egress_security_rules {
    description      = "Bastion para o SSH do servidor, dentro da sub-rede"
    protocol         = "6"
    destination      = local.cidr_da_sub_rede
    destination_type = "CIDR_BLOCK"
    stateless        = false

    tcp_options {
      min = 22
      max = 22
    }
  }
}

resource "oci_core_subnet" "publica" {
  compartment_id             = local.compartimento
  vcn_id                     = oci_core_vcn.rede.id
  cidr_block                 = local.cidr_da_sub_rede
  display_name               = "${local.nome}-publica"
  dns_label                  = "publica"
  route_table_id             = oci_core_route_table.publica.id
  security_list_ids          = [oci_core_security_list.sub_rede.id]
  prohibit_public_ip_on_vnic = false
  freeform_tags              = local.etiquetas
}

resource "oci_core_network_security_group" "servidor" {
  compartment_id = local.compartimento
  vcn_id         = oci_core_vcn.rede.id
  display_name   = "${local.nome}-servidor"
  freeform_tags  = local.etiquetas
}

# As regras de entrada têm estado de propósito: sem estado, a resposta precisaria de uma regra de saída aberta para
# qualquer destino a partir das portas 80, 443 e 22. A tabela de conexões do A1 sobra para uma demonstração.
resource "oci_core_network_security_group_security_rule" "entrada_web" {
  #checkov:skip=CKV_OCI_21:regra com estado de propósito (sem estado exigiria saída aberta a partir das portas 80 e 443)
  for_each = local.portas_de_entrada

  network_security_group_id = oci_core_network_security_group.servidor.id
  description               = "Internet para o Caddy (${each.key})"
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = "0.0.0.0/0"
  source_type               = "CIDR_BLOCK"
  stateless                 = false

  tcp_options {
    destination_port_range {
      min = each.value
      max = each.value
    }
  }
}

resource "oci_core_network_security_group_security_rule" "ssh_do_bastion" {
  #checkov:skip=CKV_OCI_21:regra com estado de propósito, e a origem é só o IP privado do Bastion
  network_security_group_id = oci_core_network_security_group.servidor.id
  description               = "SSH só do endereço privado do Bastion"
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = "${oci_bastion_bastion.acesso.private_endpoint_ip_address}/32"
  source_type               = "CIDR_BLOCK"
  stateless                 = false

  tcp_options {
    destination_port_range {
      min = 22
      max = 22
    }
  }
}

# DNS e NTP do próprio OCI, no endereço local de serviço (169.254.169.254). Ficam explícitos para a restrição de saída não
# depender de exceção implícita.
resource "oci_core_network_security_group_security_rule" "servicos_locais" {
  for_each = { dns_udp = ["17", 53], dns_tcp = ["6", 53], ntp = ["17", 123] }

  network_security_group_id = oci_core_network_security_group.servidor.id
  description               = "Serviço local do OCI (${each.key})"
  direction                 = "EGRESS"
  protocol                  = each.value[0]
  destination               = "169.254.169.254/32"
  destination_type          = "CIDR_BLOCK"
  stateless                 = false

  dynamic "udp_options" {
    for_each = each.value[0] == "17" ? [each.value[1]] : []
    content {
      destination_port_range {
        min = udp_options.value
        max = udp_options.value
      }
    }
  }

  dynamic "tcp_options" {
    for_each = each.value[0] == "6" ? [each.value[1]] : []
    content {
      destination_port_range {
        min = tcp_options.value
        max = tcp_options.value
      }
    }
  }
}

resource "oci_core_network_security_group_security_rule" "saida" {
  for_each = local.portas_de_saida

  network_security_group_id = oci_core_network_security_group.servidor.id
  description               = "Saída do servidor (${each.key})"
  direction                 = "EGRESS"
  protocol                  = "6"
  destination               = "0.0.0.0/0"
  destination_type          = "CIDR_BLOCK"
  stateless                 = false

  tcp_options {
    destination_port_range {
      min = each.value
      max = each.value
    }
  }
}
