# Prompt mestre: infográfico da stack do Agente de Emplacamentos (ChatGPT, imagem vertical)

## Red team (o que quebraria o pedido original)

1. **Texto demais**: gerador de imagem erra palavras e números quando a arte tem muito texto. Infográfico com stack,
   horas, complexidade, ferramentas, organograma e fluxograma numa imagem só vira texto ilegível.
2. **Formato "9:19"**: não é proporção padrão. O ChatGPT gera vertical em 2:3 (1024x1536). Pedir 9:19 sem plano B
   gera corte ou distorção.
3. **Número sem fonte**: "horas estimadas" sem base vira chute bonito. Precisa vir dado, e marcado como estimativa.
4. **Vazamento**: domínio, IP, ID da VPS, e-mail, nomes de clientes e o nome do BI não podem ir para a arte.
5. **Marca de terceiros**: logos oficiais (Python, Docker, OpenAI) podem sair distorcidos ou gerar problema de uso;
   ícones genéricos resolvem.
6. **Organograma de pessoas** num projeto feito por 1 pessoa + IA soa inventado. O certo é organograma de papéis.
7. **Sem hierarquia visual**: sem ordem de leitura definida, o modelo espalha blocos sem fluxo.

## Blue team (prompt final, cole no ChatGPT)

```markdown
# PERSONA
Você é diretor de arte sênior de infográficos técnicos para conselho executivo (estilo consultoria premium),
especialista em arquitetura de software. Seu padrão: clareza, hierarquia, pouco texto, números legíveis.

# CONTEXTO
Projeto "Agente de Emplacamentos": sistema que coleta todo dia uma exportação de emplacamentos de caminhões de um
painel de BI, guarda numa base própria, mostra num portal web e responde perguntas de mercado dentro do ChatGPT por
um conector MCP seguro. Construído por 1 profissional com apoio de agente de IA, em ciclos curtos.

# TAREFA
Gere UMA imagem de infográfico vertical (proporção 9:19, tela de celular; se não for possível, use 9:16 ou o
vertical mais alto disponível, sem cortar conteúdo) mostrando a stack de construção do início ao fim.

# DADOS (use exatamente estes textos e números, não invente outros)
<<<
TÍTULO: Agente de Emplacamentos | Stack de construção
SUBTÍTULO: Do robô de coleta à inteligência de mercado no ChatGPT

FLUXOGRAMA (de cima para baixo, setas):
1. Robô de coleta (navegador automatizado, 1x por dia, para se houver captcha)
2. Coletor (valida a planilha, deduplica, guarda histórico e backup)
3. Base de dados (SQLite, somente leitura para os consumidores)
4. Motor analítico (cálculo no servidor, em memória)
5a. Portal web (consulta e exportação)   5b. Conector MCP (ChatGPT, OAuth 2.1)
6. Usuário: pergunta em linguagem natural → resposta com números conferidos

ORGANOGRAMA DE PAPÉIS (não de pessoas):
Produto e negócio (dono) → Arquitetura e IA (agente) → Dados | Backend | Segurança | DevOps | QA

STACK POR CAMADA:
Coleta: Python, Playwright
Dados: SQLite, openpyxl
Backend: FastAPI, Uvicorn
IA/Integração: MCP SDK, OAuth 2.1 + PKCE
Infra: Docker, GitHub Actions, VPS, Tailscale Funnel (HTTPS)
Qualidade: pytest (323 testes automáticos)

ESFORÇO ESTIMADO (equivalente a 1 dev sênior, sem IA), COMPLEXIDADE 1-5:
Robô de coleta 40h (4) | Coletor e base 24h (3) | Identidade de empresas 24h (4)
Portal web 48h (3) | Conector MCP + OAuth 56h (5) | Motor analítico 56h (4)
Segurança e LGPD 24h (4) | Testes 48h (3) | Infra e deploy 32h (4) | Documentação 16h (2)
TOTAL ESTIMADO: ~370 horas (~9 semanas de 1 dev)
REAL COM AGENTE DE IA: 2 dias de ciclos

NÚMEROS DO PROJETO: ~12 mil linhas | 41+ entregas versionadas | 323 testes | 19 ferramentas de análise
RODAPÉ: Estimativas de esforço são referência de mercado, não medição.
>>>

# REGRAS
- Ordem de leitura: título → fluxograma (eixo central) → stack por camada → tabela de esforço com barras de
  complexidade (1 a 5 pontos) → organograma de papéis → faixa de números → rodapé.
- Máximo de 8 palavras por rótulo. Números grandes e nítidos. Tudo em português do Brasil, sem erro de grafia.
- Ícones genéricos e simples (engrenagem, banco de dados, escudo, nuvem). NÃO use logos oficiais de empresas.
- Paleta: azul-marinho #1F4E79 como base, cinza claro, um acento laranja para destaques e setas. Fundo claro.
- Tipografia sem serifa, grid limpo, bastante respiro, cantos arredondados, estilo flat premium.
- NÃO inclua: domínios, IPs, e-mails, senhas, nomes de clientes, nome do painel de BI, pessoas ou rostos.
- Não acrescente dados, ferramentas ou números que não estão no bloco DADOS.
- Se o texto não couber legível, reduza o texto da stack, nunca os números da tabela de esforço.

# FORMATO DE SAÍDA
1 imagem vertical, alta resolução. Depois da imagem, liste em 3 linhas qualquer texto que você precisou encurtar.

# TL;DR
Infográfico vertical premium: fluxo de 6 etapas, stack por camada, ~370h estimadas com complexidade 1-5, papéis,
323 testes. Só os dados fornecidos, sem informação sensível.
```

## Dica de execução

Se a primeira imagem vier com texto errado, peça: "refaça só com o fluxograma e a tabela de esforço" e gere uma
segunda imagem para stack e papéis. Duas artes legíveis valem mais que uma ilegível.
