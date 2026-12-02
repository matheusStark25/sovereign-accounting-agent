# Alertas por e-mail, em duas camadas que não dependem uma da outra:
# - fora do servidor (este arquivo): o Monitoring da Oracle avisa se o servidor parar de mandar métricas (desligado,
#   travado ou recuperado pela Oracle) e se a memória chegar perto da regra de ociosidade do Always Free (a Oracle pode
#   recuperar um A1 que passe 7 dias com CPU, rede e memória abaixo de 20%). Vai pelo Notifications (1.000 e-mails/mês);
# - dentro do servidor: o Alertmanager manda os alertas da aplicação (API fora, erros, busca falhando, auditoria) pelo
#   Email Delivery (3.000 e-mails/mês), com o remetente alertas@<domínio> assinado por DKIM.

resource "oci_ons_notification_topic" "alertas" {
  compartment_id = local.compartimento
  name           = "${local.nome}-alertas"
  description    = "Alertas da demonstração do Sovereign Accounting Agent"
  freeform_tags  = local.etiquetas
}

# A Oracle manda um e-mail de confirmação: o aviso só começa a chegar depois do clique no link.
resource "oci_ons_subscription" "email" {
  compartment_id = local.compartimento
  topic_id       = oci_ons_notification_topic.alertas.id
  protocol       = "EMAIL"
  endpoint       = var.email_dos_alertas
  freeform_tags  = local.etiquetas
}

resource "oci_monitoring_alarm" "servidor_parado" {
  compartment_id               = local.compartimento
  metric_compartment_id        = local.compartimento
  display_name                 = "${local.nome}-servidor-parou-de-reportar"
  namespace                    = "oci_computeagent"
  query                        = "CpuUtilization[1m]{resourceId = \"${oci_core_instance.servidor.id}\"}.absent()"
  severity                     = "CRITICAL"
  pending_duration             = "PT5M"
  repeat_notification_duration = "PT4H"
  destinations                 = [oci_ons_notification_topic.alertas.id]
  is_enabled                   = true
  message_format               = "ONS_OPTIMIZED"
  body                         = "O servidor da demonstração parou de mandar métricas há 5 minutos (desligado, travado ou recuperado pela Oracle). Veja a instância no console."
  freeform_tags                = local.etiquetas
}

# Perto da regra (20% durante 7 dias), e não acima dela: um alarme que toca todo dia vira ruído e esconde o que importa.
# O limiar é revisto depois de medir a memória real da pilha no A1.
resource "oci_monitoring_alarm" "memoria_perto_da_ociosidade" {
  compartment_id               = local.compartimento
  metric_compartment_id        = local.compartimento
  display_name                 = "${local.nome}-memoria-perto-da-regra-de-ociosidade"
  namespace                    = "oci_computeagent"
  query                        = "MemoryUtilization[1d]{resourceId = \"${oci_core_instance.servidor.id}\"}.mean() < 21"
  severity                     = "WARNING"
  pending_duration             = "PT1H"
  repeat_notification_duration = "P1D"
  destinations                 = [oci_ons_notification_topic.alertas.id]
  is_enabled                   = true
  message_format               = "ONS_OPTIMIZED"
  body                         = "A memória média do servidor no último dia ficou abaixo de 21%. A Oracle pode recuperar um A1 que passe 7 dias com CPU (percentil 95), rede e memória abaixo de 20%: confira se a pilha está no ar."
  freeform_tags                = local.etiquetas
}

# Remetente dos alertas do Alertmanager. O domínio e a assinatura DKIM precisam dos registros de DNS que saem em
# "registros_de_dns" (outputs.tf); sem eles o e-mail tende a cair no spam.
resource "oci_email_email_domain" "dominio" {
  compartment_id = local.compartimento
  name           = var.dominio
  description    = "Domínio da demonstração (remetente dos alertas)"
  freeform_tags  = local.etiquetas
}

resource "oci_email_dkim" "alertas" {
  email_domain_id = oci_email_email_domain.dominio.id
  name            = "${local.nome}-${replace(var.region, "-", "")}-202612"
  description     = "Assinatura DKIM dos alertas"
  freeform_tags   = local.etiquetas
}

resource "oci_email_sender" "alertas" {
  compartment_id = local.compartimento
  email_address  = "alertas@${var.dominio}"
  freeform_tags  = local.etiquetas
}

# Para quem vai o e-mail dos alertas da aplicação: o servidor lê daqui (não vai no cloud-init nem no repositório).
resource "oci_vault_secret" "destino_dos_alertas" {
  compartment_id = local.compartimento
  vault_id       = oci_kms_vault.cofre.id
  key_id         = oci_kms_key.mestra.id
  secret_name    = "alertas-email"
  description    = "E-mail que recebe os alertas do Alertmanager"
  freeform_tags  = local.etiquetas

  secret_content {
    content_type = "BASE64"
    content      = base64encode(var.email_dos_alertas)
  }
}
