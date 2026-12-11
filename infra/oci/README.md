# Infraestrutura da demonstração (Oracle Cloud, Always Free)

Terraform que sobe a demonstração pública do Sovereign Accounting Agent na Oracle Cloud, **só com recursos Always Free**
(limites conferidos em 30/11/2026). Nenhuma credencial da nuvem fica no repositório nem no GitHub. O plano roda no
Resource Manager da própria Oracle, que guarda o estado e autentica quem roda.

## O que é criado

| Recurso | Para quê | Limite grátis |
|---|---|---|
| Compartimento `sovereign-demo` com cota | só o A1 de 2 OCPU e 12 GB pode existir nele, num único data center | — |
| VCN, sub-rede pública e grupo de segurança | da internet entram só 80 e 443; a porta 22 só aceita o IP privado do Bastion; a saída fica em 80 e 443 | 2 VCNs |
| Servidor Ampere A1 (ARM64), Ubuntu 24.04 | 2 OCPU, 12 GB, IP público reservado, só IMDSv2, disco cifrado com a chave do Vault | 2 OCPU e 12 GB |
| Disco de dados de 50 GB | imagens e volumes do Docker; backup diário guardado por 3 dias | 200 GB e 5 backups |
| Vault com chave mestra em HSM | segredos da aplicação; os discos são cifrados com a mesma chave | 150 segredos e 20 versões de chave |
| Bastion | sessões de até 3 h, depois do login na Oracle, para o SSH e os túneis do Grafana | grátis |
| Orçamento | e-mail no primeiro centavo de gasto real e quando a previsão do mês passar do teto | grátis |
| Notifications e alarmes | e-mail se o servidor parar de mandar métricas, se a memória ficar perto da regra de ociosidade e para os alertas da aplicação | 1.000 e-mails/mês |

O domínio é um subdomínio grátis do [DuckDNS](https://www.duckdns.org) (por exemplo `sovereign-demo.duckdns.org`), que
aponta para o IP reservado. O DuckDNS só tem registros A, AAAA e TXT: por isso não há e-mail com remetente próprio nem
registro CAA, e os alertas saem pelo Notifications.

Os alertas da aplicação (o Alertmanager da pilha) chegam ao mesmo tópico pelo agente do servidor (`agente.py alertas`, a
cada minuto): ele pergunta ao Alertmanager, que escuta só em `127.0.0.1`, e publica pela identidade da instância, com a
permissão só de publicar. Nada novo escuta porta no servidor, um silêncio criado no Alertmanager vale para o e-mail, e o
repasse para em 30 e-mails por dia, para não gastar a cota do mês com um alerta oscilando.

Os segredos nascem com o conteúdo `PENDENTE`. O Terraform nunca os sobrescreve (`ignore_changes`):
- a senha do administrador e a chave da Groq (opcional) você digita no console do Vault;
- os aleatórios (JWT, HMAC da auditoria, senha do Redis, par ML-DSA e a senha do Grafana) o próprio servidor gera na
  primeira subida e grava no segredo `app-segredos-gerados`. Um campo novo é gerado também num servidor que já está no
  ar, sem trocar os que já existem.

O estado do Terraform, guardado pelo Resource Manager, não tem segredo nenhum: só o `PENDENTE` e o e-mail dos alertas.
O e-mail não é segredo, e aparece na assinatura do Notifications e no orçamento.

## Firewall do servidor

- **O firewall da imagem fica como está.** A imagem da Oracle vem com regras que só deixam entrar o SSH e terminam o
  `FORWARD` com `REJECT`; o cloud-init não as altera.
- **80 e 443 pelo Docker.** As portas chegam ao Caddy como porta publicada do Docker (DNAT e `FORWARD`). O Docker põe as
  regras dele antes do `REJECT` da imagem, e nada do servidor escuta no `INPUT` além do SSH.
- **Metadados fora do alcance dos contêineres.** Sem isso, um contêiner invadido pegaria a identidade da instância e
  leria os segredos do Vault. A cadeia `DOCKER-USER` recusa a saída deles para `169.254.0.0/16`, menos o DNS. A regra
  é gravada no `rules.v4` antes de o Docker existir.
- **Segredos lidos pelo próprio servidor.** O `oci-cli` roda com `--network host`, nunca de dentro da pilha.
- **Prova no CI.** O `testes/firewall.sh` monta regras equivalentes às da imagem num runner, com os metadados e um
  cliente da internet em redes à parte, e confere quatro coisas:
  - a porta publicada chega de fora;
  - uma porta do servidor não chega;
  - um contêiner não alcança os metadados, e o servidor alcança;
  - a saída dos contêineres para a internet continua.
- **Prova no servidor.** O mesmo vale na primeira subida: o `sovereign-preparar` para se a regra não estiver no lugar
  depois que o Docker sobe.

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
   - Preencha `dominio` (o subdomínio do DuckDNS), `email_dos_alertas` e `chave_ssh_publica` (o conteúdo do
     `sovereign-oci.pub`).
4. **Plan**: baixe o log do plano e mande para a revisão. O **Apply** só roda depois do OK.
   - Ele espera 90 s depois de criar a política dos discos (`time_sleep`), porque política nova do IAM demora a valer.
   - Se mesmo assim a criação de um disco falhar por autorização, rode o Apply de novo.
5. **Depois do Apply**, nesta ordem:
   - no DuckDNS, ponha no subdomínio o IP da saída `ip_publico` (campo *current ip*, botão *update ip*);
   - confirme o e-mail que o Notifications manda (sem o clique, nenhum alerta chega);
   - nos segredos digitados (`admin-senha` e, se quiser a IA, `groq-api-key`), crie uma versão nova pelo console:
     *Vault → sovereign-cofre → Secrets → nome → Create Secret Version*.
     Use uma chave da Groq nova, só para a demonstração.
6. **Imagem pública no GitHub**, uma vez só, depois do primeiro push na `main` com o CI verde: o job `publicar` cria o
   pacote `sovereign-accounting-agent` no GitHub Container Registry. Em *GitHub → Packages → sovereign-accounting-agent →
   Package settings → Change visibility*, deixe-o público. O servidor puxa a imagem sem credencial nenhuma; o que garante
   a origem é a assinatura, conferida pelo próprio servidor (só o workflow do CI na `main` pode ter assinado).
7. **Vigia externo**: em *GitHub → Settings → Secrets and variables → Actions → Variables*, crie `URL_DA_DEMO` com
   `https://<seu-subdomínio>.duckdns.org`. O `vigia.yml` passa a conferir o `/health` e o certificado a cada 15 minutos.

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

O Grafana, o Prometheus e o Alertmanager escutam só em 127.0.0.1 no servidor e nunca ficam na internet. O usuário do
Grafana é `admin`, e a senha, gerada pelo servidor, você lê nele mesmo, sem ela passar por mais ninguém:
`sudo grep GRAFANA_ADMIN_PASSWORD /run/sovereign/segredos.env`.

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
Depois, roda o script de firewall dele no `testes/firewall.sh`. O Terraform e o tflint que o CI baixa são conferidos:
- o Terraform pela assinatura da HashiCorp (chave `C874 011F 0AB4 0511 0D02 1055 3436 5D94 72D7 468F`) e pelo SHA-256;
- o tflint pelo SHA-256 fixado no workflow.
