# Testes da infraestrutura com o provedor da Oracle simulado (terraform test, Terraform 1.7 ou mais novo): nada é criado na
# nuvem e não precisa de credencial. Cada "run" aplica a configuração na memória e confere o que a pilha promete.

# a espera de 90 s pela política dos discos também é simulada (sem ela, cada "run" esperaria de verdade)
mock_provider "time" {}

mock_provider "oci" {
  mock_data "oci_identity_availability_domains" {
    defaults = {
      availability_domains = [
        { id = "ocid1.availabilitydomain.oc1..ad1", name = "Uocm:US-ASHBURN-AD-1", compartment_id = "ocid1.tenancy.oc1..teste" },
        { id = "ocid1.availabilitydomain.oc1..ad2", name = "Uocm:US-ASHBURN-AD-2", compartment_id = "ocid1.tenancy.oc1..teste" },
        { id = "ocid1.availabilitydomain.oc1..ad3", name = "Uocm:US-ASHBURN-AD-3", compartment_id = "ocid1.tenancy.oc1..teste" },
      ]
    }
  }

  mock_data "oci_core_images" {
    defaults = {
      images = [{ id = "ocid1.image.oc1.iad.ubuntu2404arm", display_name = "Canonical-Ubuntu-24.04-aarch64-2026.11.10-0" }]
    }
  }

  mock_data "oci_core_vnic_attachments" {
    defaults = {
      vnic_attachments = [{ vnic_id = "ocid1.vnic.oc1.iad.servidor" }]
    }
  }

  mock_data "oci_core_private_ips" {
    defaults = {
      private_ips = [{ id = "ocid1.privateip.oc1.iad.servidor", ip_address = "10.42.1.10" }]
    }
  }

  mock_resource "oci_bastion_bastion" {
    defaults = {
      private_endpoint_ip_address = "10.42.1.5"
    }
  }

  mock_resource "oci_kms_vault" {
    defaults = {
      management_endpoint = "https://teste-management.kms.us-ashburn-1.oraclecloud.com"
    }
  }
}

variables {
  tenancy_ocid      = "ocid1.tenancy.oc1..teste"
  dominio           = "demo.example.com"
  email_dos_alertas = "alertas@example.com"
  chave_ssh_publica = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHNvdmVyZWlnbi10ZXN0ZS1jaGF2ZS1wdWJsaWNhLWZhbHNh teste"
}

run "servidor_e_o_a1_do_always_free_sem_ip_publico_proprio" {
  assert {
    condition     = oci_core_instance.servidor.shape == "VM.Standard.A1.Flex"
    error_message = "O servidor precisa ser Ampere A1 (o ARM do Always Free)."
  }
  assert {
    condition     = oci_core_instance.servidor.shape_config[0].ocpus == 2 && oci_core_instance.servidor.shape_config[0].memory_in_gbs == 12
    error_message = "O A1 grátis vai até 2 OCPU e 12 GB (limite de 30/11/2026)."
  }
  assert {
    condition     = tonumber(oci_core_instance.servidor.source_details[0].boot_volume_size_in_gbs) == 50 && tonumber(oci_core_volume.dados.size_in_gbs) == 50
    error_message = "Boot e dados somam 100 GB (o Always Free dá 200)."
  }
  assert {
    condition     = oci_core_instance.servidor.create_vnic_details[0].assign_public_ip == "false"
    error_message = "O IP público é o reservado, não um efêmero."
  }
  assert {
    condition     = oci_core_public_ip.servidor.lifetime == "RESERVED" && oci_core_public_ip.servidor.private_ip_id == "ocid1.privateip.oc1.iad.servidor"
    error_message = "O IP reservado precisa ir para o IP privado do servidor."
  }
  assert {
    condition     = oci_core_instance.servidor.instance_options[0].are_legacy_imds_endpoints_disabled == true
    error_message = "Só o serviço de metadados novo (IMDSv2)."
  }
  assert {
    condition     = oci_core_instance.servidor.availability_domain == "Uocm:US-ASHBURN-AD-1" && oci_core_volume.dados.availability_domain == "Uocm:US-ASHBURN-AD-1"
    error_message = "Servidor e disco de dados ficam no data center escolhido."
  }
  assert {
    condition     = anytrue([for p in oci_core_instance.servidor.agent_config[0].plugins_config : p.name == "Compute Instance Monitoring" && p.desired_state == "ENABLED"])
    error_message = "Sem o plugin de monitoramento, o alarme de servidor parado não tem métrica."
  }
  assert {
    condition     = oci_core_volume.dados.kms_key_id == oci_kms_key.mestra.id && oci_core_instance.servidor.source_details[0].kms_key_id == oci_kms_key.mestra.id
    error_message = "Os dois discos são cifrados com a chave mestra do Vault."
  }
  assert {
    condition     = oci_core_instance.servidor.is_pv_encryption_in_transit_enabled == true && oci_core_volume_attachment.dados.is_pv_encryption_in_transit_enabled == true
    error_message = "Boot e dados com criptografia em trânsito (o checkov só olha o campo antigo; este teste confere o atual)."
  }
  assert {
    condition     = oci_identity_policy.discos_com_a_chave_mestra.statements == tolist(["Allow service blockstorage to use keys in compartment id ${oci_identity_compartment.demo.id} where target.key.id = '${oci_kms_key.mestra.id}'"])
    error_message = "O armazenamento em bloco usa só a chave mestra, só neste compartimento."
  }
}

