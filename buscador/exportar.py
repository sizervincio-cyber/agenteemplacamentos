"""Exportacao diaria: loga, abre EXPORTAR EXCEL, confere os cards e pre-filtros, exporta a tabela e entrega
`<arquivo>.xlsx` + `<arquivo>.xlsx.json` (esperado, fonte_atualizada, periodo) na pasta que o coletor observa.

Politica de falha (a mesma da skill): aba nova (token novo do Power BI) e uma segunda tentativa; depois "Dados resumidos";
depois desiste sem escrever nada. O arquivo so aparece na pasta inteiro (rename atomico), com o sidecar ja gravado."""
import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from buscador.diagnostico import (_assentar, _clicar_texto, _entrar, _estrutura, _foto, _ir_para_exportar, _juntar,
                                  _texto_visivel)
from buscador.mapa import curto, ler_cartoes, ocultar, validar_cartoes

MODOS = ("Dados com layout atual", "Dados com layout atual", "Dados resumidos")    # 1a, aba nova, resumido
_SEM_CAPACIDADE = re.compile(r"capacidade n[aã]o est[aá] dispon[ií]vel|capacity (is )?not available", re.I)
_DIALOGO = re.compile(r"quais dados voc[eê] deseja exportar|dados com layout atual", re.I)
_ERRO_TELA = re.compile(r"n[aã]o foi poss[ií]vel|resultou em um erro|token de acesso expirou|erro ao exportar", re.I)

_JS_CARTOES = """() => [...document.querySelectorAll('visual-container, visual-container-modern, .visual-container, .visualContainer')]
  .filter(e => e.offsetWidth > 10 && !e.querySelector('.visual-tableEx, [role=grid], [role=table], table'))
  .map(e => (e.innerText || '').trim().slice(0, 300))
  .filter(t => /QUANTIDADE DE REGISTROS|LTIMA ATUALIZA|PER.ODO SELECIONADO|Pr.-?Filtros|Chassis Enriquecidos/i.test(t))"""

_JS_MARCAR_TABELA = """() => {
  const c = [...document.querySelectorAll('visual-container, visual-container-modern, .visual-container, .visualContainer')]
    .filter(e => e.querySelector('.visual-tableEx') && e.offsetWidth > 100 && e.offsetHeight > 50);
  if (!c.length) return false;
  c[c.length - 1].setAttribute('data-alvo-robo', 'tabela');
  return true;
}"""


class Falha(Exception):
    def __init__(self, categoria, motivo):
        super().__init__(motivo)
        self.categoria, self.motivo = categoria, motivo


def _frames_com(page, js):
    for fr in page.frames:
        try:
            if fr.evaluate(js):
                return fr
        except Exception:
            continue
    return None


def _ler_cartoes(page):
    textos = []
    for fr in page.frames:
        try:
            textos += fr.evaluate(_JS_CARTOES)
        except Exception:
            continue
    return ler_cartoes(textos)


def _abrir_menu_da_tabela(page, cliques):
    """Passa o mouse na tabela e clica nos tres pontos (canto superior direito do visual)."""
    fr = _frames_com(page, _JS_MARCAR_TABELA)
    if fr is None:
        raise Falha("tela", "tabela de exportacao nao encontrada")
    tabela = fr.locator("[data-alvo-robo=tabela]").first
    tabela.hover(timeout=10000)
    page.wait_for_timeout(800)
    mais = tabela.locator('button[aria-label*="Mais op" i], button[aria-label*="More options" i], .vcMenuBtn').first
    if mais.count() and mais.is_visible():
        cliques.append({"etapa": "tres_pontos", "alvo": "botao por aria-label"})
        mais.click(timeout=5000)
        return
    caixa = tabela.bounding_box()                  # sem rotulo: o icone mais a direita do cabecalho do visual
    cliques.append({"etapa": "tres_pontos", "alvo": "posicao no canto superior direito da tabela"})
    tabela.click(position={"x": max(caixa["width"] - 18, 1), "y": 14}, force=True, timeout=5000)


