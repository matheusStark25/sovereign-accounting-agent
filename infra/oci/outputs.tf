# O que aparece no fim do Apply: o que falta fazer à mão (o IP no DuckDNS e os segredos) e como entrar pelo Bastion.

output "ip_publico" {
  description = "IP reservado do servidor: no DuckDNS, o domínio aponta para ele (campo current ip)."
  value       = oci_core_public_ip.servidor.ip_address
}

output "endereco" {
  description = "Endereço da demonstração. O Caddy pede o certificado do Let's Encrypt assim que o DNS apontar para o IP."
  value       = "https://${var.dominio}"
}

output "segredos_para_digitar" {
  description = "Segredos do Vault em que você cria uma versão nova pelo console (o conteúdo inicial é PENDENTE)."
  value       = sort(keys(local.segredos_digitados))
}

output "cofre" {
  description = "OCID do Vault da demonstração."
  value       = oci_kms_vault.cofre.id
}

output "bastion" {
  description = "OCID do Bastion. Sessão de encaminhamento de porta para o IP privado do servidor, porta 22."
  value       = oci_bastion_bastion.acesso.id
}

output "ip_privado_do_servidor" {
  description = "Alvo das sessões do Bastion."
  value       = data.oci_core_private_ips.servidor.private_ips[0].ip_address
}
