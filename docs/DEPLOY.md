# Deploy na VPS (isolado)

Servidor: VPS Hostinger `1879027`, Ubuntu 24.04 com Docker, 1 CPU e 4 GB, **compartilhada** com os projetos
`alfredo`, `quantica-fleet`, `radardispensa` e `torre`. Este projeto não toca em nenhum deles.

## Desenho

| Decisão | Motivo |
|---|---|
| Projeto Compose `agenteemplacamentos` (rede, volume, contêiner e pasta próprios) | isolamento total |
| Escuta só em `127.0.0.1:18765` | as portas 80 e 443 já são de outros projetos; nada fica exposto na internet |
| Acesso por túnel SSH | HTTPS/cifrado sem domínio nem certificado novos |
| Imagem pronta no GHCR (sem `build` no Compose) | a API da Hostinger só aceita imagem pronta |
| Dados fora da imagem, em `/opt/agenteemplacamentos/dados` montada `:ro` | a imagem nunca carrega dado pessoal |
| Limites (portal 256 MB; coletor 512 MB, medido com export de 24,1 mil linhas × 54 colunas), 0,5 CPU, `read_only`, sem capabilities | servidor pequeno e compartilhado |

## Como a base é atualizada (sem depender do seu computador)

O serviço **`coletor`** roda no servidor, vigia `/opt/agenteemplacamentos/entrada/` a cada 60 s e aplica cada
export com a própria skill `atualizar-emplacamentos` (mesma validação, backup e publicação; a skill não é editada).

| Situação | O que o coletor faz |
|---|---|
| `.xlsx`/`.csv` novo, parado há 60 s ou mais (cópia terminou) | aplica com a skill, apaga da entrada e arquiva o bruto em `dados/exports/` |
| Skill recusa (total diferente do card, chave repetida, arquivo ilegível) | nada é gravado; o arquivo vai para `entrada/rejeitados/` com um `.erro.json`; o painel mostra "Atenção" |
| Base publicada danificada | restaura do último backup e tenta o arquivo de novo no ciclo seguinte |
| Dois processos ao mesmo tempo | só um roda (trava de arquivo) |
| Sem sinal por mais de 3 minutos | o painel em Execuções mostra "Parado" e o healthcheck do contêiner falha |

Metadados opcionais ficam num arquivo ao lado, `NOME.xlsx.json`, por exemplo
`{"esperado": 24103, "fonte_atualizada": "09/12/2026", "periodo": "01/08/2026 a 09/12/2026"}`. Com `esperado`, a skill
confere o total do export com o card da página e recusa se divergir.

**Primeira carga (ou envio manual).** No seu computador, copie um export para a entrada:

```bash
scp EXPORT.xlsx root@2.25.95.244:/opt/agenteemplacamentos/entrada/
```

Em até 2 minutos a base aparece no portal. Os serviços `preparar` (acerta o dono das pastas e termina), `coletor` e
`portal` sobem juntos no mesmo projeto Compose; o coletor não tem rede, porta nem login: só enxerga as duas pastas.

O envio por snapshot (`deploy/enviar_snapshot.sh`) continua disponível como plano B, mas não é mais necessário.

## Buscador (parte 2): o servidor baixar o export sozinho

Serviço **`buscador`**, imagem separada (tag `agenteemplacamentos:buscador`, Playwright). É o **único** com internet:
rede própria (`agenteemplacamentos_saida`, não enxerga o portal), sem porta e **sem acesso a `dados/`**. Só escreve em
`entrada/` (o arquivo baixado) e em `diagnostico/` (mapa, fotos desfocadas, estado da agenda).
A credencial **nunca** vai para o git, o chat ou a imagem: fica só em `/opt/agenteemplacamentos/segredos/bi.env`
(permissão 600), montada somente leitura. O robô recusa um arquivo legível por outros usuários.

**Criar a credencial (você, no terminal do VPS; a senha não aparece na tela nem fica no histórico):**

