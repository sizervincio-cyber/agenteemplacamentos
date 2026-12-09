---
name: atualizar-emplacamentos
description: Use quando for preciso atualizar, auditar, restaurar ou agendar a base cumulativa de emplacamentos de caminhões do Farejador Scania (bi-scania.com.br, tela Exportar Excel), quando a exportação do Power BI falhar ("token de acesso expirou", "execução da Consulta para a operação Exportar Dados resultou em um erro") ou quando pedirem os emplacamentos novos do dia, o status da base ou a restauração de um backup.
---

# Atualizar base de emplacamentos (Farejador Scania)

**Objetivo:** uma vez por dia, entrar no site, exportar a tabela e acrescentar à base local só o que é novo, sempre com backup completo e conferido.

**Por que o script e não "colar o Excel por cima":** a base é cumulativa. Quem faz a mesclagem, o backup e as conferências é `scripts/base_emplacamentos.py`. Ele nunca apaga registro, só publica a base nova depois de gravar e conferir o backup dela, e aborta sem tocar em nada se qualquer validação falhar. Seu trabalho é conduzir o navegador, chamar o script e relatar. Não edite `emplacamentos.db`, backups nem CSVs na mão.

Convenções abaixo: `SCRIPT` = `scripts/base_emplacamentos.py` dentro da pasta desta skill. `DADOS` = pasta `dados/` dentro da pasta de trabalho da tarefa. Todo comando devolve JSON; código 0 = ok, 2 = validação (nada foi gravado), 3 = banco ou backup.

## Preparação (uma vez)

1. Python: `python --version` (no Windows, se falhar, `py -3`). Depois `python -m pip install openpyxl`.
2. Navegador: use as ferramentas do Claude in Chrome (`mcp__claude-in-chrome__*`, funcionam também no Edge). Carregue todas de uma vez com uma única ToolSearch e comece por `tabs_context_mcp`.
3. Primeira carga com o Matheus presente (ver "Primeira carga"). Depois disso a rotina roda sozinha.

## Rotina diária

**1. Estado da base.** `python SCRIPT status --dados DADOS`. Se `existe` for `false`, é a primeira carga: pule o passo 3.

**2. Abrir o site em aba nova.** Navegue para `https://bi-scania.com.br/dashboard-truck` numa aba criada agora. Aba nova significa token novo do Power BI; reaproveitar aba antiga é a causa provável das falhas de exportação (ver passo 5). Selecione **Caminhões** no menu lateral e abra a tela **EXPORTAR EXCEL**.
- Apareceu login, MFA ou captcha: pare e avise o Matheus. Nunca digite senha nem contorne.

**3. Ler da página e decidir.** Anote: `QUANTIDADE DE REGISTROS` (vira `--esperado`, só o número inteiro, ex. `24.076`), `ÚLTIMA ATUALIZAÇÃO` (`--fonte-atualizada`), `PERÍODO SELECIONADO` (`--periodo`) e a linha de **Pré-Filtros** (esperado: `Apenas PJ e PF | Caminhão | Segmentos Pesados e Semi-Pesados`, com `Chassis Enriquecidos = SIM`).
- Pré-filtros diferentes dos esperados: pare e avise. Misturar recortes contamina a base.
- `ÚLTIMA ATUALIZAÇÃO` igual ao `fonte_atualizada` do status **e** `dias_desde_ultimo_export` menor que 7: rode `python SCRIPT pulo --dados DADOS --motivo "fonte sem atualização (dd/mm/aaaa)"` e encerre com o relato. A trava de 7 dias existe porque o rótulo de data pode ficar parado enquanto o dado muda.

**4. Exportar.** Passe o mouse sobre a tabela, clique nos três pontos `...` e em **Exportar dados**. No diálogo "Quais dados você deseja exportar?" escolha **Dados com layout atual** ("Dados subjacentes" fica desabilitado porque o visual não tem agregados). Role o diálogo até **Formato de arquivo** e prefira `.xlsx` (o CSV do Power BI trunca em 30 mil linhas, o xlsx em 150 mil). Clique **Exportar** e aguarde até 2 minutos.

