#!/usr/bin/env bash
# Roda no SEU COMPUTADOR, depois que a skill atualizar a base.
# Envia uma COPIA (unidirecional) de emplacamentos.db + backups/ para o servidor, por SSH (cifrado).
# Nunca apaga nada no servidor e nunca toca em outros projetos: so escreve em /opt/agenteemplacamentos/dados.
# Uso: deploy/enviar_snapshot.sh /caminho/para/dados root@2.25.95.244
set -euo pipefail
DADOS="${1:?uso: $0 PASTA_DADOS usuario@servidor}"; DESTINO="${2:?uso: $0 PASTA_DADOS usuario@servidor}"
REMOTO=/opt/agenteemplacamentos/dados
[ -f "$DADOS/emplacamentos.db" ] || { echo "nao achei $DADOS/emplacamentos.db (faca a primeira carga antes)"; exit 1; }
# so envia se a base estiver integra e identica ao ultimo backup (a propria skill confere)
python3 "$(dirname "$0")/../skill/atualizar-emplacamentos/scripts/base_emplacamentos.py" verificar --dados "$DADOS" \
  | python3 -c 'import sys,json; r=json.load(sys.stdin); sys.exit(0 if r.get("ok") else 1)' \
  || { echo "base ou backup nao conferem: nao vou enviar"; exit 1; }
ssh "$DESTINO" "mkdir -p $REMOTO/backups && chmod 755 /opt/agenteemplacamentos $REMOTO $REMOTO/backups"
ULT="$(ls -1t "$DADOS"/backups/emplacamentos_*.db | head -1)"
# rsync grava em arquivo temporario e renomeia: o portal nunca le arquivo pela metade
rsync -t --chmod=F644 "$ULT" "$DESTINO:$REMOTO/backups/"
rsync -t --chmod=F644 "$DADOS/emplacamentos.db" "$DESTINO:$REMOTO/"
echo "snapshot enviado: $(basename "$ULT")"
