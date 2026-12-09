# BI e frontend: como o portal deve funcionar

Fonte: "Prompt mestre Registration Intelligence v3" (documento do dono do portal). Este arquivo traduz esse prompt
para o portal que existe (backend FastAPI somente leitura sobre o SQLite da skill, mais frontend estático).
Nada aqui contém dado real: os testes usam base sintética.

## Decisões de adaptação (premissas, revisáveis)

| Tema | Prompt | Portal | Motivo |
|---|---|---|---|
| Arquitetura | HTML único local, sem backend | Mantém backend + frontend já implantados (VPS, túnel SSH, login) | O dono pediu backend e Docker. O contrato analítico do prompt vale igual; só muda onde roda. |
| Neutralidade entre marcas | Nenhuma marca fixa, favorita ou pré-filtrada | Idem. Ordenação sempre por valor calculado, desempate alfabético | Regra do prompt, testada por permutação de nomes de marca. |
| Classificação proprietária (CLASSIFICAÇÃO SCANIA) | Fora de indicadores, filtros, exportações e recomendações | A base espelho continua com **todas as colunas** (pedido do dono). A camada analítica, filtros e CSV a **excluem**. `CASA SCANIA` e `CONCESSÃO SCANIA` seguem o mesmo tratamento por serem rótulos de uma montadora | Atende "copiar todas as colunas" e a neutralidade ao mesmo tempo. |
| Privacidade | Sem CPF, contatos e endereço pessoal | Mascarados: chassi, contatos, endereço, nome da empresa, e-mail. **Abertos por decisão do dono:** placa e CNPJ | CNPJ é a identidade do canal e do comprador. Verificado no export real: `CNPJ EMPRESA` não traz CPF. |
| Identidade | CNPJ raiz de 8 dígitos com DV válido | Idem, nos dois papéis (comprador e canal), em namespaces separados | P0 do prompt. |

## Estado atual contra o prompt

| Bloco do prompt | Estado |
|---|---|
| Ingestão, backup, dedupe por chassi | Pronto (skill). Portal só lê. |
| Filtros globais, painel, novos, mercado, série mensal | Parcial |
| Resolução de identidade (CNPJ raiz, aliases de razão social) | **Não existe** |
| Canais (ranking por `channel_id`, aliases, timeline) | **Não existe** |
| Clientes e recorrência (RFM) | **Não existe** |
| Produtos (heatmap marca x segmento com drill-down) | **Não existe** |
| Qualidade (reconciliação, rejeições, conflitos, testes) | Parcial (execuções) |
| Revisão de vínculos reversível | **Não existe** (exige escrita; ver fase 5) |

## Fases e portões (cada fase só fecha com testes verdes e evidência)

1. **F6 Identidade (P0).** Validador de CNPJ (DV), raiz de 8 dígitos, normalização de razão social só para chave de
   comparação (sufixos S.A., S/A, S A, LTDA, sem espaços), nome canônico determinístico. Tabela de aliases com
   contagens. Teste de regressão do prompt (uma identidade, todos os eventos, todas as grafias) em fixture sintética.
2. **F7 Canais.** Ranking completo por `channel_id` que reconcilia 100% dos eventos (inclusive não validados),
   detalhe com filiais, aliases, timeline, fabricantes, municípios, share.
3. **F8 Visão executiva e produtos.** Share multimarcas com denominador visível (filtros de marca e modelo ignorados
   na referência), HHI, líder dinâmico, YoY em janelas equivalentes, heatmap marca x segmento com escala única.
4. **F9 Clientes e recorrência.** RFM, dias de compra (compra em lote = 1 dia), intervalo mediano, monomarca só com
   3 ou mais unidades de uma marca identificada e sem desconhecido. Sem previsão, sem "frota ativa".
5. **F10 Qualidade e revisão.** Painel de reconciliação, conflitos de raiz, fila de vínculos com justificativa.
   Vínculo manual exige gravação: guardar numa base **separada** (`decisoes.db`), nunca na base da skill, e reversível.
6. **Auditoria final.** Testes de invariância multimarcas (permutar nomes de marca, marca desconhecida, ausência de
   KPI ou cor fixa por marca) e teste de navegador com Playwright.

## Critérios de aceitação transversais

- Total bruto = aceitos + rejeitados + vazios. Soma por marca e por UF bate com o recorte.
- Ranking, tabela, filtro e CSV usam o mesmo identificador canônico.
- Mesma raiz com grafias diferentes vira uma identidade. Mesmo nome com raízes diferentes não se une sozinho.
- Município: chave UF + código da fonte. Homônimos entre UFs nunca se unem.
- CSV: sem campos pessoais, protegido contra fórmula, limitado. Texto importado nunca vira HTML.
- Cada fase declara o que **não** foi testado.