def _visivel(page, regex):
    for fr in page.frames:
        try:
            if any(a.is_visible() for a in fr.get_by_text(regex).all()[:10]):
                return True
        except Exception:
            continue
    return False


_PII = re.compile(r"\b[A-Z0-9]{17}\b|\b[A-Z]{3}[0-9][A-Z0-9][0-9]{2}\b")
_CAUSA = re.compile(r"intercepts pointer events|not visible|outside of the viewport|not stable|detached|not enabled|Timeout \d+ms", re.I)
METODOS = ("normal", "teclado", "js", "forcado")   # js = element.click(): passa por cima de camada que intercepta o mouse


def _motivo_erro(e):
    """Uma linha curta dizendo por que o clique falhou (ex.: '<div ...> intercepts pointer events'), sem dado pessoal."""
    linhas = [l.strip() for l in str(e).splitlines() if l.strip()]
    causa = next((l for l in reversed(linhas) if _CAUSA.search(l) and "intercepts" in l), None) \
        or next((l for l in linhas if _CAUSA.search(l)), linhas[0] if linhas else type(e).__name__)
    return _PII.sub("***", re.sub(r"\s+", " ", causa))[:160]


def _primeiro_visivel(page, nome, papeis=("menuitem", "button", "option")):
    for fr in page.frames:
        try:
            for papel in papeis:
                for a in fr.get_by_role(papel, name=nome).all()[:5]:
                    if a.is_visible():
                        return a
            for a in fr.get_by_text(nome).all()[:10]:
                if a.is_visible():
                    return a
        except Exception:
            continue
    return None


