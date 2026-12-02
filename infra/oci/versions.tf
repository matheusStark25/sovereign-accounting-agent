# O Resource Manager da Oracle (o Terraform gerenciado, grátis, que guarda o estado e trava aplicações simultâneas) roda o
# Terraform 1.5.x: a configuração não usa nada mais novo que isso. O CI valida com o 1.5.7 e roda os testes
# (testes/*.tftest.hcl, com o provedor simulado) com uma versão nova.
terraform {
  required_version = ">= 1.5.7, < 2.0.0"

  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "= 9.13.0"
    }
    # só para esperar a política dos discos propagar (segredos.tf)
    time = {
      source  = "hashicorp/time"
      version = "= 0.14.2"
    }
  }
}

# Sem credencial aqui: no Resource Manager (e no Cloud Shell) a Oracle autentica quem roda o plano. Nenhuma chave da
# nuvem vai para o repositório nem para o GitHub.
provider "oci" {
  region = var.region
}
