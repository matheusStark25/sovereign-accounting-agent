# Entradas da pilha. O Resource Manager preenche tenancy_ocid e region sozinho; o resto aparece no formulário dele. Nenhuma
# delas é segredo: senhas e chaves entram direto no Vault, pelo console, e nunca passam por aqui.

variable "tenancy_ocid" {
  description = "OCID da tenancy. O Resource Manager preenche."
  type        = string

  validation {
    condition     = can(regex("^ocid1\\.tenancy\\.", var.tenancy_ocid))
    error_message = "tenancy_ocid precisa ser o OCID de uma tenancy (ocid1.tenancy....)."
  }
}

variable "region" {
  description = "Região principal (home region) da conta: o servidor grátis só pode ficar nela."
  type        = string
  default     = "us-ashburn-1"
}

variable "dominio" {
  description = "Domínio público da demonstração, por exemplo sovereign-demo.duckdns.org (o certificado HTTPS sai para ele)."
  type        = string

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$", var.dominio))
    error_message = "Use só o nome do domínio, em minúsculas, sem https:// e sem barra no fim."
  }
}

variable "email_dos_alertas" {
  description = "E-mail que recebe os alertas (servidor parado, memória perto da regra de ociosidade, gasto e os alertas da aplicação). Fica só na pilha, nunca no repositório."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", var.email_dos_alertas))
    error_message = "E-mail inválido."
  }
}

variable "chave_ssh_publica" {
  description = "Chave pública SSH de quem administra (ssh-keygen -t ed25519). A privada fica só no seu computador; o acesso é pelo Bastion, nunca pela internet."
  type        = string

  validation {
    condition     = can(regex("^(ssh-ed25519|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/]+={0,3}( [^\\n]*)?$", trimspace(var.chave_ssh_publica)))
    error_message = "Use uma chave pública ed25519 ou ECDSA, numa linha só."
  }
}

variable "dominio_de_disponibilidade" {
  description = "Data center da região (1, 2 ou 3 em Ashburn). Se a criação do servidor der 'Out of host capacity', troque o número e aplique de novo."
  type        = number
  default     = 1

  validation {
    condition     = contains([1, 2, 3], var.dominio_de_disponibilidade)
    error_message = "Use 1, 2 ou 3."
  }
}

variable "bastion_origens" {
  description = "Faixas de IP que podem abrir sessão no Bastion. A sessão ainda exige login na Oracle e a chave SSH; troque pelo seu IP (x.x.x.x/32) para fechar mais."
  type        = list(string)
  default     = ["0.0.0.0/0"]

  validation {
    condition     = length(var.bastion_origens) > 0 && alltrue([for c in var.bastion_origens : can(cidrhost(c, 0))])
    error_message = "Cada origem precisa ser uma faixa CIDR, por exemplo 177.10.20.30/32."
  }
}

variable "orcamento_mensal" {
  description = "Teto do orçamento, na moeda da conta. O alarme avisa no primeiro centavo de gasto real (1% do teto) e se a previsão do mês passar do teto."
  type        = number
  default     = 1

  validation {
    condition     = var.orcamento_mensal >= 1 && var.orcamento_mensal <= 10
    error_message = "Use um teto entre 1 e 10: a demonstração foi feita para custar zero."
  }
}

variable "imagem" {
  description = "Repositório da imagem assinada no GitHub Container Registry (o servidor só roda o que o CI assinou)."
  type        = string
  default     = "ghcr.io/matheusstark25/sovereign-accounting-agent"

  validation {
    condition     = can(regex("^ghcr\\.io/[a-z0-9-]+/[a-z0-9._-]+$", var.imagem))
    error_message = "A imagem precisa vir do ghcr.io, sem tag nem digest (o servidor escolhe o digest assinado)."
  }
}

variable "identidade_do_ci" {
  description = "Quem pode assinar a imagem: o workflow do CI na branch main. O servidor recusa imagem assinada por qualquer outra identidade."
  type        = string
  default     = "https://github.com/matheusStark25/sovereign-accounting-agent/.github/workflows/ci.yml@refs/heads/main"

  validation {
    condition     = can(regex("^https://github\\.com/[^/]+/[^/]+/\\.github/workflows/[^@]+@refs/heads/main$", var.identidade_do_ci))
    error_message = "Use a identidade do workflow na branch main (https://github.com/<dono>/<repo>/.github/workflows/<arquivo>@refs/heads/main)."
  }
}
