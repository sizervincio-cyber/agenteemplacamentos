# STACK_DISCOVERY_AGENT_EMPLACAMENTOS

Auditoria arquitetural do Agente de Emplacamentos. Somente descoberta: nada foi alterado, implantado ou reiniciado
para produzir este documento.

- **Data da auditoria:** 10/12/2026.
- **Commit auditado:** `45bab9f` (branch `claude/admiring-hypatia-29b9z5`, repositório `sizervincio-cyber/agenteemplacamentos`).
- **Autor:** Claude (sessão de desenvolvimento do projeto).

## 0. Como ler este documento

Cada afirmação traz uma destas classificações:

| Selo | Significado |
|---|---|
| **[PROD]** | Verificado em produção, pela API da Hostinger (contêineres, logs, compose implantado, dados da VM), com data e hora |
| **[REPO]** | Verificado no código do repositório, no commit `45bab9f` |
| **[DOC]** | Informado em documentação (do projeto ou de terceiros), sem verificação direta |
| **[INF]** | Inferido a partir de evidências; não comprovado |
| **[NV]** | Não verificado: falta acesso ou dado |
| **[INEX]** | Inexistente, com ausência comprovada |

**Limite importante desta auditoria:** o conector da Hostinger estava desconectado no dia 10/12 e pediu login novo. Por isso,
as evidências [PROD] vêm das consultas feitas pela API da Hostinger em 09/12 (19:05 a 23:57 UTC) e em 10/12
(00:00 a 00:21 UTC), registradas nesta sessão. Nada foi consultado ao vivo depois disso. Também não há acesso SSH a partir
desta sessão, então dados do sistema operacional (`ss`, `free`, `df`, firewall do Linux) estão [NV].

---

## 1. Resumo executivo

1. **O robô e a base rodam 100% na VPS. [PROD]** Em 10/12, às 00:15 UTC, o robô entrou no BI, exportou o Excel
   (24.103 registros) e entregou o arquivo ao coletor. Às 00:21 UTC, o coletor gravou na base (`processados: 1, erros: 0`).
   Nada disso passou pelo computador do usuário.
2. **O sistema não depende de uma sessão ativa do Claude. [REPO][PROD]** O agendamento roda dentro do contêiner
   `buscador`, e os contêineres têm `restart: unless-stopped`. O Claude e o conector da Hostinger servem só para implantar e
   observar. Em 09/12, às 23:57 UTC, todos os contêineres reiniciaram sem nenhuma implantação nova e voltaram sozinhos
   [PROD]; a causa do reinício está [NV].
3. **O túnel SSH é uma decisão de segurança, não uma limitação técnica. [REPO][PROD]** O portal publica a porta só em
   `127.0.0.1:18765`. Ele tem uma única senha compartilhada, não tem HTTPS e roda com cookie não seguro
   (`PORTAL_COOKIE_SEGURO=0`). A base mostra placa e CNPJ abertos. Expor isso na internet, do jeito que está, seria um risco
   de LGPD e de vazamento comercial.
4. **O que impede o acesso permanente pelo celular, ChatGPT e Muse:**
   - não há domínio nem certificado para este projeto;
   - as portas 80 e 443 da VPS já pertencem a outros projetos [PROD];
   - a autenticação é por senha única, sem identidade por usuário;
   - **não existe servidor MCP no projeto** [INEX];
   - a API JSON do portal existe, mas exige cookie de sessão de navegador, o que não serve para clientes de IA.
5. **Não há justificativa comprovada para trocar a VPS, migrar para PostgreSQL ou reescrever o robô.** A base tem dezenas de
   milhares de linhas, e o SQLite com leitura somente-leitura e publicação atômica atende [REPO]. **O gargalo real é memória:**
   a VPS tem 4 GB para 5 projetos e o robô chega a cerca de 95% do limite dele (727 de 768 MB) [PROD].
6. **Caminho recomendado** (detalhado na seção 18, a validar pelo próximo arquiteto):
   - publicar o portal por um **túnel de saída** (Cloudflare Tunnel ou equivalente), sem abrir porta e sem mexer no proxy
     dos outros projetos, com autenticação na borda;
   - criar o MCP como **contêiner separado, somente leitura**, reaproveitando a camada de consultas `portal/dados.py`.

---

## 2. Arquitetura atual comprovada

```
bi-scania.com.br (Power BI Embedded)
        │  HTTPS, login por usuário e senha (1 tentativa por rodada)
        ▼
[buscador] Playwright/Chromium  ──grava──▶  /opt/agenteemplacamentos/entrada/*.xlsx + .xlsx.json
        │ fotos e estado                                   │
        ▼                                                  ▼ (a cada 60 s, rede: nenhuma)
/opt/agenteemplacamentos/diagnostico           [coletor] skill atualizar-emplacamentos
        │ (somente leitura)                                │ valida total, mescla, faz backup, troca atômica
        ▼                                                  ▼
[portal] FastAPI + SPA  ◀──somente leitura──  /opt/agenteemplacamentos/dados/emplacamentos.db
        │ 127.0.0.1:18765 (só localhost da VPS)
        ▼
Usuário: ssh -N -L 8765:127.0.0.1:18765 root@VPS  →  http://127.0.0.1:8765
```

| Fluxo | Origem → destino | Protocolo | Autenticação | Selo |
|---|---|---|---|---|
| Coleta | buscador → bi-scania.com.br, app.powerbi.com, *.pbidedicated.windows.net | HTTPS | usuário e senha do BI, lidos de `/segredos/bi.env` (montado somente leitura, permissão 600) | [PROD][REPO] |
| Entrega | buscador → `/entrada` | arquivo, com renomeação atômica e o sidecar `.json` escrito primeiro | sistema de arquivos (uid 10001) | [REPO][PROD] |
| Carga | coletor → `/dados` | arquivo/SQLite | nenhuma; o contêiner roda com `network_mode: none` | [REPO][PROD] |
| Leitura | portal → `/dados` | SQLite, `mode=ro` | montagem `:ro` | [REPO][PROD] |
| Acesso humano | navegador → túnel SSH → 127.0.0.1:18765 | HTTP dentro do SSH | chave ou senha SSH de root, depois senha do portal (pbkdf2) e cookie assinado | [REPO][PROD] |
| Imagens | GitHub Actions → ghcr.io (pacote público) → VPS | HTTPS | token do GitHub Actions para publicar; o pull é anônimo | [REPO][DOC] |
| Implantação | Claude → API Hostinger → Docker Compose na VPS | HTTPS | OAuth do conector Hostinger, que é do usuário | [PROD] |

---

## 3. Inventário de tecnologias

