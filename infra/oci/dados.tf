# Disco de dados (50 GB) separado do disco de boot: o Docker guarda nele as imagens e os volumes da pilha (banco de
# login, trilha de auditoria, Redis, Prometheus, Grafana). Se o servidor for recriado, o disco volta a ser anexado com os
# dados. Backup diário guardado por 3 dias: nunca mais que 4 backups ao mesmo tempo, dentro dos 5 do Always Free.

locals {
  # caminho estável do Oracle Cloud para o disco anexado (o cloud-init monta por ele, não por /dev/sdb)
  dispositivo_de_dados = "/dev/oracleoci/oraclevdb"
}

resource "oci_core_volume" "dados" {
  #checkov:skip=CKV_OCI_2:o backup é a oci_core_volume_backup_policy_assignment.dados abaixo (o backup_policy_id do volume é obsoleto no provedor); o teste infra.tftest.hcl confere
  compartment_id      = local.compartimento
  availability_domain = local.dominio_de_disponibilidade
  display_name        = "${local.nome}-dados"
  size_in_gbs         = local.disco_de_dados_gb
  vpus_per_gb         = 10
  kms_key_id          = oci_kms_key.mestra.id # cifrado com a chave mestra do Vault (segredos.tf)
  freeform_tags       = local.etiquetas

  depends_on = [oci_identity_policy.discos_com_a_chave_mestra]

  lifecycle {
    precondition {
      condition     = local.disco_de_boot_gb + local.disco_de_dados_gb <= local.limite_de_disco
      error_message = "Boot e dados passariam dos 200 GB de disco do Always Free."
    }
  }
}

resource "oci_core_volume_attachment" "dados" {
  attachment_type                     = "paravirtualized"
  instance_id                         = oci_core_instance.servidor.id
  volume_id                           = oci_core_volume.dados.id
  device                              = local.dispositivo_de_dados
  display_name                        = "${local.nome}-dados"
  is_pv_encryption_in_transit_enabled = true
}

resource "oci_core_volume_backup_policy" "diaria" {
  compartment_id = local.compartimento
  display_name   = "${local.nome}-diaria-${local.dias_de_backup}-dias"
  freeform_tags  = local.etiquetas

  schedules {
    backup_type       = "INCREMENTAL"
    period            = "ONE_DAY"
    hour_of_day       = 6 # 3h em Brasília, fora do horário de uso
    offset_type       = "STRUCTURED"
    time_zone         = "UTC"
    retention_seconds = local.dias_de_backup * 86400
  }

  lifecycle {
    precondition {
      condition     = local.dias_de_backup + 1 <= local.limite_backups
      error_message = "A retenção passaria dos 5 backups de volume do Always Free."
    }
  }
}

resource "oci_core_volume_backup_policy_assignment" "dados" {
  asset_id  = oci_core_volume.dados.id
  policy_id = oci_core_volume_backup_policy.diaria.id
}
