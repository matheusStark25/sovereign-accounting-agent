# Alertas por e-mail, todos pelo mesmo tópico do Notifications (1.000 e-mails/mês grátis), em duas camadas que não
# dependem uma da outra:
# - fora do servidor (este arquivo): o Monitoring da Oracle avisa se o servidor parar de mandar métricas (desligado,
#   travado ou recuperado pela Oracle) e se a memória chegar perto da regra de ociosidade do Always Free (a Oracle pode
#   recuperar um A1 que passe 7 dias com CPU, rede e memória abaixo de 20%);
# - dentro do servidor: o agente (servidor/agente.py), pela identidade da instância, publica os avisos da implantação e
#   repassa os alertas do Alertmanager (API fora, erros, busca falhando, auditoria), no máximo 30 por dia.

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