| Camada | Tecnologia | Versão | Selo |
|---|---|---|---|
| Linguagem | Python | 3.12 no portal e coletor (`python:3.12-slim`); a do buscador é a da imagem Playwright noble | [REPO] |
| Automação web | Playwright (Python) + Chromium | 1.63.0 (imagem `mcr.microsoft.com/playwright/python:v1.63.0-noble`) | [REPO] |
| Backend | FastAPI + Uvicorn + Starlette SessionMiddleware (itsdangerous) | fastapi `>=0.110,<1`, uvicorn `>=0.29,<1` (versão sem pino exato) | [REPO] |
| Frontend | SPA em JavaScript puro, sem framework e sem build (`portal/static/app.js`, `index.html`, `style.css`) | n/a | [REPO] |
| Leitura de Excel | openpyxl | `>=3.1,<4` | [REPO] |
| Banco | SQLite (biblioteca padrão do Python) | o da imagem | [REPO] |
| Contêineres | Docker + Compose (gerenciado pelo painel e API da Hostinger) | [NV] | [PROD] |
| CI/CD | GitHub Actions (`.github/workflows/imagem.yml`) + GHCR | n/a | [REPO] |
| SO da VPS | Ubuntu 24.04 with Docker (template Hostinger 1121) | 24.04 | [PROD 09/12 19:05] |
| MCP | não existe no projeto | n/a | [INEX] |

---

## 4. Estrutura do repositório

Repositório `https://github.com/sizervincio-cyber/agenteemplacamentos` (privado). **Única branch:**
`claude/admiring-hypatia-29b9z5`. Ela funciona como branch de produção de fato; **não existe `main`** [REPO].

```
.github/workflows/imagem.yml   CI: testes, build, testes de fumaça em contêiner, publicação no GHCR
Dockerfile                     imagem do portal e do coletor (:latest)
Dockerfile.buscador            imagem do robô (:buscador)
deploy/docker-compose.yml      compose implantado (fonte de verdade da produção)
deploy/enviar_snapshot.sh      legado: enviava a base do PC por rsync (não é mais usado)
buscador/                      ROBÔ
  __main__.py                  CLI: diagnostico | exportar | agendar
  agenda.py                    agendador (UTC-3, 2 rodadas/dia, 1 h de espaço, rodada forçada por código)
  credenciais.py               lê /segredos/bi.env (recusa arquivo legível por outros)
  diagnostico.py               login, navegação ☰ → EXPORTAR EXCEL, mapa das telas sem dado pessoal
  exportar.py                  cards, pré-filtros, três pontos, Exportar dados, download, entrega atômica
  mapa.py                      leitura e validação dos cards; mascaramento de segredos
coletor/                       CARGA
  __main__.py                  laço a cada 60 s; --saude é o healthcheck
  ingestao.py                  arquivo estável → sidecar → skill → rejeitados/ ou carga
skill/atualizar-emplacamentos/ REGRA DE NEGÓCIO DA BASE (vendorizada, com hash conferido em teste)
  scripts/base_emplacamentos.py  esquema, mesclagem, histórico, backup, restauração, retenção
portal/                        PORTAL
  app.py                       FastAPI: rotas, login, limites, cabeçalhos de segurança, auditoria
  dados.py                     camada de consultas (painel, novos, mercado, série, exportação, alterações)
  seguranca.py                 pbkdf2, mascaramento, limitador por janela
  identidade.py                F6: identidade por raiz de CNPJ (funções puras, AINDA NÃO LIGADAS ao portal)
  robo.py                      cartão "Robô do BI" (estado e fotos desfocadas)
  static/                      SPA
tests/                         234 testes (sintéticos + site falso do Power BI); nenhum usa dado real
docs/                          DEPLOY.md, RUNBOOK.md, BI_ESPECIFICACAO.md, prints/
```

**Responsáveis por cada função [REPO]:**

| Função | Arquivo |
|---|---|
| 1. Coleta do Power BI | `buscador/exportar.py` |
| 2. Login automatizado | `buscador/diagnostico.py` (`_entrar`) |
| 3. Exportação do Excel | `buscador/exportar.py` (`_abrir_menu_da_tabela`, `_abrir_dialogo_exportar`, `_clicar_e_confirmar`, `_entregar`) |
| 4. Validação de registros | `buscador/mapa.py` (cards e pré-filtros) e a skill (total do arquivo contra `esperado`) |
| 5. Importação no banco | `coletor/ingestao.py` chamando `skill/.../base_emplacamentos.py atualizar` |
| 6. Agendamento | `buscador/agenda.py` |
| 7. Backend | `portal/app.py`, `portal/dados.py` |
| 8. Frontend | `portal/static/*` |
| 9. Autenticação | `portal/app.py` (`exigir_login`, `/api/login`), `portal/seguranca.py` |
| 10. API | as rotas `/api/*` de `portal/app.py` |
| 11. MCP | **não existe** [INEX] |

**Testes [REPO]:** 234 funções de teste. A suíte completa passou no commit `45bab9f` (193 testes sem o robô e 12 de
exportação rodados localmente; a CI rodou tudo e passou). A cobertura percentual não é medida [NV].

---

## 5. Inventário Docker

**Projeto Compose `agenteemplacamentos`**, em `/docker/agenteemplacamentos/docker-compose.yml` na VPS. O caminho é o que
o painel da Hostinger gerencia [PROD 09/12 19:47].

| Contêiner | Imagem | Usuário | Rede | Portas | Volumes | Limites | Restart | Health | Estado [PROD 10/12 00:16] |
|---|---|---|---|---|---|---|---|---|---|
| `preparar` | `:latest` | 0:0 (só a capability `CHOWN`) | none | nenhuma | dados, entrada, diagnostico, segredos | n/a | `no` | n/a | Exited (0); faz o chown e sai |
| `coletor` | `:latest` | 10001 | **none** | nenhuma | dados (rw), entrada (rw) | 512 MB, 0,5 CPU, 64 pids | unless-stopped | `python -m coletor --saude` | Up, healthy, 13 MB |
| `buscador` | `:buscador` | 10001 | `agenteemplacamentos_saida` | nenhuma | segredos:ro, diagnostico, entrada | **768 MB**, 0,75 CPU, 256 pids, shm 256 MB, tmp 256 MB | unless-stopped | nenhum | Up; **727 MB / 768 MB (94,7%)** durante a coleta |
| `portal` | `:latest` | 10001 | `agenteemplacamentos_net` | **127.0.0.1:18765→8765** | dados:ro, diagnostico:ro, volume `agenteemplacamentos_auditoria`:/logs | 256 MB, 0,5 CPU, 128 pids | unless-stopped | GET `/api/saude` | Up, healthy, 36 MB |

