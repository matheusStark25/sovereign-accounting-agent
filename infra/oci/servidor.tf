# O servidor: um Ampere A1 (ARM64) de 2 OCPU e 12 GB com Ubuntu 24.04, que vai rodar a pilha do docker compose atrás do
# Caddy. O cloud-init prepara a máquina na primeira subida e para no primeiro erro:
# - SSH só por chave;
# - disco de dados montado (o Docker não sobe sem ele);
# - a regra que impede os contêineres de alcançar o serviço de metadados;
# - o Docker e o cosign.
# O firewall que vem na imagem fica como está: as portas 80 e 443 chegam ao Caddy como porta publicada do Docker. O
# agente de implantação (servidor/agente.py) roda a cada 5 minutos: confere o firewall, puxa do GHCR a imagem assinada
# pelo CI (sem credencial da nuvem no GitHub), implanta, roda o teste de fumaça e volta sozinho se ele falhar.

data "oci_core_images" "ubuntu" {
  compartment_id           = var.tenancy_ocid
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "24.04"
  shape                    = "VM.Standard.A1.Flex"
  state                    = "AVAILABLE"
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"

  # a versão completa (com o Oracle Cloud Agent, que manda as métricas do alarme de servidor parado), não a Minimal
  filter {
    name   = "display_name"
    values = ["^Canonical-Ubuntu-24\\.04-aarch64-"]
    regex  = true
  }
}

resource "oci_core_instance" "servidor" {
  #checkov:skip=CKV_OCI_4:a criptografia em trânsito do boot está no campo atual is_pv_encryption_in_transit_enabled (abaixo); a verificação olha só o launch_options, obsoleto na API
  compartment_id      = local.compartimento
  availability_domain = local.dominio_de_disponibilidade
  display_name        = "${local.nome}-servidor"
  shape               = "VM.Standard.A1.Flex"
  freeform_tags       = local.etiquetas

  shape_config {
    ocpus         = local.ocpus
    memory_in_gbs = local.memoria_gb
  }

  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.ubuntu.images[0].id
    boot_volume_size_in_gbs = local.disco_de_boot_gb
    boot_volume_vpus_per_gb = 10 # desempenho "equilibrado", o do Always Free
    kms_key_id              = oci_kms_key.mestra.id
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.publica.id
    nsg_ids          = [oci_core_network_security_group.servidor.id]
    assign_public_ip = false # o IP público é o reservado (abaixo), que não muda se o servidor for recriado
    hostname_label   = "servidor"
    display_name     = "${local.nome}-servidor"
  }

  metadata = {
    ssh_authorized_keys = trimspace(var.chave_ssh_publica)
    user_data = base64gzip(templatefile("${path.module}/cloud-init.yaml.tftpl", {
      dominio          = var.dominio
      imagem           = var.imagem
      identidade_do_ci = var.identidade_do_ci
      regiao           = var.region
      cofre            = oci_kms_vault.cofre.id
      segredo_gerado   = oci_vault_secret.gerado.id
      topico           = oci_ons_notification_topic.alertas.id
      disco_de_dados   = local.dispositivo_de_dados
      agente           = file("${path.module}/servidor/agente.py")
    }))
  }

  # Só o serviço de metadados novo (IMDSv2, com cabeçalho): o antigo deixa qualquer processo ler as credenciais da máquina.
  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }

  is_pv_encryption_in_transit_enabled = true

  availability_config {
    recovery_action = "RESTORE_INSTANCE"
  }

  agent_config {
    is_monitoring_disabled = false
    is_management_disabled = false

    plugins_config {
      name          = "Compute Instance Monitoring"
      desired_state = "ENABLED"
    }
  }

  lifecycle {
    # Imagem nova do Ubuntu ou cloud-init alterado não recriam o servidor (ele se atualiza sozinho e o cloud-init só roda na
    # primeira subida). Recriar pediria vaga de A1 de novo, e ela às vezes falta.
    ignore_changes = [source_details[0].source_id, metadata["user_data"]]

    precondition {
      condition     = local.ocpus * 744 <= 1500 && local.memoria_gb * 744 <= 9000
      error_message = "O servidor passaria do Always Free do A1 (1.500 OCPU-hora e 9.000 GB-hora por mês)."
    }
  }

  depends_on = [oci_limits_quota.so_o_gratis, time_sleep.politica_dos_discos]
}

data "oci_core_vnic_attachments" "servidor" {
  compartment_id = local.compartimento
  instance_id    = oci_core_instance.servidor.id
}

data "oci_core_private_ips" "servidor" {
  vnic_id = data.oci_core_vnic_attachments.servidor.vnic_attachments[0].vnic_id
}

# IP reservado: o registro A do domínio aponta para ele e continua valendo se o servidor for recriado.
resource "oci_core_public_ip" "servidor" {
  compartment_id = local.compartimento
  lifetime       = "RESERVED"
  display_name   = "${local.nome}-ip"
  private_ip_id  = data.oci_core_private_ips.servidor.private_ips[0].id
  freeform_tags  = local.etiquetas
}