def _clicar_e_confirmar(page, achar, confirmou, cliques, etapa, reabrir=None, espera_ms=5000):
    """Clica e CONFIRMA o efeito. Tenta, em ordem: clique normal, teclado (foco + Enter), element.click() via JS e
    clique forcado. So passa ao proximo metodo se o anterior nao teve efeito; nunca repete depois de confirmar.
    Registra cada metodo e, na falha, o motivo dado pelo navegador."""
    for metodo in METODOS:
        alvo = achar()
        if alvo is None and reabrir is not None:
            try:
                reabrir()
                page.wait_for_timeout(800)
            except Exception as e:
                cliques.append({"etapa": etapa, "alvo": f"reabrir erro={_motivo_erro(e)}"})
            alvo = achar()
        if alvo is None:
            cliques.append({"etapa": etapa, "alvo": f"metodo={metodo} alvo nao visivel"})
            continue
        try:
            if metodo == "teclado":
                alvo.focus(timeout=3000)
                alvo.press("Enter", timeout=3000)
            elif metodo == "js":
                alvo.evaluate("e => e.click()")
            else:
                alvo.click(timeout=5000, force=(metodo == "forcado"))
        except Exception as e:
            cliques.append({"etapa": etapa, "alvo": f"metodo={metodo} erro={_motivo_erro(e)}"})
            if confirmou():
                return metodo
            continue
        for _ in range(max(espera_ms // 500, 1)):
            page.wait_for_timeout(500)
            if confirmou():
                cliques.append({"etapa": etapa, "alvo": f"metodo={metodo}"})
                return metodo
        cliques.append({"etapa": etapa, "alvo": f"metodo={metodo} sem efeito"})
    return None


def _abrir_dialogo_exportar(page, cliques):
    """Clica em 'Exportar dados' no menu dos tres pontos e CONFIRMA que o dialogo abriu."""
    nome = re.compile(r"^\s*exportar\s*dados\s*$|^\s*export\s*data\s*$", re.I)
    ok = _clicar_e_confirmar(page, lambda: _primeiro_visivel(page, nome), lambda: _visivel(page, _DIALOGO), cliques,
                             "exportar_dados", reabrir=lambda: _abrir_menu_da_tabela(page, cliques))
    if not ok:
        raise Falha("tela", "cliquei em Exportar dados mas o dialogo de exportacao nao abriu")


def _tentar(page, cred, resultado, registrar, modo, tempo_ms, espera_s, destino, agora, logins):
    """Uma tentativa completa numa aba. Devolve (dados do arquivo) ou levanta Falha."""
    page.goto(cred["url"], wait_until="domcontentloaded")
    try:                                           # o Power BI quase nunca fica 'networkidle': nao e erro
        page.wait_for_load_state("networkidle", timeout=tempo_ms)
    except PWTimeout:
        pass
    if page.locator("input[type=password]:visible").count():
        if logins[0] >= 1:
            raise Falha("login", "a sessao caiu; nao tento logar de novo na mesma rodada")
        logins[0] += 1
        if not _entrar(page, cred, resultado, registrar, tempo_ms):
            raise Falha("login", resultado["erro"] or "login nao concluiu")
    else:
        _assentar(page, tempo_ms)
    if _texto_visivel(page, _SEM_CAPACIDADE.pattern):
        raise Falha("capacidade_indisponivel", "Power BI: a capacidade nao esta disponivel (lado do site)")
    if not _ir_para_exportar(page, resultado, registrar, tempo_ms):
        if _texto_visivel(page, _SEM_CAPACIDADE.pattern):
            raise Falha("capacidade_indisponivel", "Power BI: a capacidade nao esta disponivel (lado do site)")
        raise Falha("tela", resultado["erro"] or "nao cheguei em EXPORTAR EXCEL")
    for _ in range(20):                            # o Power BI pode demorar a preencher os cards: ate ~60 s
        cartoes = _ler_cartoes(page)
        erro = validar_cartoes(cartoes)
        if not erro or erro[0] != "leitura":
            break
        page.wait_for_timeout(3000)
    if erro and erro[0] == "leitura" and _texto_visivel(page, _SEM_CAPACIDADE.pattern):
        raise Falha("capacidade_indisponivel", "Power BI: a capacidade nao esta disponivel (lado do site)")
    resultado["cartoes"] = {k: v for k, v in cartoes.items()}
    if erro:
        raise Falha(*erro)
    _abrir_menu_da_tabela(page, resultado["cliques"])
    registrar(page, "menu_tabela")
    _abrir_dialogo_exportar(page, resultado["cliques"])
    if not _clicar_texto(page, re.escape(modo), espera_s=10, cliques=resultado["cliques"], etapa="tipo_dados"):
        if modo != MODOS[0]:
            raise Falha("tela", f"opcao {modo} nao apareceu")           # a padrao ja vem marcada; as demais precisam existir
    registrar(page, "dialogo_exportar")
    baixados = []
    page.on("download", lambda d: baixados.append(d))
    botao = re.compile(r"^\s*exportar\s*$", re.I)
    andamento = re.compile(r"exportando dados|exporting data", re.I)

    def exportacao_saiu():                  # o Power BI fecha o dialogo e mostra "Exportando dados"; ou ja baixou/errou
        return bool(baixados) or not _visivel(page, _DIALOGO) or _visivel(page, andamento) or _visivel(page, _ERRO_TELA)

    if _primeiro_visivel(page, botao, papeis=("button",)) is None:
        raise Falha("tela", "botao Exportar do dialogo nao encontrado")
    if not _clicar_e_confirmar(page, lambda: _primeiro_visivel(page, botao, papeis=("button",)), exportacao_saiu,
                               resultado["cliques"], "confirmar_exportar"):
        raise Falha("tela", "cliquei em Exportar mas a exportacao nao comecou")
    for _ in range(espera_s * 2):
        if baixados:
            break
        for fr in page.frames:
            try:
                m = fr.get_by_text(_ERRO_TELA).first
                if m.count() and m.is_visible():
                    raise Falha("download", curto(m.inner_text()))
            except Falha:
                raise
            except Exception:
                continue
        page.wait_for_timeout(500)
    if not baixados:
        raise Falha("download", f"o arquivo nao chegou em {espera_s} s")
    return _entregar(baixados[0], cartoes, destino, agora)


def _entregar(download, cartoes, destino, agora):
    sufixo = Path(download.suggested_filename or "").suffix.lower()
    if sufixo != ".xlsx":
        raise Falha("formato", f"o Power BI entregou {sufixo or 'arquivo sem extensao'}; so aceito .xlsx")
    destino = Path(destino)
    nome = f"emplacamentos_{agora:%Y%m%d_%H%M%S}.xlsx"
    parcial = destino / f".{nome}.parcial"
    download.save_as(str(parcial))
    if parcial.stat().st_size == 0 or not zipfile.is_zipfile(parcial):
        parcial.unlink(missing_ok=True)
        raise Falha("download", "o arquivo baixado nao e um xlsx valido")
    meta = {"esperado": cartoes["esperado"], "fonte_atualizada": cartoes["fonte_atualizada"], "periodo": cartoes["periodo"]}
    lado = destino / f".{nome}.json.parcial"
    lado.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    os.replace(lado, destino / f"{nome}.json")           # sidecar primeiro: o coletor so olha o .xlsx
    os.replace(parcial, destino / nome)                  # o xlsx aparece inteiro, de uma vez
    return nome, meta


def exportar(cred, destino, saida, args_navegador=None, tempo_ms=45000, espera_download_s=180, agora=None):
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    agora = agora or datetime.now()
    segredos = [cred["senha"], cred["usuario"]]
    resultado = {"ok": False, "categoria": None, "motivo": None, "login": "nao_tentado", "captcha": False,
                 "etapas": [], "hosts": [], "erro": None, "login_post": None, "cliques": [], "tentativas": []}
    hosts = set()

    def registrar(page, etapa):
        e = _juntar(etapa, _estrutura(page, segredos), segredos)
        resultado["etapas"].append(e)
        resultado["captcha"] = resultado["captcha"] or e["captcha"]
        _foto(page, saida / f"{etapa}.png")
        return e

    logins = [0]
    with sync_playwright() as p:
        nav = p.chromium.launch(args=args_navegador or [])
        try:
            ctx = nav.new_context(locale="pt-BR", viewport={"width": 1366, "height": 800}, accept_downloads=True)
            logins[0] = 0
            for n, modo in enumerate(MODOS, 1):
                page = ctx.new_page()                            # aba nova a cada tentativa: token novo do Power BI
                page.set_default_timeout(tempo_ms)
                page.on("request", lambda r: hosts.add(urlsplit(r.url).netloc))
                resultado["erro"] = None
                try:
                    nome, meta = _tentar(page, cred, resultado, registrar, modo, tempo_ms, espera_download_s,
                                         destino, agora, logins)
                    resultado.update(ok=True, categoria=None, motivo=None, arquivo=nome, **meta)
                    resultado["tentativas"].append({"n": n, "modo": modo, "ok": True})
                    break
                except Falha as f:
                    resultado["tentativas"].append({"n": n, "modo": modo, "ok": False, "categoria": f.categoria,
                                                    "motivo": ocultar(f.motivo, segredos)})
                    resultado.update(categoria=f.categoria, motivo=ocultar(f.motivo, segredos))
                    if f.categoria in ("prefiltro_diferente", "leitura", "login", "formato", "capacidade_indisponivel") or resultado["captcha"]:
                        break                                    # repetir nao ajuda: recorte/pagina/credencial diferente
                except Exception as e:
                    msg = ocultar(f"{type(e).__name__}: {str(e)[:200]}", segredos)
                    resultado["tentativas"].append({"n": n, "modo": modo, "ok": False, "categoria": "inesperado", "motivo": msg})
                    resultado.update(categoria="inesperado", motivo=msg)
                finally:
                    if not resultado["ok"]:
                        try:
                            registrar(page, f"falha_{n}")
                        except Exception:
                            pass
                    page.close()
        except Exception as e:
            resultado.update(categoria="inesperado", motivo=ocultar(f"{type(e).__name__}: {str(e)[:200]}", segredos))
        finally:
            nav.close()
    resultado["hosts"] = sorted(h for h in hosts if h)
    texto = ocultar(json.dumps(resultado, ensure_ascii=False, indent=1), segredos)
    (saida / "ultima_exportacao.json").write_text(texto, encoding="utf-8")
    return json.loads(texto)
