"""F3: a interface nao pode abrir brechas (XSS, recurso externo, inline bloqueado pela CSP)."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from portal.app import Config, criar_app
from portal.seguranca import gerar_hash_senha

ESTATICOS = Path(__file__).resolve().parent.parent / "portal" / "static"
HTML = (ESTATICOS / "index.html").read_text(encoding="utf-8")
JS = (ESTATICOS / "app.js").read_text(encoding="utf-8")
CSS = (ESTATICOS / "style.css").read_text(encoding="utf-8")


@pytest.fixture
def cliente(base_sintetica, tmp_path):
    cfg = Config(dados=base_sintetica["dados"], senha_hash=gerar_hash_senha("x" * 12, 1000),
                 segredo="s" * 48, log_dir=tmp_path / "logs")
    with TestClient(criar_app(cfg)) as c:
        yield c


def test_pagina_inicial_e_publica_mas_nao_traz_dado(cliente):
    r = cliente.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "SINT0" not in r.text and "Marca Alfa" not in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_estaticos_sao_servidos(cliente):
    assert cliente.get("/static/app.js").status_code == 200
    assert cliente.get("/static/style.css").status_code == 200


def test_html_compativel_com_csp_sem_inline():
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", HTML), "script inline bloqueado pela CSP"
    assert not re.search(r"\son\w+\s*=", HTML), "handler inline (onclick...) bloqueado pela CSP"
    assert not re.search(r"\sstyle\s*=", HTML), "style inline bloqueado pela CSP"
    assert "<style" not in HTML


def test_js_nao_usa_apis_de_html_dinamico():
    for proibido in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert proibido not in JS, proibido


def test_sem_recurso_externo():
    for nome, texto in (("html", HTML), ("js", JS), ("css", CSS)):
        urls = [u for u in re.findall(r"https?://[^\s\"')]+", texto) if "www.w3.org/2000/svg" not in u]
        assert urls == [], f"{nome} referencia recurso externo: {urls}"


def test_html_acessivel_basico():
    assert 'lang="pt-BR"' in HTML and 'name="viewport"' in HTML
    assert "Pular para o conteúdo" in HTML and 'aria-live="polite"' in HTML
    assert '<main id="principal"' in HTML and 'aria-label="Seções"' in HTML
    assert 'for="senha"' in HTML


def test_css_respeita_preferencias_do_usuario():
    assert "prefers-reduced-motion" in CSS and "prefers-color-scheme: dark" in CSS
    assert ":focus-visible" in CSS


def test_tela_de_execucoes_mostra_o_estado_do_coletor():
    assert "/api/coletor" in JS and "Coletor automático" in JS
    assert "innerHTML" not in JS      # o texto do status entra sempre como texto, nunca como HTML


def test_tela_de_execucoes_mostra_o_robo_com_as_fotos_desfocadas():
    assert "/api/robo" in JS and "Robô do BI" in JS and "/api/robo/foto/" in JS
    assert "encodeURIComponent(f.nome)" in JS            # nome de arquivo nunca entra cru na URL
    assert ".galeria" in CSS and "loading: 'lazy'" in JS
