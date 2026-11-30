# tflint com as regras da linguagem que vêm junto com ele (sem plugin baixado): versão e provedores fixados, variáveis
# tipadas e documentadas, nada declarado sem uso, nomes em snake_case.
config {
  call_module_type = "none"
}

plugin "terraform" {
  enabled = true
  preset  = "all"
}