- Todos os contêineres rodam com `read_only: true`, `cap_drop: ALL` e `no-new-privileges` [PROD].
- **Bind mounts:** `/opt/agenteemplacamentos/{dados,entrada,diagnostico,segredos}`.
- **Redes:** `agenteemplacamentos_net` (portal) e `agenteemplacamentos_saida` (buscador). São redes próprias e nenhum outro
  projeto está nelas [PROD].
- **Volume órfão:** `agenteemplacamentos_logs`, de uma versão antiga, sem uso [INF a partir do histórico da sessão].

**Imagens e versões [REPO][PROD]:**
- Tags mutáveis: `ghcr.io/sizervincio-cyber/agenteemplacamentos:latest` e `:buscador`.
- Tags imutáveis por commit: `:<sha7>` e `:buscador-<sha7>`.
- Em produção desde 10/12 00:15 UTC: imagens do commit `45bab9f`. A CI daquele push terminou com sucesso, e a implantação
  puxou as tags logo depois [PROD].

**Como se implanta hoje [PROD]:**
- `vps_docker_create`, com o conteúdo do compose e o environment, quando o compose muda.
- `vps_docker_update` (pull + up), quando só as imagens mudam.
- Os valores sensíveis do environment do projeto ficam guardados na Hostinger e não no git: `PORTAL_SENHA_HASH_B64` e
  `PORTAL_SEGREDO`.

**Rollback:**
- Trocar a tag no compose para `:<sha7>` e `:buscador-<sha7>` e reimplantar [REPO].
- Não há rollback automatizado [INEX].

**Risco de CI [REPO] (corrigido em 10/12):** os testes rodam em push de qualquer branch (`branches: ["**"]`), mas o passo
"Publicar no GHCR" só roda na branch padrão do repositório ou em `main`
(`if: github.ref == ... default_branch || ... main`). Hoje a branch padrão é `claude/admiring-hypatia-29b9z5`. Uma branch
experimental **não** publica imagem. A versão anterior deste documento dizia o contrário, e estava errada. O risco que
permanece: a branch padrão não tem proteção, e o compose usa tags mutáveis (`:latest`, `:buscador`) em vez de digest.
Um push numa branch experimental vira a imagem que a próxima implantação puxa.

---

## 6. Infraestrutura da VPS

| Item | Valor | Selo |
|---|---|---|
| VM | id 1879027, plano **KVM 1**, hostname `srv1879027.hstgr.cloud`, criada em 04/08/2026 | [PROD 09/12 19:05] |
| CPU / RAM / disco | **1 vCPU, 4 GB RAM, 50 GB** | [PROD] |
| IP | IPv4 2.25.95.244, mais um IPv6 | [PROD] |
| SO | Ubuntu 24.04 with Docker | [PROD] |
| Firewall da Hostinger | `firewall_group_id: null` (nenhum grupo de firewall da Hostinger aplicado) | [PROD] |
| Firewall do Linux (ufw/iptables) | não consultado | [NV] |
| Chaves SSH de root | 6 chaves autorizadas, de pessoas e ferramentas diferentes (inclusive de outros projetos) | [PROD 09/12 19:31] |
| Uso real de RAM, CPU e disco da VM | não consultado (`free`, `df`, métricas) | [NV] |
| Backup ou snapshot da VM pela Hostinger | não consultado | [NV] |
| Domínio do projeto | nenhum configurado no compose nem no código | [REPO]; DNS [NV] |
| Certificado TLS do projeto | inexistente | [INEX no projeto] |

**Projetos que dividem a VPS [PROD 09/12 19:47]:**

| Projeto | Contêineres | Portas publicadas no host |
|---|---|---|
| `agenteemplacamentos` | portal, coletor, buscador, preparar | `127.0.0.1:18765` |
| `alfredo` | api (uvicorn), web (Caddy) | nenhuma publicada |
| `quantica-fleet` | app (Caddy embutido, porta de admin 2019), postgres 18, redis 8, queue, scheduler, 2 builders parados | **`0.0.0.0:80`** |
| `radardispensa` | caddy, radar | **`0.0.0.0:443`** |
| `torre` | api, postgres 16, atualiza-dados, **`torre-mcp`** | nenhuma publicada |

Conclusões:
- **Portas 80 e 443 já têm dono:** a 80 é do `quantica-fleet` e a 443 do `radardispensa` [PROD]. Um segundo proxy no
  host não consegue ouvir nelas. Publicar este portal por HTTPS exige uma de três coisas: entrar no proxy de outro projeto,
  consolidar um proxy comum ou usar um túnel de saída (seção 18).
- **Memória:** são cerca de 13 contêineres, entre eles 2 PostgreSQL, 1 Redis e um Chromium, em 4 GB e 1 vCPU [PROD]. Sem
  `free -h` e `docker stats` de todos os projetos [NV], **não é seguro recomendar subir o limite do robô**. Subir de 768 MB
  para 1 GB só depois de medir a folga real durante a coleta.
- **Reinicialização:** a política `unless-stopped` e o evento de 09/12 às 23:57 UTC, em que tudo voltou sozinho, indicam
  que o projeto sobrevive a um restart do Docker [PROD]. Um reboot completo da VM não foi testado [NV].
  - O `preparar` (restart `no`) não roda de novo num boot, mas não faz falta: as permissões já ficam gravadas no disco [INF].
  - O agendador é idempotente por dia, pelo `agenda.json`. Um reinício não faz o robô rodar a mais [REPO].

---

## 7. Esquema do banco

**Motor e local [REPO][PROD]:**
- SQLite, no arquivo `/opt/agenteemplacamentos/dados/emplacamentos.db` (bind mount `/dados`).
- O esquema é criado pela skill (`base_emplacamentos.py`, linhas 113 a 121).

| Tabela | Colunas | Chaves e índices |
|---|---|---|
| `emplacamentos` | `chave TEXT PRIMARY KEY`, `primeira_carga TEXT`, `atualizado_em TEXT`, **mais uma coluna TEXT por coluna do Excel**, com o nome normalizado (ex.: `data_emplacamento`, `chassi`, `placa`, `marca`, `modelo`, `segmento`, `cnpj_...`) | só a PK; nenhum índice secundário [REPO] |
| `colunas` | `ordem INTEGER PK`, `sql TEXT UNIQUE`, `original TEXT` | liga o nome no SQL ao cabeçalho original do Excel |
| `emplacamentos_historico` | `id INTEGER PK AUTOINCREMENT`, `chave`, `dados` (JSON da versão anterior), `substituido_em` | versão anterior de cada linha alterada |
| `execucoes` | `id INTEGER PK AUTOINCREMENT`, `tipo`, `quando`, `resumo` (JSON) | histórico de cargas e pulos |
| `config` | `k TEXT PK`, `v TEXT` | chave da base, espelho, conferir_card, manter_backups |

