# O que aparece no fim do Apply: o que falta fazer à mão (DNS e segredos) e como entrar pelo Bastion.

output "ip_publico" {
  description = "IP reservado do servidor: o registro A do domínio aponta para ele."
  value       = oci_core_public_ip.servidor.ip_address
}

output "registros_de_dns" {
  description = "Registros para criar no DNS do domínio (no painel da Name.com, por exemplo)."
  value = {
    a    = { nome = var.dominio, tipo = "A", valor = oci_core_public_ip.servidor.ip_address }
    caa  = { nome = var.dominio, tipo = "CAA", valor = "0 issue \"letsencrypt.org\"" }
    spf  = { nome = var.dominio, tipo = "TXT", valor = "v=spf1 include:rp.oracleemaildelivery.com ~all" }
    dkim = { nome = oci_email_dkim.alertas.dns_subdomain_name, tipo = "CNAME", valor = oci_email_dkim.alertas.cname_record_value }
  }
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

output "smtp" {
  description = "Servidor SMTP do Email Delivery na região (porta 587, STARTTLS)."
  value       = "smtp.email.${var.region}.oci.oraclecloud.com"
}
