# MCP: conectar outras contas, homologar, diagnosticar e voltar versão

## 1. Modelo de acesso

**Uma identidade, várias conexões.** Existe uma única senha (a do portal). Cada pessoa conecta a **própria** conta do
ChatGPT (ou Claude) com essa senha. O servidor cria um cliente OAuth e tokens próprios para cada conexão:

- autorizar uma conta nova **não** derruba as outras;
- revogar uma conexão não afeta as outras;
- reiniciar o servidor não derruba ninguém (clientes e tokens ficam no volume `agenteemplacamentos_mcp`);
- nenhuma conta enxerga o contexto de conversa de outra (o servidor não guarda conversa).

Limite conhecido: com senha compartilhada, o log distingue **conexões** (client_id, nome do aplicativo), não pessoas.

## 2. Passo a passo para uma pessoa nova (ChatGPT)

Requisitos do lado do ChatGPT (definidos pela OpenAI, fora do nosso controle): plano que permita conectores
personalizados / modo desenvolvedor; em contas Business/Enterprise o administrador do workspace pode bloquear.

1. ChatGPT (web) → Configurações → Aplicativos e conectores → Avançado → ativar **Modo desenvolvedor**.
2. **Criar** conector: nome `Agente de Emplacamentos`, URL `https://emplacamentos.taila737e1.ts.net/mcp`,
   autenticação **OAuth** (sem preencher client id ou segredo).
3. Abre a tela "Autorizar acesso": digitar a senha do portal → **Autorizar**. O navegador volta sozinho ao ChatGPT.
4. Numa conversa nova, ativar o conector e testar: "Me traga o radar de 2026".

Claude: Configurações → Conectores → Adicionar personalizado → mesma URL → mesma senha.

## 3. Homologação com 3 contas (critério de aceite real)

Testes automatizados provam o comportamento com 3 clientes simulados (`tests/test_mcp_conexoes.py`). Três contas reais
do ChatGPT só podem ser testadas por quem tem as contas:

| Passo | Conta A (já conectada) | Conta B | Conta C | Esperado |
|---|---|---|---|---|
| 1 | pergunta "radar de 2026" | — | — | responde |
| 2 | — | conecta (seção 2) | — | volta ao ChatGPT, responde |
| 3 | — | — | conecta | volta ao ChatGPT, responde |
| 4 | pergunta de novo | pergunta | pergunta | **as três** respondem |
| 5 | — | desconecta o conector | — | A e C continuam respondendo |
| 6 | (dia seguinte) pergunta | — | pergunta | respondem sem pedir senha (renovação automática) |

Resultado de cada passo aparece no log (seção 4). Status em 10/12/2026: A homologada em produção; B e C **pendentes**
(dependem de contas reais).

## 4. Diagnóstico pelo log

Ver logs: Hostinger → VPS → Docker → projeto `agenteemplacamentos` → serviço `agenteemplacamentos-mcp`.
Cada etapa do OAuth gera uma linha `"evento": "oauth"` **sem segredo** (nunca código, token, verificador ou senha):

| Etapa | Linha esperada | Se faltar / der erro |
|---|---|---|
| Registro | `etapa=registro status=201 nome=... callback=[chatgpt.com]` | 400 `invalid_redirect_uri`: callback de um aplicativo novo; liberar em `MCP_REDIRECTS_EXTRA` |
| Autorização | `etapa=autorizacao status=302 fluxo=conector|plugin` | 400: redirect diferente do registrado |
| Senha | `evento=autorizacao resultado=ok` | `senha_errada` / `bloqueado` (5 erros em 15 min por IP) |
| Troca do código | `etapa=token status=200 grant_type=authorization_code` | **Ausente depois de `resultado=ok`**: o navegador não voltou ao aplicativo ou o aplicativo não trocou o código (lado do cliente). 400 `invalid_grant`: código vencido (5 min) ou já usado |
| Renovação | `etapa=token status=200 grant_type=refresh_token` | 400 `invalid_grant`: renovação antiga reutilizada; reconectar |
| Uso | `evento=ferramenta nome=... cliente=... ok=true ms=...` | `ok=false`: ver mensagem devolvida ao agente |

Incidente de 10/12 (16:01–16:03): registro 201, autorização 302 com `state=codex_scheme__...` (fluxo do pacote de
plugin), senha aceita, e **nenhum** `/token`. A tela de senha tinha CSP `form-action` presa a `chatgpt.com`; essa
diretiva vale também para os redirecionamentos seguintes ao POST, e o fluxo de plugin segue adiante a partir do
callback. A diretiva foi removida (a tela só tem conteúdo nosso, ela não protegia nada). Se repetir, o log agora mostra
exatamente em que etapa parou.

## 5. Administração das conexões (dentro do servidor)

```bash
docker exec agenteemplacamentos-mcp python -m mcp_emplacamentos.admin conexoes
```

```bash
docker exec agenteemplacamentos-mcp python -m mcp_emplacamentos.admin revogar <client_id>
```

`conexoes` lista client_id, nome do aplicativo, callback e quantidade de tokens ativos (nunca o token).
`revogar` apaga os tokens só daquela conexão. Trocar a senha do portal **não** derruba tokens já emitidos; para cortar
todo mundo, revogar cada conexão.

## 6. Voltar versão (rollback)

A CI publica cada imagem com a tag do commit. A versão anterior à 3.0 é `e47e1f4`.

1. No compose de produção, trocar `ghcr.io/sizervincio-cyber/agenteemplacamentos:latest` por
   `ghcr.io/sizervincio-cyber/agenteemplacamentos:e47e1f4` nos serviços `portal` e `mcp` (o buscador não muda).
2. Reaplicar o projeto com o mesmo ambiente (mesmas variáveis).
3. Conferir: contêineres saudáveis e `/saude` = 200.

Nada na 3.0 altera a base da skill nem o banco OAuth de forma incompatível: as conexões existentes continuam válidas
na ida e na volta.