**Colunas reais de produção:**
- O cabeçalho do export visto nas telas é: DATA EMPLACAMENTO, CHASSI, PLACA, COD MODELO, MODELO, MARCA, SEGMENTO,
  SUBSEGMENTO, TRAÇÃO, POTÊNCIA, MOTORIZAÇÃO, COMBUSTIVEL, CNPJ CONCESSIONARIO EMPLACAMENTO, entre outras [PROD, mapa
  ETAPA de 09/12].
- O esquema materializado no arquivo de produção (`PRAGMA table_info`) **não foi lido** [NV].
- **Município e UF:** o portal procura essas colunas por apelido (`portal/dados.py`, ALIASES). Se o export não tiver essas
  colunas, os filtros correspondentes ficam indisponíveis [REPO]; a presença delas em produção está [NV].

**Regras de escrita [REPO]:**
- **Chave:** `CHASSI` por padrão, configurável na primeira carga.
- **Linha nova:** é inserida e recebe `primeira_carga`.
- **Linha existente com valor diferente:** a versão anterior vai para `emplacamentos_historico` e a linha é atualizada.
- **Linha que sumiu do export:** **nunca é apagada.** A base é cumulativa.
- **Arquivo recusado:** se o total do arquivo diferir do card (`esperado`), ou se o cabeçalho ou a chave forem inesperados,
  a carga é **abortada sem gravar nada**, e o arquivo vai para `entrada/rejeitados/` com o erro.

**Publicação e concorrência [REPO]:**
- A carga trabalha numa cópia.
- Ela grava e confere um backup (`dados/backups/`, retenção padrão de 30) antes de publicar.
- A troca final é feita por `os.replace`, de forma atômica.
- O portal abre o arquivo em `mode=ro` a cada consulta. Quem já está lendo continua no arquivo anterior, e não há lock de
  escrita sobre os leitores.
- **Leitura concorrente durante a gravação é segura por construção** [REPO]. Teste de carga com vários usuários: [NV].

**Os 24.103 registros:**
- 24.103 é o card "QUANTIDADE DE REGISTROS" do Power BI. Ele mede o universo filtrado: período de 01/08/2021 a
  08/12/2026, com os pré-filtros "Apenas PJ e PF | Caminhão | Segmentos Pesados e Semi-Pesados" e "Chassis Enriquecidos =
  SIM" [PROD].
- A skill exige que o arquivo baixado tenha exatamente esse total [REPO].
- O total da base pode ficar **acima** de 24.103 com o tempo, porque a base guarda linhas que saírem da janela do BI [REPO].
- O total atual da base em produção: [NV].

**Datas [REPO] (corrigido em 10/12; risco residual baixo):**
- A skill grava como ISO (`AAAA-MM-DD`) quando a célula do Excel é data.
- Se a célula vier como texto exatamente `dd/mm/aaaa`, a skill também converte para ISO (`_valor`, linha 87). A versão
  anterior deste documento dizia que o texto ficava como veio, e estava errada. Há teste que prova isso com a própria skill.
- O filtro de período do portal compara `substr(col,1,10)` com `AAAA-MM-DD`. Só formatos fora do padrão (ex.: `d/m/aaaa`
  ou data com hora em texto) ficariam de fora.
- O formato real em produção continua [NV], mas a chance de problema caiu muito.

**Exportação CSV do portal [REPO]:**
- Corta em `PORTAL_LIMITE_EXPORT` (5.000) linhas. Desde 10/12 o corte não é mais silencioso: o arquivo vem com
  `PARCIAL_<exportadas>_de_<total>` no nome, a resposta traz `X-Truncado`, `X-Total-Registros` e `X-Exportadas`, e a
  auditoria registra `truncado`.
- Limite de 6 exportações por minuto.
- Filtro padrão `carga=ultima`: sem `carga=todas`, "Novos" e o CSV mostram **só as linhas da última carga**, não o ano
  inteiro.

**Backup:**
- Backups locais verificados em `dados/backups/`, mais o bruto de cada export em `dados/exports/` [REPO].
- Ficam **no mesmo disco da VPS**. Não há cópia fora do servidor [INEX no projeto].
- O backup da VM pela Hostinger está [NV].

**Crescimento:**
- Na ordem de 5 mil linhas por ano, a julgar pelos 24.103 em cerca de 5,3 anos [INF].
- Cada carga com mudança gera um backup do tamanho da base, com retenção de 30 [REPO].
- O tamanho atual do arquivo e dos backups está [NV].

---

## 8. Fluxo operacional do robô

| Etapa | Como funciona | Selo |
|---|---|---|
| Agenda | Às 08:30 em Brasília (UTC-3 fixo). No máximo 2 rodadas por dia, com 1 h de espaço; um sucesso encerra o dia. `BUSCADOR_AO_INICIAR=1` roda ao subir se ainda não houve rodada no dia. `BUSCADOR_FORCAR=<código>` roda uma vez por código. Estado em `diagnostico/agenda.json` | [REPO] |
| Login | Uma tentativa por rodada. Para se houver captcha. A senha nunca aparece em log, foto ou imagem | [REPO][PROD] |
| Sessão | Contexto novo do Chromium a cada rodada (sem sessão persistida). Cada nova tentativa abre aba nova, com token novo do Power BI, reaproveitando os cookies | [REPO] |
| Navegação | ☰ (visual-image "Indicador") → EXPORTAR EXCEL | [PROD] |
| Validação antes de baixar | Lê os cards, esperando até 60 s. Aborta se o pré-filtro ou o "Chassis Enriquecidos" diferirem | [REPO][PROD] |
| Exportação | Passa o mouse na tabela → três pontos → Exportar dados → "Dados com layout atual" → Exportar. Os dois cliques são confirmados, com 4 métodos (normal, teclado, JS, forçado) | [REPO][PROD: funcionou com o método normal em 10/12 00:19] |
| Retentativa | Aba nova e mais uma tentativa; depois "Dados resumidos"; depois desiste. Não repete em caso de pré-filtro, leitura, login, formato ou capacidade | [REPO] |
| Indisponibilidade | "A capacidade não está disponível" (Power BI do site) para a rodada na hora. Visto em 09/12 a partir de cerca de 20:17 de Brasília | [PROD] |
| Exportação duplicada | Nunca clica de novo depois de confirmar. O xlsx só aparece na pasta inteiro (arquivo `.parcial`, depois renomeação) | [REPO] |
| Entrega | Sidecar `.xlsx.json` (esperado, fonte_atualizada, periodo), depois o `.xlsx` | [REPO][PROD] |
| Carga | O coletor espera o arquivo ficar estável por 60 s e chama a skill. Em 10/12 00:21: ok | [PROD] |
| Logs | stdout do contêiner (linhas `EXPORTACAO`, `CLIQUES`; `ETAPA` na falha), `diagnostico/ultima_exportacao.json`, fotos `*.png` desfocadas | [REPO][PROD] |
| Alertas | **inexistentes** (nem e-mail nem push). O usuário vê o resultado só no portal ou nos logs | [INEX] |

