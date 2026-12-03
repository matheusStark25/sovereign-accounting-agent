# Segredos no OCI Vault, nunca no repositório, no GitHub ou no estado do Terraform. O estado (guardado pelo Resource
# Manager) só tem o conteúdo "PENDENTE" dos segredos e o e-mail dos alertas, que não é segredo: ele está no segredo
# alertas-email, na assinatura do Notifications e nos destinatários do orçamento.
#
# O Terraform cria só os cofres de cada segredo, com o conteúdo "PENDENTE" e sem nunca sobrescrever (ignore_changes):
# - os que uma pessoa escolhe ou recebe de outro serviço (senha do administrador, senha do Grafana, chave da Groq e a
#   senha SMTP dos alertas) você digita no console do Vault, numa versão nova;
# - os aleatórios da aplicação (JWT, HMAC da auditoria, senha do Redis e o par ML-DSA da governança) o próprio servidor
#   gera na primeira subida, com os geradores da aplicação, e grava no Vault. Ninguém os vê.
# O servidor lê os segredos pela identidade da instância (sem chave guardada nele) e os escreve num arquivo em /run, que
# fica na memória e some ao desligar.

locals {
  segredos_digitados = {
    "admin-senha"   = "Senha do administrador (ADMIN_PASSWORD). O 2FA é ativado no primeiro login."
    "grafana-senha" = "Senha do admin do Grafana (GRAFANA_ADMIN_PASSWORD)."
    "groq-api-key"  = "Chave da Groq só para a demonstração (GROQ_API_KEY), separada da de desenvolvimento."
    "smtp-usuario"  = "Usuário SMTP do Email Delivery (alertas do Alertmanager)."
    "smtp-senha"    = "Senha SMTP do Email Delivery (alertas do Alertmanager)."
  }
  segredo_gerado = "app-segredos-gerados"
}

resource "oci_kms_vault" "cofre" {
  compartment_id = local.compartimento
  display_name   = "${local.nome}-cofre"
  vault_type     = "DEFAULT" # o virtual private vault é pago
  freeform_tags  = local.etiquetas
}

# Chave mestra AES-256 guardada em HSM (FIPS 140-2 nível 3): 1 das 20 versões de chave em HSM do Always Free.
resource "oci_kms_key" "mestra" {
  compartment_id      = local.compartimento
  display_name        = "${local.nome}-chave-mestra"
  management_endpoint = oci_kms_vault.cofre.management_endpoint
  protection_mode     = "HSM"
  freeform_tags       = local.etiquetas

  key_shape {
    algorithm = "AES"
    length    = 32
  }
}

resource "oci_vault_secret" "digitado" {
  for_each = local.segredos_digitados

  compartment_id = local.compartimento
  vault_id       = oci_kms_vault.cofre.id
  key_id         = oci_kms_key.mestra.id
  secret_name    = each.key
  description    = each.value
  freeform_tags  = local.etiquetas

  secret_content {
    content_type = "BASE64"
    content      = base64encode("PENDENTE")
  }

  lifecycle {
    ignore_changes = [secret_content] # a versão de verdade entra pelo console e o Terraform não a toca
  }
}

resource "oci_vault_secret" "gerado" {
  compartment_id = local.compartimento
  vault_id       = oci_kms_vault.cofre.id
  key_id         = oci_kms_key.mestra.id
  secret_name    = local.segredo_gerado
  description    = "JWT_SECRET, AUDIT_HMAC_KEY, REDIS_PASSWORD e GOVERNANCA_DSA_KEY, gerados pelo próprio servidor na primeira subida (JSON)."
  freeform_tags  = local.etiquetas

  secret_content {
    content_type = "BASE64"
    content      = base64encode("PENDENTE")
  }

  lifecycle {
    ignore_changes = [secret_content]
  }
}

# Identidade da instância: só o servidor deste compartimento.
resource "oci_identity_dynamic_group" "servidor" {
  compartment_id = var.tenancy_ocid
  name           = "${local.nome}-servidor"
  description    = "O servidor da demonstração (identidade da instância)"
  matching_rule  = "ALL {instance.compartment.id = '${local.compartimento}'}"
  freeform_tags  = local.etiquetas
}

# Os discos (boot e dados) são cifrados com a chave mestra deste Vault, e não só com a chave da Oracle: o serviço de
# armazenamento em bloco precisa poder usar esta chave, e só esta.
resource "oci_identity_policy" "discos_com_a_chave_mestra" {
  compartment_id = local.compartimento
  name           = "${local.nome}-discos-com-a-chave-mestra"
  description    = "O armazenamento em bloco cifra os discos da demonstração com a chave mestra do Vault"
  freeform_tags  = local.etiquetas

  statements = [
    "Allow service blockstorage to use keys in compartment id ${local.compartimento} where target.key.id = '${oci_kms_key.mestra.id}'",
  ]
}

# Política nova do IAM leva um tempo para valer em toda a região: sem esta espera, o primeiro Apply pode tentar cifrar
# os discos antes de o armazenamento em bloco ter a permissão e falhar por autorização.
resource "time_sleep" "politica_dos_discos" {
  depends_on      = [oci_identity_policy.discos_com_a_chave_mestra]
  create_duration = "90s"
}

# Menor permissão:
# - ler os segredos deste cofre e atualizar só o dos gerados (a nova versão é cifrada com a chave mestra, por isso o uso
#   da chave, só desta);
# - publicar avisos no tópico. O Notifications não tem variável por tópico, só as gerais: a permissão fica limitada à
#   operação de publicar (request.permission), no compartimento, que só tem o tópico da demonstração. Sem assinar nem
#   mexer em assinaturas.
resource "oci_identity_policy" "servidor" {
  compartment_id = local.compartimento
  name           = "${local.nome}-servidor"
  description    = "O que o servidor da demonstração pode fazer no OCI"
  freeform_tags  = local.etiquetas

  statements = [
    "Allow dynamic-group ${oci_identity_dynamic_group.servidor.name} to read secret-bundles in compartment id ${local.compartimento} where target.vault.id = '${oci_kms_vault.cofre.id}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.servidor.name} to use secrets in compartment id ${local.compartimento} where target.secret.name = '${local.segredo_gerado}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.servidor.name} to use keys in compartment id ${local.compartimento} where target.key.id = '${oci_kms_key.mestra.id}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.servidor.name} to use ons-topics in compartment id ${local.compartimento} where request.permission = 'ONS_TOPIC_PUBLISH'",
  ]
}
