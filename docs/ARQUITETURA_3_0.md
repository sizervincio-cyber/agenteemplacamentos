# Agente de Emplacamentos 3.0: arquitetura e decisões

Documento para o dono e para quem mantém o código. Não aparece nas respostas comerciais do agente.

## 1. O que mudou

| Área | Antes (2.0) | Agora (3.0) |
|---|---|---|
| Análise | ChatGPT paginava `buscar_emplacamentos` (84 páginas, ~120 chamadas, ~2 min) e somava sozinho | Motor analítico no servidor: radar completo em **1 chamada** |
| Clientes | Razão social mascarada; o ChatGPT buscava nomes **fora** (Casa dos Dados, PNCP) pelo CNPJ | Razão social **original do BI** para pessoa jurídica; ranking nativo por raiz de CNPJ |
| Política de campos | Máscara por nome de coluna, sem distinguir PJ de PF | Política **central por linha** (`portal/seguranca.py: mascarar_linha`), usada por portal e MCP |
| OAuth | Funcionava para 1 conta; 2ª conexão (pacote de plugin) parou após a senha | Causa provável removida (CSP `form-action`), `/revoke` corrigido para cliente público, log de cada etapa |
| Evidência | Contrato genérico | Contrato por resposta: snapshot, período efetivo, universo, reconciliação, avisos |
| Comportamento | Instruções curtas | Persona e política de resposta nas instruções do servidor e nas descrições das ferramentas |

## 2. Componentes

```
SQLite da skill (somente leitura, fonte primária)
        │  lido em lotes de 2.000 linhas
        ▼
Snapshot normalizado em memória  (mcp_emplacamentos/analitico.py: Snapshot)
  - nomes canônicos (catálogo FONTE), datas derivadas (ano, trimestre, mês)
  - identidade: PJ por raiz de CNPJ com DV válido; estabelecimento por CNPJ completo;
    PJ sem CNPJ válido agrupada pelo nome (sinalizada); PF com id interno irreversível
  - chassi NÃO entra (só impressão com sal, para checar duplicidade)
  - colunas "SCANIA" fora (neutralidade multimarcas)
  - snapshot_id muda quando o arquivo da base muda; refeito em segundo plano a cada 2 min se mudou
        ▼
Motor (consultas parametrizadas, cache LRU por snapshot)
        ▼
Ferramentas MCP (servidor.py)  ──►  ChatGPT / Claude / outros clientes
```

### Ferramentas

| Ferramenta | Para quê | Chamadas típicas |
|---|---|---|
| `radar_de_mercado` | Panorama completo (resumo, UF, segmentos, aplicações, fabricantes, top clientes, top pesados) | 1 |
| `ranking_de_clientes` | Maiores compradores, razão social do BI, `PESSOA_JURIDICA` ou `ESTABELECIMENTO` | 1 |
| `ranking_de_modelos` | Modelos mais vendidos, versões não fundidas | 1 |
| `participacao_por_segmento` | Segmento × subsegmento, todas as classificações (inclusive fora do padrão) | 1 |
| `analisar_emplacamentos` | Motor multidimensional (até 3 dimensões, 4 métricas, empates, "Outros") | 1 |
| `mapa_mercado` | UF/município de emplacamento ou da matriz | 1 |
| `comparar_periodos` | Atual × anterior, crescimento, share e variação em p.p., janelas equivalentes | 1 |
| `perfil_cliente` | Um comprador PJ: identificação, contato da Receita, histórico, recorrência | 1 |
| `resolver_entidade` | Grafia livre → valor exato (empresa, modelo, marca, município, etc.) | 1 |
| `analisar_recorrencia` | Dias de compra, intervalo mediano, janela indicativa (não é previsão) | 1 |
| `selo_de_integridade` | Verificações reais, só quando o usuário pede | 1 |
| 8 ferramentas da 2.0 | Mantidas, mesmo contrato (compatibilidade) | — |

Dimensões: `marca, modelo, codigo_modelo, segmento, subsegmento, tracao, potencia, motorizacao, combustivel,
ano_fabricacao, ano_modelo, concessionaria, cnpj_concessionaria, municipio_emplacamento, cod_municipio_emplacamento,
uf_emplacamento, municipio_matriz, uf_matriz, tipo_pessoa, matriz_filial, data_abertura, cnae, atividade_economica,
cnae_agrupado` + derivadas `ano, trimestre, mes, cliente, estabelecimento, raiz_cnpj, cnpj`.
Indisponíveis por não existirem na fonte (resposta explica): `grupo_economico_confirmado`, `familia_modelo`.

## 3. Regras de cálculo

- Unidade: 1 registro = 1 chassi emplacado.
- Share = quantidade do grupo ÷ universo (mesmo período e mesmos filtros, sem o agrupamento). O universo vai no contrato.
- Reconciliação: a soma dos grupos tem de bater com o universo; o contrato diz `aprovada` ou `divergente`.
- Empate: posição de competição (1, 2, 2, 4); com `incluir_empates`, quem empata com o último entra; desempate de ordem
  alfabético (determinístico).