Há três horários diferentes, e convém não confundi-los:
- **Atualização da fonte** no Power BI (card "ÚLTIMA ATUALIZAÇÃO", 02/12/2026 na última leitura).
- **Horário da coleta** (`agenda.json`, `ultima_rodada`).
- **Horário da gravação** na base (`execucoes.quando` e `primeira_carga`).

---

## 9. Inventário de APIs (portal)

Todas as rotas abaixo, exceto `saude` e `login`, exigem o cookie de sessão `portal_sessao` [REPO].

| Rota | Método | O que devolve | Reaproveitável no MCP? |
|---|---|---|---|
| `/api/saude` | GET | ok | healthcheck |
| `/api/login`, `/api/logout` | POST | sessão | não (cookie de navegador) |
| `/api/painel` | GET | totais, frescor, alertas, saúde | sim (`get_database_status`) |
| `/api/filtros` | GET | valores distintos dos filtros | sim (`get_available_filters`) |
| `/api/novos` | GET | linhas mascaradas, paginadas (até 200 por página); filtros `carga, marca, modelo, uf, municipio, de, ate, q` | sim, com cuidado (`search_registrations`) |
| `/api/mercado` | GET | ranking por `marca, modelo, uf, municipio`, com comparação de períodos | sim (`get_market_share`, `get_brand_ranking`) |
| `/api/serie` | GET | série mensal por dimensão | sim (`get_monthly_registrations`) |
| `/api/alteracoes` | GET | histórico de alterações | sim (auditoria) |
| `/api/coletor`, `/api/execucoes`, `/api/robo` | GET | status do coletor, cargas, robô | sim (`get_last_collection`, `get_collection_health`) |
| `/api/robo/foto/{nome}` | GET | foto PNG desfocada | não |
| `/api/revelar/{id}` | POST | linha sem máscara (auditado, 30 por minuto) | **não expor** |
| `/api/exportar.csv` | GET | CSV mascarado, até 5.000 linhas | não para IA |

**Controles de segurança do portal [REPO]:**
- Senha única com hash pbkdf2-sha256.
- Cookie assinado `SameSite=strict`, sessão de 8 h, `https_only` só se `PORTAL_COOKIE_SEGURO=1`.
- Limites por IP:
  - 240 requisições por minuto;
  - login: 5 tentativas a cada 15 minutos;
  - revelar: 30 por minuto;
  - exportar: 6 por minuto.
- Cabeçalhos: CSP restrita, `X-Frame-Options: DENY`.
- Sem CORS (não há middleware) e sem OpenAPI ou Swagger (`docs_url=None`, `openapi_url=None`).
- Auditoria obrigatória de "revelar" e "exportar" no volume `/logs`.
- O SQL é montado só com nomes de coluna validados (`^[a-z0-9_]+$`) e valores parametrizados.

**Mascaramento [REPO]:** chassi, contatos, endereço, razão social e e-mail vão mascarados. **Placa e CNPJ ficam abertos**, por
decisão do usuário.

**Por que hoje é preciso o túnel [PROD][REPO]:**
- O Docker publica a porta 8765 do portal só em `127.0.0.1:18765` da VPS. Nada escuta no IP público.
- O túnel foi adotado **por segurança**: não há HTTPS, domínio nem identidade por usuário, e há dado pessoal na base.
- O frontend e o backend estão, sim, hospedados na VPS. O backend já é uma API JSON reutilizável.
- O portal pode ir para HTTPS **sem alterar o núcleo**. Bastam um proxy ou túnel na frente e `PORTAL_COOKIE_SEGURO=1`.

---

## 10. Estado atual do MCP

- **No projeto: inexistente** [INEX]. Não há SDK, servidor, transporte nem ferramentas no repositório.
- **Na mesma VPS existe `torre-mcp`**, do projeto `torre` [PROD 09/12]. Ele é um precedente útil, mas sua exposição e
  autenticação estão [NV], e ele pertence a outro projeto.
- **O que pode ser reaproveitado [REPO]:** a classe `portal.dados.Base` já tem as consultas, os filtros validados e o
  mascaramento. Um servidor MCP pode importá-la e abrir a base em `mode=ro`, montando `/dados:ro`, sem duplicar regra de
  negócio.

**Compatibilidade com clientes de IA (requisitos externos, a confirmar na hora de implementar):**

| Cliente | O que se sabe | Selo |
|---|---|---|
| ChatGPT | Conector MCP remoto pelo "Developer mode". Exige URL **HTTPS pública**. Transportes citados: SSE e Streamable HTTP. Autenticação: **OAuth ou nenhuma** (bearer fixo é relatado como não suportado). A disponibilidade por plano tem fontes conflitantes (Plus, Pro, Business, Enterprise, Edu; leitura e escrita variam). A página oficial da OpenAI não carregou nesta sessão | [DOC terceiros] |
| Claude (claude.ai e apps) | MCP remoto com Streamable HTTP (SSE em descontinuação). Autenticação suportada: `none`, OAuth com DCR ou CIMD, credenciais de cliente, e **cabeçalho estático (API key ou bearer)**. Não aceita `client_credentials`. Callback `https://claude.ai/api/mcp/auth_callback`. Conecta a partir da nuvem da Anthropic | [DOC oficial, claude.com/docs/connectors/building/authentication] |
| Muse da Meta ("Xará") | Guias de terceiros dizem que o Muse aceita "Add custom connector" com URL de MCP remoto. Não houve confirmação em documentação oficial da Meta; transporte e autenticação estão [NV] | [DOC terceiros][NV] |
| Outros clientes MCP | Streamable HTTP + OAuth 2.1 é o denominador comum mais seguro | [INF] |

**Consequência de desenho [INF]:**
- Para servir ChatGPT, Claude e Muse com o **mesmo** servidor, ele precisa de HTTPS público e de **OAuth 2.1 com discovery**
  (`/.well-known/oauth-protected-resource` e um servidor de autorização com DCR).
- Um bearer fixo atende só o Claude.
- Um servidor sem autenticação está fora de questão, porque a base tem placa e CNPJ.

---

## 11. Diagrama da arquitetura real (comprovada)

