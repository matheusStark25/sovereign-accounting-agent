# Custo zero com duas travas:
# - preventiva: a cota do compartimento (main.tf) só deixa existir o A1 do Always Free;
# - detectiva: este orçamento cobre a tenancy inteira e manda e-mail no primeiro centavo de gasto real (1% do teto) e
#   quando a previsão do mês passar do teto. Orçamento não bloqueia gasto, só avisa: por isso a cota existe.

resource "oci_budget_budget" "gasto_zero" {
  compartment_id         = var.tenancy_ocid
  display_name           = "${local.nome}-gasto-zero"
  description            = "Avisa qualquer gasto na tenancy: a demonstração só usa Always Free"
  amount                 = var.orcamento_mensal
  reset_period           = "MONTHLY"
  processing_period_type = "MONTH"
  target_type            = "COMPARTMENT"
  targets                = [var.tenancy_ocid]
  freeform_tags          = local.etiquetas
}

resource "oci_budget_alert_rule" "primeiro_centavo" {
  budget_id      = oci_budget_budget.gasto_zero.id
  display_name   = "gasto-real"
  description    = "Qualquer gasto real no mês"
  type           = "ACTUAL"
  threshold_type = "PERCENTAGE"
  threshold      = 1
  recipients     = var.email_dos_alertas
  message        = "A conta da Oracle teve gasto real. A demonstração só deveria usar Always Free: veja Custos e Cobrança no console."
}

resource "oci_budget_alert_rule" "previsao" {
  budget_id      = oci_budget_budget.gasto_zero.id
  display_name   = "previsao-acima-do-teto"
  description    = "A previsão do mês passa do teto"
  type           = "FORECAST"
  threshold_type = "PERCENTAGE"
  threshold      = 100
  recipients     = var.email_dos_alertas
  message        = "A previsão de gasto do mês passou do teto do orçamento da demonstração."
}