**5. Se a exportação falhar** ("Não foi possível criar o arquivo", "A execução da Consulta para a operação Exportar Dados resultou em um erro", ou o visual mostrando "O token de acesso expirou"):
1. Feche a aba, abra outra (token novo) e refaça os passos 2 a 4. **Uma vez.** Clicar de novo na mesma aba só repete o erro.
2. Falhou de novo: tente **Dados resumidos** (numa tabela sem medidas deve trazer as mesmas linhas). Não precisa confiar nisso: a conferência com `--esperado` do passo 6 só deixa entrar se o total bater.
3. Falhou de novo: `python SCRIPT pulo --dados DADOS --motivo "export falhou: <mensagem exibida>"`, relate o erro e pare. Nunca preencha a base com dado de outra fonte.

**6. Carregar.**
```
python SCRIPT localizar-download                      # acha o .xlsx/.csv baixado nos últimos 20 min
python SCRIPT atualizar --dados DADOS --arquivo "<arquivo>" --esperado <N> \
       --fonte-atualizada <dd/mm/aaaa> --periodo "<texto da página>" --mover
```
- Código 2: leia `erro` e **não repita o comando**. Total diferente do card: export truncado ou filtro diferente, volte ao passo 4 uma vez. Cabeçalho ou chave inesperados: pare e avise.
- Código 3: não mexa em arquivos. Rode `python SCRIPT verificar --dados DADOS`. Se `base_integra` for `false`, rode `python SCRIPT restaurar --dados DADOS` (usa o último backup e guarda o estado danificado em `estado_anterior/`).
- `--mover` apaga o arquivo baixado só depois do sucesso (o bruto fica arquivado em `exports/`). Se não conseguir apagar, vira aviso e não há problema.

**7. Conferir.** `python SCRIPT verificar --dados DADOS` deve dar `ok: true` (base íntegra, backup íntegro e idêntico à base).

**8. Relato curto ao Matheus:** total da base; novos (quantidade, por marca, período, caminho do `novos_*.csv`); alterados e complementados, com `amostra_alterados` se houver; todos os `avisos`; nome do backup; `fonte_atualizada`. Se foi pulo ou falha, diga isso na primeira linha.

## Primeira carga

- Faça com o Matheus acompanhando. A chave da base (padrão `CHASSI`) é definitiva depois da primeira carga.
- Erro de "chave repetida com dados diferentes": o mesmo chassi aparece mais de uma vez (reemplacamento, por exemplo). Peça a decisão e rode de novo com `--chave "CHASSI,PLACA"` (ou outra combinação). Diga no relato qual chave ficou.
- Pasta espelho do backup (recomendado, ex. uma pasta na nuvem): `python SCRIPT config --dados DADOS --definir backup_espelho="<pasta>"`.
- Se o card contar de um jeito que nunca bate com as linhas da tabela, só com concordância do Matheus: `config --definir conferir_card=nao` (a divergência vira aviso em vez de bloqueio).

## Regras que não se negociam

- O site é de terceiros: use só a exportação que ele oferece, uma vez por dia, sem raspar telas nem repetir em loop.
- Os dados incluem placa e chassi de pessoas físicas: não copie a base nem os exports para fora das pastas de dados e do espelho configurado.
- Aviso de "registros alterados em volume acima do normal" ou de "export menor que o anterior" significa que algo mudou na fonte. Relate, não "corrija" mexendo nos dados.

## Agendamento (Claude Code Desktop)

**Scheduled > New task > Local**, frequência **Daily**, pasta de trabalho = a pasta que contém `dados/`, e a instrução: `Use a skill atualizar-emplacamentos e siga a rotina diária. Se algo bloquear, relate em vez de improvisar.` Depois clique **Run now**, acompanhe a sessão e marque "always allow" em cada permissão pedida, para as próximas execuções não pararem esperando aprovação.

Limites do modo local: só roda com o aplicativo aberto e o computador ligado e acordado (se dormir no horário, roda uma vez ao voltar, até 7 dias de atraso), e o Edge precisa estar aberto com a extensão e a sessão do site ativas. Se a máquina não puder ficar ligada, a rotina tem de ser feita manualmente.
