# Infraestrutura da demonstração (Oracle Cloud, Always Free)

Terraform que sobe a demonstração pública do Sovereign Accounting Agent na Oracle Cloud, **só com recursos Always Free**
(limites conferidos em 30/11/2026). Nenhuma credencial da nuvem fica no repositório nem no GitHub. O plano roda no
Resource Manager da própria Oracle, que guarda o estado e autentica quem roda.

## O que é criado

| Recurso | Para quê | Limite grátis |
|---|---|---|
| Compartimento `sovereign-demo` com cota | só o A1 de 2 OCPU e 12 GB pode existir nele, num único data center | — |
| VCN, sub-rede pública e grupo de segurança | da internet entram só 80 e 443; a porta 22 só aceita o IP privado do Bastion; a saída fica em 80, 443 e 587 | 2 VCNs |
| Servidor Ampere A1 (ARM64), Ubuntu 24.04 | 2 OCPU, 12 GB, IP público reservado, só IMDSv2, disco cifrado com a chave do Vault | 2 OCPU e 12 GB |
| Disco de dados de 50 GB | imagens e volumes do Docker; backup diário guardado por 3 dias | 200 GB e 5 backups |
| Vault com chave mestra em HSM | segredos da aplicação; os discos são cifrados com a mesma chave | 150 segredos e 20 versões de chave |
| Bastion | sessões de até 3 h, depois do login na Oracle, para o SSH e os túneis do Grafana | grátis |
| Orçamento | e-mail no primeiro centavo de gasto real e quando a previsão do mês passar do teto | grátis |
| Notifications e alarmes | e-mail se o servidor parar de mandar métricas e se a memória ficar perto da regra de ociosidade | 1.000 e-mails/mês |
| Email Delivery | remetente `alertas@<domínio>` com DKIM, para os alertas do Alertmanager | 3.000 e-mails/mês |

Os segredos nascem com o conteúdo `PENDENTE`. O Terraform nunca os sobrescreve (`ignore_changes`):
- a senha do administrador, a do Grafana, a chave da Groq e o usuário e a senha SMTP você digita no console do Vault;
- os aleatórios da aplicação (JWT, HMAC da auditoria, senha do Redis e o par ML-DSA) o próprio servidor gera na
  primeira subida.

## Como aplicar

1. **Chave SSH** (no seu computador; a privada nunca sai dele):
   ```powershell
   ssh-keygen -t ed25519 -f $HOME\.ssh\sovereign-oci -C sovereign-oci
   ```
2. **Pacote da pilha** (da raiz do repositório, já com o commit):
   ```powershell
   git archive --format=zip -o sovereign-infra.zip HEAD:infra/oci
   ```
3. **Criar a pilha** no console: *Developer Services → Resource Manager → Stacks → Create stack*.
   - Escolha *My configuration*, envie o `sovereign-infra.zip` e use o Terraform 1.5.x.
   - Preencha `dominio`, `email_dos_alertas` e `chave_ssh_publica` (o conteúdo do `sovereign-oci.pub`).
4. **Plan**: baixe o log do plano e mande para a revisão. O **Apply** só roda depois do OK.
5. **Depois do Apply**, nesta ordem:
   - crie no DNS do domínio os registros da saída `registros_de_dns`: A, CAA, SPF e DKIM;
   - confirme o e-mail que o Notifications manda (sem o clique, o alarme não chega);
   - gere a credencial SMTP em *Identity → My profile → SMTP credentials* e guarde o usuário e a senha nos segredos
     `smtp-usuario` e `smtp-senha`;
   - nos outros segredos digitados (`admin-senha`, `grafana-senha`, `groq-api-key`), crie uma versão nova pelo console:
     *Vault → sovereign-cofre → Secrets → nome → Create Secret Version*.
     Use uma chave da Groq nova, só para a demonstração.

**Out of host capacity**: falta vaga de A1 naquele data center. Troque `dominio_de_disponibilidade` (1, 2 ou 3) e aplique
de novo. A cota vai junto.

## Acesso de administração (sem SSH na internet)

1. *Identity & Security → Bastion → sovereignbastion → Create session*.
   - Escolha *Port forwarding*, para o IP da saída `ip_privado_do_servidor`, porta 22, com a chave `sovereign-oci.pub`.
2. Rode o comando que o console mostra, trocando `<localPort>` por 2222.
3. Em outro terminal, entre no servidor e abra os túneis do Grafana (3000), do Prometheus (9090) e do Alertmanager (9093):
   ```powershell
   ssh -i $HOME\.ssh\sovereign-oci -p 2222 -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 ubuntu@localhost
   ```

O Grafana, o Prometheus e o Alertmanager escutam só em 127.0.0.1 no servidor e nunca ficam na internet.

## Custo zero

Duas travas:
- a cota do compartimento impede criar processador ou memória além do A1 grátis, inclusive pelo console;
- o orçamento cobre a tenancy inteira e avisa no primeiro centavo.

Não converta a conta para Pay As You Go sem necessidade: numa conta só grátis, a Oracle não tem como cobrar.

## Testes (rodam no CI, sem credencial)

```bash
terraform fmt -check -recursive && terraform init -backend=false && terraform validate   # Terraform 1.5.7 (o do Resource Manager)
terraform test -test-directory=testes                                                    # provedor simulado (Terraform 1.7+)
tflint --init && tflint
checkov -d . --framework terraform
```

O `testes/infra.tftest.hcl` aplica a configuração com o provedor da Oracle simulado e confere:
- o tamanho do A1 e dos discos;
- as portas abertas;
- a cota e o orçamento;
- os backups, os segredos e as permissões do servidor;
- os alarmes e as entradas inválidas recusadas.

O CI também gera o cloud-init (`testes/cloud-init`) e o confere com o esquema oficial do cloud-init e com o shellcheck.