run "da_internet_so_entram_80_e_443_e_o_ssh_so_do_bastion" {
  assert {
    condition = alltrue([
      for r in oci_core_network_security_group_security_rule.entrada_web : r.direction == "INGRESS" && r.source == "0.0.0.0/0"
    ]) && sort([for r in oci_core_network_security_group_security_rule.entrada_web : tostring(r.tcp_options[0].destination_port_range[0].min)]) == tolist(["443", "80"])
    error_message = "Da internet entram só as portas 80 e 443."
  }
  assert {
    condition     = oci_core_network_security_group_security_rule.ssh_do_bastion.source == "10.42.1.5/32"
    error_message = "A porta 22 só aceita o endereço privado do Bastion."
  }
  assert {
    condition = alltrue([
      for r in oci_core_security_list.sub_rede.ingress_security_rules : r.protocol == "1"
    ])
    error_message = "A lista da sub-rede não abre porta TCP nenhuma para a internet (só o ICMP de MTU)."
  }
  assert {
    condition     = length(oci_core_default_security_list.padrao_fechada.ingress_security_rules) == 0 && length(oci_core_default_security_list.padrao_fechada.egress_security_rules) == 0
    error_message = "A lista padrão da VCN (que nasce com o SSH aberto) fica sem regra."
  }
  assert {
    condition     = sort([for r in oci_core_network_security_group_security_rule.saida : tostring(r.tcp_options[0].destination_port_range[0].min)]) == tolist(["443", "587", "80"])
    error_message = "A saída para a internet fica restrita a 80, 443 e 587."
  }
  assert {
    condition     = alltrue([for r in oci_core_network_security_group_security_rule.servicos_locais : r.destination == "169.254.169.254/32"])
    error_message = "DNS e NTP só para o serviço local do OCI."
  }
}