```mermaid
flowchart LR
  subgraph EXT[Internet]
    BI[bi-scania.com.br<br/>Power BI Embedded]
    GH[GitHub Actions]
    GHCR[(ghcr.io<br/>imagens públicas)]
    HAPI[API Hostinger]
  end
  subgraph VPS[VPS KVM 1 · 1 vCPU · 4 GB · Ubuntu 24.04]
    subgraph P[Projeto agenteemplacamentos]
      BUS[buscador<br/>Playwright/Chromium<br/>768 MB]
      COL[coletor<br/>rede: none]
      POR[portal<br/>FastAPI + SPA]
      PRE[preparar<br/>chown e sai]
    end
    ENT[/entrada/]
    DIAG[/diagnostico/]
    DADOS[(dados/emplacamentos.db<br/>+ backups + exports)]
    SEG[/segredos/bi.env ro/]
    LO[127.0.0.1:18765]
    OUT[outros projetos:<br/>quantica :80 · radardispensa :443<br/>alfredo · torre com torre-mcp]
  end
  USER[Usuário<br/>PC com túnel SSH]
  CLAUDE[Sessão Claude<br/>só implantação e observação]

  SEG -->|ro| BUS
  BUS -->|HTTPS login + export| BI
  BUS -->|xlsx + sidecar, rename atômico| ENT
  BUS -->|estado + fotos| DIAG
  ENT -->|a cada 60 s| COL
  COL -->|skill: valida, backup, os.replace| DADOS
  DADOS -->|ro| POR
  DIAG -->|ro| POR
  POR --> LO
  USER -->|ssh -L 8765:127.0.0.1:18765| LO
  GH --> GHCR -->|pull| P
  CLAUDE --> HAPI -->|compose up / logs| P
```

## 12. Diagrama da arquitetura pretendida (possível, não implementada)

```mermaid
flowchart LR
  subgraph Clientes
    CEL[Celular / navegador]
    GPT[ChatGPT<br/>Developer mode]
    CLA[Claude<br/>custom connector]
    MUSE[Meta Muse<br/>custom connector]
  end
  subgraph Borda[Borda gerenciada]
    TUN[Túnel de saída<br/>ex.: Cloudflare Tunnel]
    AUTH[Autenticação na borda<br/>SSO/OTP p/ humanos<br/>OAuth 2.1 p/ MCP]
  end
  subgraph VPS[VPS atual]
    CFD[cloudflared<br/>contêiner, sem porta publicada]
    POR[portal<br/>inalterado no núcleo<br/>cookie seguro]
    MCP[mcp-emplacamentos<br/>contêiner novo, somente leitura<br/>reaproveita portal.dados.Base]
    DADOS[(emplacamentos.db ro)]
    BUS[buscador + coletor<br/>inalterados]
  end
  CEL --> TUN
  GPT --> TUN
  CLA --> TUN
  MUSE --> TUN
  TUN --> AUTH --> CFD
  CFD --> POR
  CFD --> MCP
  POR -->|ro| DADOS
  MCP -->|ro| DADOS
  BUS --> DADOS
```

---

## 13. Matriz de riscos

| # | Risco | Prob. | Impacto | Evidência | Mitigação sugerida |
|---|---|---|---|---|---|
| R1 | Falta de memória na VPS (OOM do Chromium ou de outro projeto) durante a coleta | Média | Alto | buscador a 94,7% de 768 MB; 4 GB para cerca de 13 contêineres [PROD] | medir `free -h` e `docker stats` na coleta; só então ajustar limites |
| R2 | Expor o portal com senha única e sem HTTPS | Alta, se exposto como está | Alto (LGPD, dados comerciais) | código [REPO] | autenticação na borda e identidade individual; HTTPS; cookie seguro |
| R3 | Conflito com os proxies de outros projetos nas portas 80 e 443 | Alta | Médio (derruba outro projeto) | portas [PROD] | túnel de saída, sem mexer no Caddy alheio |
| R4 | Backup só no mesmo disco | Média | Alto | `dados/backups` local [REPO]; snapshot da VM [NV] | cópia externa diária, cifrada |
| R5 | Branch padrão sem proteção e compose com tags mutáveis (a publicação já é restrita à branch padrão) | Baixa | Alto | `imagem.yml` [REPO] | proteger a branch padrão; fixar `:<sha7>` ou digest no compose |
| R6 | Mudança na tela do Power BI quebra o robô | Média | Médio (a base para de atualizar, sem corromper) | histórico de 09/12 [PROD] | alerta ativo em caso de falha; já existem fotos e o log `CLIQUES` |
| R7 | Indisponibilidade de capacidade do Power BI do site | Média | Baixo (pula o dia) | 09/12 à noite [PROD] | 2 rodadas pela manhã [REPO] |
| R8 | Ausência de alertas | Alta | Médio | [INEX] | e-mail ou push no resultado de cada rodada |
| R9 | Data em formato fora do padrão (não `dd/mm/aaaa` nem ISO) fica fora do filtro de período | Baixa | Baixo | a skill já converte `dd/mm/aaaa` [REPO] | conferir o formato em produção |
| R10 | CSV cortado em 5.000 linhas | Baixa | Baixo | corrigido em 10/12: o corte é sinalizado [REPO] | paginação, se for preciso exportar mais |
| R11 | Root compartilhado (6 chaves SSH, vários projetos) | Média | Alto | [PROD] | revisar as chaves; usuário de deploy sem root |
| R12 | Prompt injection e exfiltração via MCP | Média | Alto | futuro | ferramentas fechadas, sem SQL livre, limites de linhas, máscara, auditoria |
| R13 | Licença e contrato da fonte (bi-scania) sobre coleta e redistribuição | [NV] | Alto | não há documento no repositório | validação jurídica antes de abrir para terceiros |

---

## 14. Dependências externas

| Dependência | Para quê | Se cair |
|---|---|---|
| bi-scania.com.br + Power BI (Microsoft) | fonte dos dados | o dia é pulado; a base fica intacta |
| ghcr.io + GitHub Actions | imagens | não dá para implantar; o que já roda continua |
| Hostinger (VPS e API) | hospedagem; implantação pelo Claude | tudo para (VPS) ou só a implantação remota para (API) |
| Conector Hostinger no Claude | implantar e observar a partir do Claude | **nada de produção depende dele** [PROD: o robô rodou sem sessão] |
| Sessão do Claude | desenvolvimento | nada de produção depende dela |
| Computador do usuário | hoje, só para o túnel SSH de acesso ao portal | o portal fica inacessível; a coleta continua |

---

## 15. Evidências verificáveis

