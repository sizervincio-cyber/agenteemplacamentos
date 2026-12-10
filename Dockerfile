# Portal de emplacamentos (somente leitura). Nenhum dado entra na imagem: a base vem por volume.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin portal
WORKDIR /srv/app

COPY requirements-prod.txt .
RUN pip install -r requirements-prod.txt

COPY portal ./portal
COPY coletor ./coletor
COPY skill ./skill
COPY mcp_emplacamentos ./mcp_emplacamentos

# Pastas gravaveis (auditoria do portal, estado OAuth do MCP): precisam pertencer ao usuario 10001,
# senao o volume nomeado nasce do root e o login quebra.
RUN mkdir -p /logs /estado && chown 10001:10001 /logs /estado

USER 10001:10001
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/api/saude', timeout=4).status==200 else 1)"

CMD ["python", "-m", "uvicorn", "portal.app:app_do_ambiente", "--factory", \
     "--host", "0.0.0.0", "--port", "8765", "--no-server-header"]
