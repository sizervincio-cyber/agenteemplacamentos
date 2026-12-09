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
| Limites 256 MB, 0,5 CPU, 128 processos, `read_only`, sem capabilities | servidor pequeno e compartilhado |

## O que o seu computador envia

A base nasce no seu computador. O servidor recebe só uma **cópia** (unidirecional, por SSH, cifrada em trânsito):

```bash
deploy/enviar_snapshot.sh /caminho/para/dados root@2.25.95.244
```

O script só envia se a skill disser `ok: true` (base íntegra e idêntica ao backup), grava via `rsync` (arquivo
temporário e renomeação, então o portal nunca lê arquivo pela metade) e escreve apenas em
`/opt/agenteemplacamentos/dados`. Rode depois de cada atualização da skill. Enquanto nada for enviado, o portal
mostra "base ainda sem primeira carga".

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