run "custo_zero_cota_orcamento_e_backups_dentro_do_gratis" {
  assert {
    condition = (
      contains(oci_limits_quota.so_o_gratis.statements, "zero compute-core quotas in compartment sovereign-demo") &&
      contains(oci_limits_quota.so_o_gratis.statements, "set compute-core quota standard-a1-core-count to 2 in compartment sovereign-demo where request.ad = 'Uocm:US-ASHBURN-AD-1'") &&
      contains(oci_limits_quota.so_o_gratis.statements, "zero compute-memory quotas in compartment sovereign-demo") &&
      contains(oci_limits_quota.so_o_gratis.statements, "set compute-memory quota standard-a1-memory-count to 12 in compartment sovereign-demo where request.ad = 'Uocm:US-ASHBURN-AD-1'")
    )
    error_message = "A cota zera processador e memória e libera só o A1 grátis, no data center do servidor."
  }
  assert {
    condition     = oci_budget_budget.gasto_zero.amount == 1 && oci_budget_budget.gasto_zero.targets == tolist(["ocid1.tenancy.oc1..teste"])
    error_message = "O orçamento cobre a tenancy inteira, com teto de 1."
  }
  assert {
    condition = (
      oci_budget_alert_rule.primeiro_centavo.type == "ACTUAL" && oci_budget_alert_rule.primeiro_centavo.threshold == 1 &&
      oci_budget_alert_rule.previsao.type == "FORECAST" && oci_budget_alert_rule.previsao.threshold == 100
    )
    error_message = "Avisa no primeiro centavo real e quando a previsão passa do teto."
  }
  assert {
    condition = (
      one(oci_core_volume_backup_policy.diaria.schedules).period == "ONE_DAY" &&
      one(oci_core_volume_backup_policy.diaria.schedules).retention_seconds == 3 * 86400 &&
      oci_core_volume_backup_policy_assignment.dados.asset_id == oci_core_volume.dados.id
    )
    error_message = "Backup diário do disco de dados, guardado 3 dias (no máximo 4 dos 5 grátis)."
  }
  assert {
    condition     = oci_kms_vault.cofre.vault_type == "DEFAULT" && oci_kms_key.mestra.protection_mode == "HSM"
    error_message = "Vault padrão (o privado é pago) e chave em HSM (dentro das 20 versões grátis)."
  }
}

run "segredos_so_no_vault_e_servidor_com_a_menor_permissao" {
  assert {
    condition     = alltrue([for s in oci_vault_secret.digitado : s.secret_content[0].content == base64encode("PENDENTE")]) && oci_vault_secret.gerado.secret_content[0].content == base64encode("PENDENTE")
    error_message = "O Terraform só cria os segredos com PENDENTE: o conteúdo de verdade entra pelo console ou pelo servidor."
  }
  assert {
    condition     = sort(keys(oci_vault_secret.digitado)) == tolist(["admin-senha", "grafana-senha", "groq-api-key", "smtp-senha", "smtp-usuario"])
    error_message = "Os segredos digitados são os cinco esperados."
  }
  assert {
    condition = length(oci_identity_policy.servidor.statements) == 4 && alltrue([
      for s in oci_identity_policy.servidor.statements : length(regexall(" where (target\\.(vault|secret|key)\\.|request\\.permission = 'ONS_TOPIC_PUBLISH')", s)) == 1 && length(regexall("(?i) manage ", s)) == 0
    ])
    error_message = "Cada permissão do servidor é limitada a um cofre, um segredo, uma chave ou só a publicar no tópico, e nenhuma é 'manage'."
  }
  assert {
    condition     = contains(oci_identity_policy.servidor.statements, "Allow dynamic-group ${oci_identity_dynamic_group.servidor.name} to use ons-topics in compartment id ${oci_identity_compartment.demo.id} where request.permission = 'ONS_TOPIC_PUBLISH'")
    error_message = "O servidor publica avisos no tópico e mais nada no Notifications."
  }
  assert {
    condition     = oci_identity_dynamic_group.servidor.matching_rule == "ALL {instance.compartment.id = '${oci_identity_compartment.demo.id}'}"
    error_message = "A identidade da instância vale só para o compartimento da demonstração."
  }
  assert {
    condition     = oci_bastion_bastion.acesso.max_session_ttl_in_seconds == 10800 && oci_bastion_bastion.acesso.target_subnet_id == oci_core_subnet.publica.id
    error_message = "Bastion com sessão de no máximo 3 horas, na sub-rede do servidor."
  }
}

