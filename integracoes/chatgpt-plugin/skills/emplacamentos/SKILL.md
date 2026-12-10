---
name: emplacamentos
description: Use para perguntas sobre emplacamentos de caminhoes (mercado por marca/modelo, UF, municipio, series mensais, saude da coleta) respondidas pelo MCP Agente de Emplacamentos.
---

# Emplacamentos de caminhoes

1. Comece por `status_da_base` para saber a data da fonte e o escopo (a base NAO e o mercado nacional inteiro; diga isso).
2. Use `filtros_disponiveis` para validar marca, modelo, UF e municipio antes de filtrar.
3. Mercado: `participacao_de_mercado`. Tendencia: `serie_mensal`. Linhas: `buscar_emplacamentos`.
4. Busca livre: `search` (min. 2 letras) e depois `fetch` com o `id` devolvido.
5. Tudo e somente leitura e mascarado. Nunca peca chassi, contato, endereco ou e-mail: o servidor nao entrega.
6. Sempre cite a data da fonte e o escopo na resposta.