| Evidência | Onde |
|---|---|
| Rodada real com sucesso | log do buscador em 10/12 00:19:08 UTC: `EXPORTACAO ok=True ... esperado=24103 fonte_atualizada=02/12/2026 arquivo=emplacamentos_20261210_001534.xlsx tentativas=1:ok` |
| Carga real | log do coletor em 10/12 00:21:19 UTC: `{'resultado': 'ok', 'processados': 1, 'erros': 0, 'aguardando': 0}` |
| Contêineres, imagens e consumo | `vps_docker_containers` em 10/12 00:16 UTC |
| Compose implantado | `vps_docker_get` em 10/12, logo antes da implantação das 00:15 UTC (igual a `deploy/docker-compose.yml`, com `BUSCADOR_FORCAR` atualizado) |
| VM: plano, recursos, SO e firewall | `vps_virtual-machines_list` em 09/12 19:05 UTC |
| Projetos e portas da VPS | `vps_docker_list` em 09/12 19:47 UTC |
| Reinício automático | logs de 09/12 23:57 UTC, sem implantação correspondente |
| Código | commit `45bab9f`; arquivos citados nas seções 4 a 9 |

---

## 16. Lacunas de informação

O que falta, e o comando somente leitura que resolve cada item (rodar com SSH na VPS):

| Lacuna | Comando |
|---|---|
| RAM, swap e disco reais | `free -h`, `df -h`, `docker stats --no-stream` (com todos os projetos) |
| Portas abertas e firewall | `ss -lntup`, `ufw status verbose`, `iptables -S` |
| Esquema e totais reais da base | `docker exec -i agenteemplacamentos-portal python -` com `PRAGMA table_info` e contagens (roteiro já entregue ao usuário) |
| Formato das datas em produção | o mesmo roteiro (linha "formato da data") |
| Tamanho da base e dos backups | `du -sh /opt/agenteemplacamentos/dados/*` |
| Snapshot da VM | painel da Hostinger, em backups |
| DNS e domínios disponíveis | registrador ou painel de DNS do usuário |
| Como `torre-mcp` está exposto | `docker inspect torre-mcp-1` (redes e labels), sem imprimir o env |
| Muse: requisitos oficiais | documentação oficial da Meta |
| ChatGPT: plano do usuário e Developer mode habilitado | conta do usuário |
| Licença de uso dos dados da fonte | contrato com o provedor do BI |

---

## 17. Respostas do Red Team

1. **O que está online?** Na VPS, 24 horas por dia: robô, agendador, coletor, base e portal [PROD]. "Online para o
   usuário", porém, só via túnel.
2. **O que depende do computador do usuário?** Só o acesso ao portal (o túnel). A coleta e a carga não dependem [PROD].
3. **O que depende só da VPS?** Todo o resto.
4. **O que depende do Power BI?** Só a atualização diária. Sem ele, a base fica parada, mas íntegra.
5. **O que existe só no código?** A F6 (identidade por CNPJ, `portal/identidade.py`) e as fases de canais, RFM e heatmap
   da `BI_ESPECIFICACAO.md`, que não existem [REPO]. O script `deploy/enviar_snapshot.sh` é legado e não é usado.
6. **O que pode falhar após reinicialização?** Um reboot da VM está [NV]. Restart do Docker: comprovado que volta [PROD].
   Ponto de atenção: se o Docker não subir no boot, nada sobe; o template "with Docker" normalmente habilita o serviço [INF].
7. **O que pode causar perda de dados?** Perda do disco da VPS (o backup é local) ou um `docker compose down -v` que apague o
   volume de auditoria. A base fica em bind mount e não sai com `down -v` [INF].
8. **O que impede vários usuários?** Senha única, sem identidade por usuário, e limites por IP. Tecnicamente, o
   Uvicorn com 1 worker atende poucos usuários simultâneos sem problema [INF].
9. **Leitura concorrente com gravação?** Sim, por troca atômica do arquivo [REPO].
10. **Risco de exposição comercial?** Sim: placa e CNPJ abertos, e há uma rota que revela a linha inteira. Isso pede
    controle de acesso individual antes de qualquer exposição.
11. **Precisa migrar o banco?** Não, pelo volume e padrão de acesso atuais [INF]. Reavaliar se vierem escrita concorrente
    (revisão de vínculos), muitos usuários ou mais de algumas centenas de milhares de linhas.
12. **MCP como serviço isolado?** Sim: contêiner próprio, `/dados:ro`, rede própria, reaproveitando `portal.dados` [REPO].
13. **Dependência oculta da Hostinger ou do Claude?** Não para rodar. Sim para implantar do jeito atual: sem o conector,
    a implantação precisa de SSH ou do painel da Hostinger.
14. **Funciona sem sessão do Claude?** Sim [PROD].
15. **Como provar autonomia?**
    - Desligar o PC e não abrir o Claude.
    - No dia seguinte, conferir no portal ou nos logs: `EXPORTACAO ok=True` às 08:30 e uma linha nova em `execucoes`.
    - Repetir depois de um reboot da VM.

**Contestação ao prompt de auditoria recebido:**
- O prompt supõe que o "robô funcional" esteja comprovado. Está comprovado em **uma** rodada real (10/12). A rodada
  automática das 08:30 de 10/12 ainda não foi observada.
- Ele pede para comparar 24.103 com o "total acumulado". Como a base é cumulativa, a comparação certa é **arquivo do dia =
  card**. Essa conferência a skill já faz e bloqueia em caso de divergência.
- Ele lista "Muse (Xará)" como cliente MCP. Isso só tem fonte de terceiros. Não convém fechar arquitetura em cima disso
  sem a documentação oficial.

---

## 18. Alternativas técnicas de evolução (não implementadas)

**A. Acesso humano permanente (celular e navegador)**

| Opção | Como | Prós | Contras |
|---|---|---|---|
| **A1. Túnel de saída** (ex.: Cloudflare Tunnel + Access) | contêiner `cloudflared` no projeto, sem porta publicada; subdomínio do usuário; login por e-mail OTP ou SSO na borda | não toca nas portas 80 e 443 nem nos outros projetos; identidade por usuário; HTTPS gerenciado; o desligamento é só parar o contêiner | depende de um terceiro; DNS do domínio na Cloudflare; dado passa pela borda dele |
| A2. Entrar no Caddy do `radardispensa` (dono da 443) | site block novo apontando para o portal | sem terceiro | mexe em outro projeto; acoplamento; risco de derrubar o radardispensa |
| A3. Proxy comum consolidado | um proxy único na 443 para todos os projetos | arquitetura limpa | obra grande, mexe em todos os projetos |
| A4. VPN privada (ex.: Tailscale) | celular na rede privada | simples e muito seguro | não serve ChatGPT nem Muse (eles precisam de URL pública) |

**B. MCP**
- **B1 (recomendada):** contêiner `mcp` em Python com o SDK oficial do MCP, transporte **Streamable HTTP**, montando
  `/dados:ro`, reaproveitando `portal.dados.Base`, publicado pela mesma borda de A1.
- **Autenticação:** OAuth 2.1 com discovery e DCR, para servir ChatGPT, Claude e Muse. O servidor de autorização pode ser
  gerenciado (provedor de identidade), o que evita escrever OAuth à mão.