run "alertas_por_email_fora_e_dentro_do_servidor" {
  assert {
    condition     = oci_ons_subscription.email.protocol == "EMAIL" && oci_ons_subscription.email.endpoint == "alertas@example.com"
    error_message = "Os alarmes da Oracle vão para o e-mail informado."
  }
  assert {
    condition     = strcontains(oci_monitoring_alarm.servidor_parado.query, ".absent()") && oci_monitoring_alarm.servidor_parado.severity == "CRITICAL"
    error_message = "Servidor que para de mandar métrica dispara alarme crítico."
  }
  assert {
    condition     = strcontains(oci_monitoring_alarm.memoria_perto_da_ociosidade.query, "MemoryUtilization[1d]") && strcontains(oci_monitoring_alarm.memoria_perto_da_ociosidade.query, ".mean() < 21")
    error_message = "A memória avisa perto da regra de ociosidade (20% em 7 dias): média diária abaixo de 21%, sem tocar todo dia."
  }
  assert {
    condition     = oci_email_sender.alertas.email_address == "alertas@demo.example.com" && oci_email_email_domain.dominio.name == "demo.example.com"
    error_message = "O remetente dos alertas é do domínio da demonstração."
  }
  assert {
    condition     = output.registros_de_dns.a.valor == oci_core_public_ip.servidor.ip_address && output.registros_de_dns.caa.valor == "0 issue \"letsencrypt.org\""
    error_message = "A saída lista os registros de DNS a criar (A e CAA só para o Let's Encrypt)."
  }
  assert {
    condition     = output.registros_de_dns.spf.valor == "v=spf1 include:rp.oracleemaildelivery.com ~all"
    error_message = "Em Ashburn (Américas), o SPF é o rp.oracleemaildelivery.com da tabela da Oracle."
  }
  assert {
    condition     = output.registros_de_dns.dmarc.nome == "_dmarc.demo.example.com" && output.registros_de_dns.dmarc.valor == "v=DMARC1; p=none"
    error_message = "A saída traz o DMARC, começando só por observar."
  }
  assert {
    condition     = time_sleep.politica_dos_discos.create_duration == "90s"
    error_message = "Os discos cifrados esperam a política do armazenamento em bloco propagar."
  }
}

run "spf_da_europa" {
  variables {
    region = "eu-frankfurt-1"
  }

  assert {
    condition     = output.registros_de_dns.spf.valor == "v=spf1 include:eu.rp.oracleemaildelivery.com ~all"
    error_message = "Na Europa, o SPF é o eu.rp."
  }
}

run "spf_da_asia_pacifico" {
  variables {
    region = "ap-tokyo-1"
  }

  assert {
    condition     = output.registros_de_dns.spf.valor == "v=spf1 include:ap.rp.oracleemaildelivery.com ~all"
    error_message = "Na Ásia/Pacífico, o SPF é o ap.rp."
  }
}

run "spf_de_regiao_fora_da_tabela" {
  variables {
    region = "me-dubai-1"
  }

  assert {
    condition     = output.registros_de_dns.spf.valor == "v=spf1 include:rp.oracleemaildelivery.com include:ap.rp.oracleemaildelivery.com include:eu.rp.oracleemaildelivery.com ~all"
    error_message = "Fora das três regiões da tabela, vale o registro de todas as regiões comerciais."
  }
}

run "outro_data_center_quando_faltar_vaga" {
  variables {
    dominio_de_disponibilidade = 3
  }

  assert {
    condition     = oci_core_instance.servidor.availability_domain == "Uocm:US-ASHBURN-AD-3" && strcontains(oci_limits_quota.so_o_gratis.statements[1], "Uocm:US-ASHBURN-AD-3")
    error_message = "Trocar o data center leva junto o servidor, o disco e a cota."
  }
}

run "entradas_invalidas_sao_recusadas" {
  command = plan

  variables {
    dominio                    = "https://Exemplo.dev/"
    email_dos_alertas          = "sem-arroba"
    chave_ssh_publica          = "ssh-rsa AAAAB3NzaC1yc2E teste"
    dominio_de_disponibilidade = 4
    orcamento_mensal           = 0
    bastion_origens            = ["meu-ip"]
    imagem                     = "docker.io/qualquer/imagem:latest"
    identidade_do_ci           = "https://github.com/x/y/.github/workflows/ci.yml@refs/heads/outra"
  }

  expect_failures = [
    var.dominio,
    var.email_dos_alertas,
    var.chave_ssh_publica,
    var.dominio_de_disponibilidade,
    var.orcamento_mensal,
    var.bastion_origens,
    var.imagem,
    var.identidade_do_ci,
  ]
}