- Comprador: pessoa jurídica pela raiz do CNPJ (matriz + filiais). Pessoa física não é identificável na fonte (vem sem
  nome), então **cada emplacamento de PF conta como 1 comprador distinto** (29 emplacamentos = 29 compradores), assim
  como registro sem nome e sem CNPJ. Eles entram nos totais e em `compradores_distintos`, ficam fora do ranking de
  clientes (com aviso) e aparecem numa linha só quando se agrupa por cliente.
- Município sempre agrupado com a UF (PALMAS-TO ≠ PALMAS-PR). Emplacamento ≠ matriz.
- Mês corrente incompleto é avisado. Comparação de períodos corta as duas janelas na mesma data.
- Classificação veicular é a da fonte, nunca reescrita. Divergência de mercado (ex.: modelo classificado como pesado que o
  mercado chama de semipesado) se registra, não se corrige em silêncio.
- Recorrência: compra no mesmo dia = 1 dia de compra. Janela indicativa = última compra + intervalo mediano, rotulada
  como **inferência**.

## 4. Decisões e o que ficou de fora (com motivo)

| Pedido do prompt 3.0 | Decisão | Motivo |
|---|---|---|
| CIMD (Client ID Metadata Document) | **Adiado** | O SDK do MCP 2.3.0 não implementa; a OpenAI ainda aceita DCR (que já funciona: a 1ª conta fez 99 chamadas sem erro). Ativar CIMD mudaria o caminho de quem já está conectado. Revisar quando o SDK suportar. |
| Embeddings (BGE-M3, e5) e busca vetorial | **Adiado (P1 sem ganho comprovado)** | 24 mil linhas e poucos milhares de nomes distintos: normalização + abreviações + similaridade léxica resolveram todos os casos de teste (FH 540, Goiaania, S/A, TRANSP.). Modelo de 1–2 GB não cabe no contêiner de 192 MB nem no VPS compartilhado. Reavaliar se aparecer pergunta que a resolução léxica erra. |
| Knowledge Graph (Neo4j etc.) | **Não necessário** | O grafo pedido (empresa → estabelecimento → emplacamento → modelo → marca/segmento/município) já é o modelo estrela do snapshot; as consultas de relacionamento são GROUP BY. Sem dado de grupo econômico confirmado, não há aresta a mais para guardar. |
| Memória de sessão no servidor | **Não implementada de propósito** | O MCP é sem estado e a credencial é compartilhada: memória no servidor misturaria contexto entre contas. O ChatGPT guarda o contexto da conversa; as ferramentas aceitam o conjunto completo de filtros e a instrução manda preservar os filtros anteriores. |
| Opportunity Score com pesos | **Só componentes** | Sem dado de conversão (venda fechada) não há como calibrar pesos. Entregues os componentes em percentil (volume, recorrência, recência) e a natureza de cada número (fato/indicador/inferência). |
| Contatos e endereço "sem máscara" | **Abertos só no perfil de uma PJ** | São dados da Receita, mas o telefone de empresa pequena costuma ser o celular do sócio (dado pessoal, LGPD). Em lista sairia uma base de prospecção inteira por raspagem com senha compartilhada. Perfil: 1 empresa por vez, 30 perfis/min por conexão. Pessoa física: sempre protegida. |
| Selo de integridade | Ferramenta separada, só sob pedido | O prompt proíbe auditoria automática nas respostas. |

## 5. Desempenho (benchmark reproduzível)

`python scripts/benchmark_mcp.py 24103` (dados sintéticos com o cabeçalho real, mesma escala da produção):

| Medida | Antes | Depois |
|---|---|---|
| Chamadas MCP para o radar de 2026 | 83 (paginação) | **1** (−98,8%) |
| Radar completo no servidor, sem cache | — | ~200 ms |
| Radar completo, com cache | — | ~8 ms |
| Ranking de clientes, sem cache | — | ~80 ms |
| Análise com 3 dimensões | — | ~6 ms |
| Resolução de entidade | — | ~15 ms |
| Montagem do snapshot (1x por coleta, em segundo plano) | — | ~1,2 s (máquina de teste) |
| Memória do processo MCP completo | — | pico ~99 MB (limite do contêiner: 192 MB) |

O contêiner de produção tem 0,25 CPU: espere tempos de servidor até ~4x maiores. A latência real (rede + servidor) sai
no log de cada ferramenta (`ms`) e na `autoverificacao` da subida.

## 6. Autoverificação na subida

Ao subir, o MCP monta o snapshot e roda o radar do ano mais recente. O log `autoverificacao` traz só números e rótulos
agregados (UF, segmento, marca, quantidades do top 10), nunca nome de comprador, CNPJ ou chassi. Serve para conferir a
produção com a referência do incidente (4.162 em 2026, GO 2.603, DF 903, TO 377, pesados 1.793, semipesados 2.365,
outros 4) sem precisar de senha.
