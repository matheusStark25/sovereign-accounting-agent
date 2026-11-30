# Sovereign Accounting Agent na Oracle Cloud, só com recursos Always Free.
#
# Limites do Always Free conferidos em 30/11/2026 em https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm:
# - Ampere A1: 1.500 OCPU-hora e 9.000 GB-hora por mês para todas as tenancies, o que dá 2 OCPU e 12 GB (o limite caiu
#   pela metade em junho de 2026). Um mês de 31 dias usa 1.488 OCPU-hora e 8.928 GB-hora: cabe.
# - Disco: 200 GB somando boot e blocos, e 5 backups de volume no total, tudo na região principal.
# - Vault: chaves por software grátis, 20 versões de chave em HSM e 150 segredos. Bastion: grátis.
# - Notificações: 1.000 e-mails por mês. Monitoramento: 500 milhões de pontos.
# Se passar dos limites do A1 durante o teste grátis, a Oracle desliga e depois apaga todos os servidores A1 (FAQ do Free
# Tier). Por isso o tamanho é fixo aqui e uma cota impede criar mais no compartimento, inclusive pelo console.

locals {
  nome = "sovereign"

  ocpus             = 2
  memoria_gb        = 12
  disco_de_boot_gb  = 50
  disco_de_dados_gb = 50
  limite_de_disco   = 200
  # backups diários guardados por 3 dias: no máximo 4 ao mesmo tempo (3 e o do dia, antes de o mais antigo expirar)
  dias_de_backup = 3
  limite_backups = 5

  dominio_de_disponibilidade = data.oci_identity_availability_domains.todos.availability_domains[var.dominio_de_disponibilidade - 1].name
  compartimento              = oci_identity_compartment.demo.id

  etiquetas = {
    projeto = "sovereign-accounting-agent"
    custo   = "always-free"
  }
}

data "oci_identity_availability_domains" "todos" {
  compartment_id = var.tenancy_ocid
}

resource "oci_identity_compartment" "demo" {
  compartment_id = var.tenancy_ocid
  name           = "${local.nome}-demo"
  description    = "Sovereign Accounting Agent: demonstração pública, só com recursos Always Free"
  enable_delete  = true
  freeform_tags  = local.etiquetas
}

# Cota do compartimento: zera todo processador e toda memória e libera só o A1 de 2 OCPU e 12 GB, e só no data center
# escolhido (cota de data center vale para cada um em separado, por isso a condição). Numa conta paga, é isso que impede
# um servidor maior de ser criado por engano; o orçamento (custos.tf) só avisa.
resource "oci_limits_quota" "so_o_gratis" {
  compartment_id = var.tenancy_ocid
  name           = "${local.nome}-so-o-gratis"
  description    = "Só o Ampere A1 do Always Free (2 OCPU, 12 GB) no compartimento da demonstração"
  freeform_tags  = local.etiquetas

  statements = [
    "zero compute-core quotas in compartment ${oci_identity_compartment.demo.name}",
    "set compute-core quota standard-a1-core-count to ${local.ocpus} in compartment ${oci_identity_compartment.demo.name} where request.ad = '${local.dominio_de_disponibilidade}'",
    "zero compute-memory quotas in compartment ${oci_identity_compartment.demo.name}",
    "set compute-memory quota standard-a1-memory-count to ${local.memoria_gb} in compartment ${oci_identity_compartment.demo.name} where request.ad = '${local.dominio_de_disponibilidade}'",
  ]
}