```bash
install -d -m 700 /opt/agenteemplacamentos/segredos
read -p "Usuario do bi-scania: " U; read -s -p "Senha: " S; echo
printf 'BI_USUARIO=%s\nBI_SENHA=%s\n' "$U" "$S" > /opt/agenteemplacamentos/segredos/bi.env
unset U S
chmod 600 /opt/agenteemplacamentos/segredos/bi.env
chown -R 10001:10001 /opt/agenteemplacamentos/segredos
```

**Rotina diária (automática).** O contêiner fica de pé (`python -m buscador agendar`) e, a partir de
`BUSCADOR_HORARIO` (08:30, Brasília), faz **uma** exportação por dia:

1. Login com **uma única tentativa** (captcha: para antes de digitar).
2. Ícone ☰ do canto superior direito do relatório → **EXPORTAR EXCEL**.
3. Lê os cards: `QUANTIDADE DE REGISTROS` (vira `esperado`), `ÚLTIMA ATUALIZAÇÃO`, `PERÍODO SELECIONADO`, pré-filtros e
   `Chassis Enriquecidos`. Pré-filtro diferente de `Apenas PJ e PF | Caminhão | Segmentos Pesados e Semi-Pesados` ou
   chassis ≠ `SIM`: **aborta sem baixar** (misturar recortes contamina a base).
4. Passa o mouse na tabela → três pontos → **Exportar dados** → **Dados com layout atual** → **Exportar**.
   Os dois cliques ("Exportar dados" e "Exportar") são **confirmados** (o diálogo abriu / a exportação começou). Se o
   clique normal não tiver efeito (o Power BI cobre o menu com uma camada que intercepta o mouse), tenta teclado,
   `element.click()` e clique forçado, nessa ordem, e nunca clica de novo depois de confirmar. A linha `CLIQUES` do log
   mostra o método que funcionou e, na falha, o motivo dado pelo navegador.
5. Grava `emplacamentos_AAAAMMDD_HHMMSS.xlsx.json` (esperado, fonte, período) e depois o `.xlsx` inteiro (rename
   atômico) em `entrada/`. O coletor valida o total contra o card e grava na base.

Falha do Power BI: aba nova (token novo) e mais uma tentativa; depois **Dados resumidos**; depois desiste sem escrever
nada. No máximo **2 rodadas por dia**, com 1 hora entre elas; após um sucesso, só no dia seguinte. `BUSCADOR_AO_INICIAR=1`
faz a primeira rodada logo ao subir (se ainda não houve rodada no dia). Rodada manual: troque o código em
`BUSCADOR_FORCAR` e reimplante; ela roda **uma vez** por código, mesmo acima do limite do dia.
Se o Power BI responder "A capacidade não está disponível" (lado do site), o robô para na hora, sem insistir.

Onde olhar: portal → **Execuções e saúde** → cartão **Robô do BI** (status e fotos desfocadas de cada tela); log do contêiner (linha `EXPORTACAO ok=... categoria=... esperado=...`; na falha, também o mapa `ETAPA`),
`diagnostico/agenda.json` (resumo da última rodada) e `diagnostico/ultima_exportacao.json`.
Diagnóstico avulso, sem exportar: `docker compose run --rm buscador python3 -m buscador diagnostico`.

## Acesso

```bash
ssh -N -L 8765:127.0.0.1:18765 root@2.25.95.244
```

Abra `http://127.0.0.1:8765`. Sem o túnel, a porta não responde.

## Variáveis (nunca no git)

| Variável | Como obter |
|---|---|
| `PORTAL_SENHA_HASH_B64` | `python scripts/gerar_senha.py --base64` (no seu computador; a senha não aparece) |
| `PORTAL_SEGREDO` | `python -c "import secrets;print(secrets.token_urlsafe(48))"` |

## Riscos que continuam

- **Dado pessoal em disco na VPS, sem criptografia em repouso.** Mitigar com disco cifrado ou enviando só colunas
  necessárias, se isso virar requisito.
- **Servidor compartilhado.** Quem tem root no servidor lê a base. Os outros projetos não têm acesso pela rede
  (rede própria), mas compartilham o mesmo host.
- **A cópia pode ficar atrasada** em relação à base local. O painel mostra a data da fonte.
- **Imagem pública no GHCR** (única forma de a Hostinger puxar sem login): contém só código, nunca dado nem segredo.
