# Agente de Emplacamentos

Portal **somente leitura** para consultar e acompanhar os emplacamentos de caminhões,
construído sobre a base SQLite que a skill `atualizar-emplacamentos` já mantém.

Projeto isolado: não compartilha código, banco, rede, volumes, portas, domínio ou segredos
com nenhum outro sistema.

## Como as peças se encaixam

```
navegador logado (seu computador)
   └─ skill atualizar-emplacamentos  ──grava──▶  dados/emplacamentos.db
                                                      │ (somente leitura, mode=ro)
                                                      ▼
                                              portal (FastAPI + HTML)
```

- **Ingestão**: só pela skill (`skill/atualizar-emplacamentos/`), uma vez por dia, usando o
  navegador já logado. O portal **não faz login** no site-fonte e **não raspa** telas.
- **Portal**: abre o banco com `mode=ro` + `PRAGMA query_only`, nunca escreve nele.
- **Skill vendorizada** byte a byte, com SHA-256 conferido (`skill/HASHES.sha256`). Não editar.

## LGPD

A base tem placa e chassi de pessoas físicas.

- O repositório nunca contém dados reais (ver `.gitignore`). Os testes usam dados **sintéticos**,
  gerados pela própria skill em diretório temporário.
- Chassi, nome da empresa, endereço, telefones, celulares e e-mail vêm **mascarados** por padrão (placa e CNPJ aparecem abertos, por decisão do dono do portal). Ver o valor completo
  exige ação explícita, que fica registrada no log de auditoria (sem o dado).
- Exportação CSV é limitada e registrada.

## Rodar

```bash
python -m pip install -r requirements.txt
python scripts/verificar_skill.py            # confere os hashes da skill
python -I -m pytest                          # testes do portal (dados sintéticos)

export PORTAL_DADOS=/caminho/para/dados      # pasta que contém emplacamentos.db
export PORTAL_SENHA_HASH="$(python scripts/gerar_senha.py)"   # pede a senha no terminal
export PORTAL_SEGREDO="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
python -m uvicorn portal.app:app_do_ambiente --factory --host 127.0.0.1 --port 8765
```

Abra `http://127.0.0.1:8765`. Sem `PORTAL_SENHA_HASH` e `PORTAL_SEGREDO` o portal **não sobe**
(não existe modo sem login).

## Estrutura

| Pasta | Conteúdo |
|---|---|
| `skill/` | skill `atualizar-emplacamentos` vendorizada (não editar) + `HASHES.sha256` |
| `portal/` | leitura do banco, segurança, API e interface |
| `scripts/` | verificação dos hashes, geração do hash de senha |
| `tests/` | testes do portal, sempre com dados sintéticos |
| `docs/` | runbook de operação |

Ver `docs/RUNBOOK.md` para a rotina diária, o espelho do backup e o que fazer quando a
ingestão pula ou falha.
