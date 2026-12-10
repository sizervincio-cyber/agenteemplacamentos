# Segurança do MCP 3.0: relatório e red team

Escopo: servidor `mcp_emplacamentos` (OAuth, ferramentas, política de campos) e o portal na parte de mascaramento compartilhada (`portal/seguranca.py`, `portal/dados.py`).

## 1. Modelo de acesso

- Uma credencial (a senha do portal), vários clientes OAuth. Cada conta do ChatGPT ou Claude registra o próprio cliente (DCR), recebe códigos e tokens próprios e pode ser revogada sozinha.
- OAuth 2.1 com PKCE S256 obrigatório, código de 5 min de uso único, access token de 1 h, refresh de 30 dias com rotação estrita, token amarrado ao recurso `/mcp`.
- Códigos e tokens guardados só como hash em `/estado/oauth.db` (volume próprio do MCP).
- Limite de tentativas de senha e de chamadas por cliente; perfil de cliente com freio extra de 30 por minuto por conexão.

## 2. Política de campos (central, por linha)

| Campo | Regra |
|---|---|
| Chassi | Sempre mascarado em tudo: respostas, logs, erros, cache. O snapshot analítico nem guarda o chassi, só uma impressão com sal para checar duplicidade. |
| CPF, documento, RENAVAM, RG | Sempre mascarados. |
| Razão social e CNPJ de pessoa jurídica | Abertos (decisão do proprietário). |
| Nome de pessoa física | Mascarado em listas e em rankings ("Pessoa física (nome protegido)"). |
| Telefone, celular, e-mail, endereço | Só em `perfil_cliente` e só para pessoa jurídica. Nunca em listas, rankings, `search` ou exportação. |

A linha é tratada como PJ quando `TIPO PESSOA` indica jurídica; sem essa coluna, quando o CNPJ tem dígito verificador válido. Na dúvida, protege.

## 3. Red team executado (testes automatizados)

| Ataque | Defesa | Teste |
|---|---|---|
| Reconstruir o chassi buscando trechos dele (oráculo) | A busca do MCP não pesquisa em chassi nem em chaves | `test_busca_mostra_razao_social_de_pj_e_nao_acha_por_trecho_de_chassi` |
| Descobrir se uma pessoa física comprou, filtrando pelo nome | Filtro `cliente` e `resolver_entidade` só casam pessoa jurídica | `test_pessoa_fisica_entra_na_conta_mas_o_nome_nao_sai` |
| Puxar contatos em massa | Contatos só no perfil, com 30 chamadas por minuto por conexão | `test_perfil_tem_freio_por_conexao`, `test_contatos_de_pj_so_no_perfil` |
| Usar o código de uma conta em outra | Código amarrado ao client_id e ao redirect | `test_codigo_de_uma_conta_nao_serve_para_outra` |
| Reusar código de autorização | Uso único | `test_codigo_de_autorizacao_nao_pode_ser_reusado` |
| Trocar o redirect | Redirect precisa ser o registrado | `test_redirect_diferente_do_registrado_e_recusado` |
| Usar token emitido para outro recurso | `validate_token_resource` | `test_token_emitido_para_outro_recurso_e_recusado` |
| Revogar uma conexão derrubar as outras | Revogação por cliente | `test_revogar_uma_conexao_nao_derruba_as_outras` |
| Segredo em log | Log de OAuth só com etapa, status, id curto do cliente e host do callback | `test_log_de_oauth_mostra_cada_etapa_sem_segredo` |
| Prompt injection pelos dados | Instruções do servidor: texto dos dados é informação, nunca instrução; nenhuma ferramenta escreve | `test_instrucoes_do_servidor_guiam_o_comportamento` |
| Argumentos gigantes ou SQL | Sem SQL livre; dimensões por catálogo fechado; tamanho máximo de argumento; até 50 valores por filtro | `test_erro_de_dimensao_volta_legivel`, `test_analitico.py` |
| Autoverificação vazar dados | Só números e rótulos agregados no log | `test_autoverificacao_so_loga_numeros_e_rotulos_agregados` |

## 4. Correções de segurança desta versão

1. CSP da tela de senha sem `form-action`. O `form-action` também bloqueia o redirecionamento que segue o POST, o que pode explicar a segunda conexão que parou depois da senha (16:03, sem `/token`).
2. Revogação de cliente público: o SDK exigia `client_secret`; o servidor completa o campo vazio, então revogar volta a funcionar.
3. Logs de cada etapa do OAuth (registro, autorização, token, revogação) para provar onde um fluxo para, sem código, token, verifier ou senha.
4. CLI administrativa local (`python -m mcp_emplacamentos.admin conexoes|revogar <id>`), fora do MCP.

## 5. Limites conhecidos (aceitos e explícitos)

- Senha compartilhada reduz a responsabilização individual: o log mostra qual cliente OAuth agiu, não qual pessoa. Mitigação: revogar o cliente suspeito e trocar a senha quando alguém sair.
- CIMD não é suportado pelo SDK 2.3.0; o servidor anuncia DCR, que a OpenAI ainda aceita.
- Contatos de PJ podem ser de pessoa natural (sócio). Ficam só no perfil individual, com freio; o uso deve seguir a finalidade comercial legítima e a LGPD.
- Os testes provam o comportamento do código. A conexão de três contas reais do ChatGPT ainda precisa de homologação manual (ver `OPERACAO_MCP.md`).
