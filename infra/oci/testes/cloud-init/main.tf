# Gera o cloud-init do servidor com valores de exemplo, pela mesma função templatefile do Terraform, para o CI conferir o
# resultado com o esquema oficial do cloud-init e os scripts dele com o shellcheck. Não tem provedor nem recurso.
terraform {
  required_version = ">= 1.5.7, < 2.0.0"
}

output "cloud_init" {
  value = templatefile("${path.module}/../../cloud-init.yaml.tftpl", {
    dominio          = "demo.example.com"
    imagem           = "ghcr.io/example/sovereign-accounting-agent"
    identidade_do_ci = "https://github.com/example/sovereign-accounting-agent/.github/workflows/ci.yml@refs/heads/main"
    regiao           = "us-ashburn-1"
    cofre            = "ocid1.vault.oc1.iad.exemplo"
    segredo_gerado   = "ocid1.vaultsecret.oc1.iad.exemplo"
    topico           = "ocid1.onstopic.oc1.iad.exemplo"
    disco_de_dados   = "/dev/oracleoci/oraclevdb"
    agente           = file("${path.module}/../../servidor/agente.py")
  })
}
