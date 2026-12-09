# Runbook de operação

Duas rotinas independentes. Misturar as duas é o erro mais comum.

| Rotina | O que faz | Quem roda | Onde |
|---|---|---|---|
| **Ingestão** | exporta do site e grava na base | skill `atualizar-emplacamentos` | no **seu computador** (navegador logado) |
| **Portal** | só lê a base e mostra | `uvicorn` | no mesmo computador (padrão) |

O portal nunca escreve na base. Se o portal estiver fora do ar, a ingestão continua normal, e vice-versa.

## 1. Primeira vez

1. Instale: `python -m pip install -r requirements.txt`.
2. Faça a **primeira carga** com a skill, com você presente (a chave `CHASSI` vira definitiva).
   Siga a seção "Primeira carga" de `skill/atualizar-emplacamentos/SKILL.md`.
3. Configure o espelho do backup (recomendado, o painel avisa enquanto não existir):
   `python skill/atualizar-emplacamentos/scripts/base_emplacamentos.py config --dados DADOS --definir backup_espelho="<pasta na nuvem>"`.
4. Gere o hash da sua senha (pede no terminal, não aparece na tela):
   `python scripts/gerar_senha.py`. Mínimo 12 caracteres.
5. Suba o portal (ver abaixo).

## 2. Subir o portal

```bash
export PORTAL_DADOS=/caminho/para/DADOS            # pasta que contém emplacamentos.db
export PORTAL_SENHA_HASH='pbkdf2$...'              # saída do gerar_senha.py
export PORTAL_SEGREDO='<48+ caracteres aleatórios>' # assina o cookie de sessão
python -m uvicorn portal.app:app_do_ambiente --factory --host 127.0.0.1 --port 8765
```

- Sem `PORTAL_SENHA_HASH` ou `PORTAL_SEGREDO` o portal **não sobe**. Isso é proposital.
- Guarde `PORTAL_SEGREDO` fora do git (gerenciador de senhas). Trocá-lo derruba todas as sessões.
- Variáveis opcionais: `PORTAL_LOG_DIR` (auditoria, padrão `./logs`), `PORTAL_LIMITE_EXPORT` (padrão 5000),
  `PORTAL_COOKIE_SEGURO=1` (obrigatório atrás de HTTPS).
- Não use `--access-log` com um handler próprio que grave a URL: a busca por chassi/placa viaja na URL.
  O portal já corta a query string do log do uvicorn.

## 3. Rotina diária (ingestão)

> **No servidor** a atualização é automática: o `coletor` carrega qualquer export solto em `/opt/agenteemplacamentos/entrada/`
> (ver `docs/DEPLOY.md`). A rotina abaixo é a alternativa local, que depende do computador ligado.

Agendamento no Claude Code Desktop, conforme a seção "Agendamento" da `SKILL.md`:
**Scheduled > New task > Local**, frequência **Daily**, pasta de trabalho = a que contém `dados/`.

Instrução: `Use a skill atualizar-emplacamentos e siga a rotina diária. Se algo bloquear, relate em vez de improvisar.`

Limites: só roda com o aplicativo aberto, computador ligado e o Edge/Chrome com sessão ativa no site.
Se a máquina dormir no horário, roda uma vez ao voltar (até 7 dias de atraso).

## 4. Ler o painel

| Sinal | Significa | Ação |
|---|---|---|
| **Tudo em ordem** | base e backup íntegros, atualização recente | nada |
| **Atenção** | sem atualização há 3+ dias, ou a última execução foi "pulo" | ver Execuções; seção 5 |
| **Crítico** | base ou backup não conferem, ou 7+ dias sem atualizar | seção 6 |
| "Só existe a carga inicial" | ainda não houve segunda carga | normal no começo; "novos" só faz sentido depois |
| "sem espelho" | pasta espelho do backup não configurada | passo 3 da primeira vez |

## 5. Quando a ingestão pula ou falha

A tela **Execuções** mostra o motivo de cada pulo. Casos típicos (a skill já registra o motivo):

- **Fonte sem atualização**: o site não publicou dado novo. Normal, sem ação. A trava de 7 dias força nova leitura.
- **Login, MFA ou captcha**: entre no site no seu navegador e rode a skill de novo. A skill nunca digita senha.
- **Export falhou (token do Power BI expirado)**: a skill tenta uma vez numa aba nova. Falhou de novo: aguarde e rode manualmente.
- **Total diferente do card**: export truncado ou filtro diferente. Nada é gravado. Rode de novo uma vez.
- **"Alterados acima do normal" ou "export menor que o anterior"**: a fonte mudou. Relate, não "corrija" a mão.

Nunca edite `emplacamentos.db`, backups ou CSVs na mão.

## 6. Base ou backup não conferem (painel Crítico)

1. Pare o portal (ele só lê, mas evite consultar uma base suspeita).
2. `python skill/atualizar-emplacamentos/scripts/base_emplacamentos.py verificar --dados DADOS`
3. `base_integra: false` ⇒ `... restaurar --dados DADOS` (usa o último backup e guarda o estado danificado em `estado_anterior/`).
4. Rode `verificar` de novo; deve dar `ok: true`. Depois suba o portal.
5. Se também o espelho estiver ruim, restaure de `backups/` ou do espelho: `restaurar --arquivo <backup.db>`.

## 7. Segurança e LGPD

- Chassi, nome da empresa, endereço, telefones, celulares e e-mail saem **mascarados** (placa e CNPJ são abertos, por decisão do dono). "Ver completo" mostra um registro por vez, com limite por minuto,
  e grava no log de auditoria **só o número da linha** (nunca o dado).
- Auditoria: `logs/auditoria.jsonl` (login, falhas, revelações, exportações). Revise de tempos em tempos.
- Exportação CSV: mascarada, limitada (`PORTAL_LIMITE_EXPORT`) e registrada.
- Nunca versione `dados/`, `*.db`, `*.csv`, `.env`, `logs/` (o `.gitignore` já cobre).
- Trocar a senha: gere novo hash, atualize `PORTAL_SENHA_HASH`, reinicie. Trocar `PORTAL_SEGREDO` derruba as sessões.

## 8. Atualizar a skill vendorizada

A pasta `skill/` é cópia fiel. **Não edite.** Para adotar uma versão nova da skill:

1. Extraia o `.skill` em pasta nova e vazia (é um zip) e rode os testes dela numa cópia.
2. Substitua `skill/atualizar-emplacamentos/` inteira e regenere `skill/HASHES.sha256` (`sha256sum`).
3. `python scripts/verificar_skill.py` e `python -I -m pytest` precisam passar. Se o esquema do banco mudou, ajuste `portal/dados.py` com teste primeiro.
4. Commit separado, com a origem da versão na mensagem.

## 9. Deploy em servidor (decisão pendente, F5)

**Não feito e não aprovado.** O banco nasce no seu computador, então um servidor só enxerga uma **cópia**. Opções:

| Opção | Prós | Contras |
|---|---|---|
| **A. Local (padrão atual)** | zero exposição, dado não sai da máquina | só acessível nela |
| **B. Servidor com cópia cifrada do snapshot** | acesso de qualquer lugar | dado pessoal em nuvem; cópia atrasada; mais superfície de ataque |
| **C. Túnel privado para a máquina local** | sem copiar dado | máquina precisa estar ligada; depende do túnel |

Se for B: projeto Docker, rede, volumes, portas e domínio próprios (`agenteemplacamentos`); HTTPS obrigatório
(`PORTAL_COOKIE_SEGURO=1`); cópia unidirecional e cifrada do `.db`; nada compartilhado com outros projetos.
Só com aprovação por escrito.