- **Ferramentas somente leitura, sem SQL livre** (tabela abaixo).

| Ferramenta | Fonte no código | Parâmetros | Retorno | Cuidados |
|---|---|---|---|---|
| `get_database_status` | `Base.painel()` | nenhum | totais, frescor, saúde | nenhum dado pessoal |
| `get_last_collection` / `get_collection_health` | `Robo.estado()`, `Base.coletor()`, `Base.execucoes()` | limite | rodadas e cargas | nenhum dado pessoal |
| `get_available_filters` | `Base.valores_filtros()` | nenhum | marcas, modelos, UF, municípios | até 500 valores por coluna |
| `get_market_summary` / `get_market_share` / `get_brand_ranking` | `Base.mercado()` | dimensão, período, top N, comparação | agregados | só agregados |
| `get_monthly_registrations` | `Base.serie_mensal()` | dimensão, período, top N | série | depende das datas ISO (R9) |
| `search_registrations` | `Base.novos()` | filtros, página, máximo de 50 linhas | linhas **mascaradas** | limite por chamada e por dia; auditoria; nunca `revelar` |
| `get_customer_history` / `get_purchase_recurrence` / `get_regional_market` | **não existem**; dependem da F6 (`identidade.py`) e de colunas de UF e município | CNPJ raiz, período | histórico agregado | CNPJ é dado comercial: exige escopo e auditoria |

**C. Higiene da plataforma (antes de expor qualquer coisa)**
- Proteger a branch padrão e fixar `:<sha7>` ou digest no compose (R5).
- Backup externo cifrado (R4).
- Alerta de falha do robô (R8).
- Medir a memória e decidir os limites (R1).
- Revisar as chaves SSH de root (R11).

**Ordem incremental sugerida:**
1. C (higiene).
2. A1 + identidade por usuário, com cookie seguro.
3. B1 com as ferramentas de agregados.
4. Linhas mascaradas.
5. F6, recorrência e clientes.

Cada passo com teste, implantação e rollback por tag de commit.

---

## 19. Arquivos que precisariam mudar (futuro)

| Mudança | Arquivos |
|---|---|
| Túnel e borda | `deploy/docker-compose.yml` (serviço `cloudflared` ou equivalente; o token fica em segredo montado, não no git); `docs/DEPLOY.md` |
| Cookie seguro atrás de HTTPS | env `PORTAL_COOKIE_SEGURO=1` (o código já suporta) |
| Identidade por usuário | `portal/app.py` (ler a identidade da borda ou implementar login próprio por usuário), `portal/seguranca.py`, testes |
| MCP | novo `mcp/` (servidor e ferramentas), `Dockerfile` (ou um `Dockerfile.mcp`), `deploy/docker-compose.yml`, `.github/workflows/imagem.yml`, `tests/test_mcp.py` |
| Datas | `portal/dados.py` (normalizar na leitura) ou a skill (vendorizada: **não editar**; normalizar fora dela) |
| CSV truncado | `portal/app.py` e `portal/static/app.js` (aviso) |
| Versão fixa na implantação | `deploy/docker-compose.yml` (tags `:<sha7>`); proteção da branch padrão no GitHub |
| Alertas | `buscador/agenda.py` (`ao_terminar`) mais um canal de notificação |
| Backup externo | serviço novo no compose, ou rotina no host |

---

## 20. Parecer conclusivo

- **Fundamento sólido.** A coleta e a base já são autônomas na VPS, e isso foi comprovado com uma rodada real de ponta a
  ponta em 10/12. O núcleo (robô, skill e camada de consultas) não precisa ser reconstruído.
- **O que falta é a camada de acesso:**
  - HTTPS e borda sem conflito de portas;
  - identidade por usuário;
  - servidor MCP somente leitura com OAuth;
  - higiene operacional: alertas, backup externo, versão fixa na implantação e medição de memória.
- **Restrições reais que o próximo arquiteto precisa respeitar:**
  - as portas 80 e 443 já são de outros projetos;
  - há 4 GB de RAM para 5 projetos;
  - a base tem dado pessoal e comercial;
  - a skill vendorizada não deve ser editada;
  - não existe `main` (a branch atual é a de produção).

### Tabela final

| Componente | Tecnologia | Localização | Porta | Estado | Evidência | Alteração necessária |
|---|---|---|---|---|---|---|
| VPS | Hostinger KVM 1, Ubuntu 24.04, 1 vCPU, 4 GB | 2.25.95.244 | 22 (SSH) [INF] | Rodando | [PROD 09/12] | medir RAM; revisar chaves SSH |
| Robô (buscador) | Python + Playwright 1.63 + Chromium | contêiner `agenteemplacamentos-buscador` | nenhuma (só saída) | **Funcional** | [PROD 10/12 00:19] | alerta de falha; limite de memória após medição |
| Agendador | `buscador/agenda.py` | dentro do buscador | n/a | Configurado (08:30 BRT); rodada automática ainda não observada | [REPO][PROD] | nenhuma |
| Coletor | Python + skill | contêiner `agenteemplacamentos-coletor` | nenhuma (rede none) | **Funcional** | [PROD 10/12 00:21] | nenhuma |
| Base | SQLite | `/opt/agenteemplacamentos/dados/emplacamentos.db` | n/a | Atualizada | [PROD][REPO] | backup externo; confirmar formato das datas |
| Backend/API | FastAPI | contêiner `agenteemplacamentos-portal` | 8765 interna → 127.0.0.1:18765 | Funcional, só local | [PROD][REPO] | identidade por usuário; cookie seguro |
| Frontend | SPA JS puro | servido pelo portal | idem | Funcional via túnel | [REPO] | aviso de CSV truncado |
| Autenticação | senha única pbkdf2 + cookie assinado | portal | n/a | Funcional | [REPO] | identidade individual (borda ou própria) |
| Proxy reverso / HTTPS | inexistente no projeto | n/a | 80/443 ocupadas por outros projetos | Ausente | [PROD][INEX] | túnel de saída (A1) |
| Domínio / DNS | inexistente no projeto | n/a | n/a | Ausente | [REPO]; DNS [NV] | subdomínio do usuário |
| MCP | inexistente | n/a | n/a | Ausente | [INEX] | contêiner novo, somente leitura, OAuth |
| CI/CD | GitHub Actions + GHCR | `.github/workflows/imagem.yml` | n/a | Funcional; publica só da branch padrão | [REPO] | proteger a branch padrão; tag fixa por commit no compose |
| Logs / monitoramento | stdout do Docker + `diagnostico/` + cartão do portal | VPS | n/a | Funcional, sem alerta | [PROD][REPO] | alertas |
| Backup | local, verificado, retenção de 30 | `dados/backups/` | n/a | Funcional, mesmo disco | [REPO] | cópia externa cifrada |
