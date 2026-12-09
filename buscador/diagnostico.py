"""Diagnostico: loga UMA vez e percorre login -> menu Caminhoes -> EXPORTAR EXCEL, registrando so a ESTRUTURA
(botoes, campos, rotulos de cards, hosts). Nao clica em exportar, nao le linhas de tabela, nao repete login."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from buscador.mapa import curto, extrair_rotulos, ocultar, url_publica

ROTULOS = ["QUANTIDADE DE REGISTROS", "ÚLTIMA ATUALIZAÇÃO", "PERÍODO SELECIONADO", "Pré-Filtros"]
_BOTAO_LOGIN = re.compile(r"^\s*(login|entrar|acessar|sign in)\s*$", re.I)
_CAPTCHA = re.compile(r"recaptcha|hcaptcha|turnstile|captcha", re.I)
_BORRAR = "td,[role=gridcell],[role=cell],[role=row] *,canvas,svg text,input{filter:blur(9px)!important}"
_JS_ESTRUTURA = """() => {
  const vis = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const txt = (e) => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim();
  const rot = (e) => { const l = e.id && document.querySelector(`label[for="${CSS.escape(e.id)}"]`); return l ? l.innerText.trim() : ''; };
  return {
    titulo: document.title,
    titulos: [...document.querySelectorAll('h1,h2,h3')].filter(vis).map(txt).slice(0, 20),
    botoes: [...document.querySelectorAll('button,[role=button],input[type=submit],input[type=button]')].filter(vis).map(txt).filter(Boolean).slice(0, 60),
    links: [...document.querySelectorAll('a,[role=menuitem],[role=tab]')].filter(vis).map(txt).filter(Boolean).slice(0, 60),
    inputs: [...document.querySelectorAll('input,select,textarea')].filter(vis).map(e => ({
      tipo: e.type || e.tagName.toLowerCase(), nome: e.name || '', id: e.id || '',
      placeholder: e.placeholder || '', aria: e.getAttribute('aria-label') || '', rotulo: rot(e)})).slice(0, 30),
    clicaveis: [...new Set([...document.querySelectorAll('body *')].filter(e => vis(e) && getComputedStyle(e).cursor === 'pointer')
      .map(e => (e.innerText || '').trim()).filter(t => t && t.length <= 40 && !t.includes('\\n')))].slice(0, 80),
    avisos: [...document.querySelectorAll('[role=alert],.alert,.toast,.invalid-feedback,.error,.text-danger,.swal2-popup,.v-snack__content,.Vue-Toastification__toast')]
      .filter(vis).map(txt).filter(Boolean).slice(0, 10),
    aria: (() => {
      const todos = [...new Set([...document.querySelectorAll('[aria-label]')].filter(vis)
        .map(e => (e.getAttribute('role') || e.tagName.toLowerCase()) + ':' + (e.getAttribute('aria-label') || '').trim())
        .filter(t => t.length <= 80))];
      const dado = (t) => /^(option|listitem|listbox|svg|group):/.test(t);
      return [...todos.filter(t => !dado(t)), ...todos.filter(dado)].slice(0, 150);
    })(),
    visuais: (() => {                                  // visuais do Power BI: tipo, rotulo, caixa; nunca texto de tabela
      const rx = /\\b[A-Z0-9]{17}\\b|\\b[A-Z]{3}[0-9][A-Z0-9][0-9]{2}\\b/;
      return [...document.querySelectorAll('visual-container, visual-container-modern, .visual-container, .visualContainer')].slice(0, 60).map(e => {
        const r = e.getBoundingClientRect(), dentro = e.querySelector('[class*="visual-"]');
        const tabela = e.querySelector('[role=grid],[role=table],[role=gridcell],.tableEx,.pivotTable,table');
        const aria = e.getAttribute('aria-label') || (e.querySelector('[aria-label]') || {getAttribute: () => ''}).getAttribute('aria-label') || '';
        const t = tabela ? '' : (e.innerText || '').trim().slice(0, 40);
        return {classe: ((dentro && typeof dentro.className === 'string' ? dentro.className : '').split(/\\s+/).filter(c => c.startsWith('visual')).slice(0, 2).join('.')),
                aria: aria.slice(0, 60), caixa: [r.x, r.y, r.width, r.height].map(Math.round), texto: rx.test(t) ? '' : t};
      });
    })(),
    esboco: (() => {                                   // arvore rasa do DOM: tag#id.classe [role/aria/title] (visivel?)
      const out = [], vis2 = (e) => (e.offsetWidth || e.offsetHeight) ? '' : ' (oculto)';
      const walk = (e, d) => {
        if (out.length >= 150 || d > 6 || ['SCRIPT', 'STYLE', 'PATH', 'SVG', 'NOSCRIPT'].includes(e.tagName.toUpperCase())) return;
        const c = (typeof e.className === 'string' ? e.className : '').split(/\\s+/).filter(Boolean).slice(0, 2).join('.');
        const meta = ['role', 'aria-label', 'title', 'href'].map(a => e.getAttribute(a) ? a + '=' + e.getAttribute(a).split('?')[0].slice(0, 30) : '').filter(Boolean).join(' ');
        out.push((' '.repeat(d) + e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (c ? '.' + c : '') + (meta ? ' [' + meta + ']' : '') + vis2(e)).slice(0, 160));
        [...e.children].forEach(ch => walk(ch, d + 1));
      };
      if (document.body) walk(document.body, 0);
      return out;
    })(),
    linhas_texto: (() => {
      const out = [], w = document.createTreeWalker(document.body || document, NodeFilter.SHOW_TEXT);
      const celula = 'td,[role=gridcell],[role=cell],[role=rowheader]';
      const rx = /\b[A-Z0-9]{17}\b|\b[A-Z]{3}[0-9][A-Z0-9][0-9]{2}\b/;
      for (let n; (n = w.nextNode()) && out.length < 150;) {
        const t = n.textContent.trim(), p = n.parentElement;
        if (t && t.length <= 60 && p && vis(p) && !p.closest(celula) && !rx.test(t)) out.push(t);
      }
      return out;
    })(),
    linhas_tabela: document.querySelectorAll('tr,[role=row]').length,
    fontes: [...document.querySelectorAll('iframe,script[src]')].map(e => e.src || '').filter(Boolean).slice(0, 40),
    texto: document.body ? document.body.innerText.split('\\n').slice(0, 400) : []
  };
}"""


def _estrutura(page, segredos):
    quadros = []
    for fr in page.frames:
        try:
            e = fr.evaluate(_JS_ESTRUTURA)
        except Exception:
            continue
        linhas = e.pop("texto")
        quadros.append({
            "url": url_publica(fr.url), "titulo": curto(e["titulo"]),
            "titulos": [curto(t) for t in e["titulos"]], "botoes": [curto(t) for t in e["botoes"]],
            "links": [curto(t) for t in e["links"]], "linhas_tabela": e["linhas_tabela"],
            "avisos": [curto(t) for t in e["avisos"]], "clicaveis": [curto(t) for t in e["clicaveis"]],
            "aria": [curto(t) for t in e["aria"]], "linhas_texto": [curto(t) for t in e["linhas_texto"]],
            "esboco": [l[:160] for l in e["esboco"]] if fr == page.main_frame else [],
            "visuais": e["visuais"],
            "inputs": [{k: curto(v) for k, v in i.items()} for i in e["inputs"]],
            "rotulos": extrair_rotulos(linhas, ROTULOS),
            "fontes": [url_publica(f) for f in e["fontes"] if f.startswith("http")],
            "captcha": bool(_CAPTCHA.search(fr.url)) or any(_CAPTCHA.search(f) for f in e["fontes"])
            or any(_CAPTCHA.search(l or "") for l in linhas),
        })
    return quadros


def _juntar(etapa, quadros, segredos):
    """Achata os quadros (iframes) numa etapa so, preservando de onde veio cada coisa."""
    e = {"etapa": etapa, "url": quadros[0]["url"] if quadros else "", "quadros": len(quadros),
         "titulo": quadros[0]["titulo"] if quadros else ""}
    for campo in ("titulos", "botoes", "links", "inputs", "avisos", "clicaveis", "aria", "linhas_texto", "esboco"):
        e[campo] = [x for q in quadros for x in q[campo]]
    e["rotulos"] = {k: v for q in quadros for k, v in q["rotulos"].items()}
    e["linhas_tabela"] = sum(q["linhas_tabela"] for q in quadros)
    e["iframes"] = [q["url"] for q in quadros[1:]]
    e["fontes_externas"] = sorted({f for q in quadros for f in q["fontes"]})
    e["visuais"] = [v for q in quadros for v in q["visuais"]]
    e["captcha"] = any(q["captcha"] for q in quadros)
    return json.loads(ocultar(json.dumps(e, ensure_ascii=False), segredos))


def _foto(page, destino):
    for fr in page.frames:
        try:
            fr.add_style_tag(content=_BORRAR)
        except Exception:
            pass
    page.screenshot(path=str(destino), full_page=False)


_JS_ALVO = """e => (e.getAttribute('role') || e.tagName.toLowerCase()) + ' aria-label=' + (e.getAttribute('aria-label') || '')
  + ' texto=' + (e.innerText || '').trim().slice(0, 40)"""


def _clicar_texto(page, padrao, espera_s=30, cliques=None, etapa=""):
    """Clica no primeiro elemento visivel cujo texto casa com `padrao`, esperando a SPA renderizar.
    Registra o alvo clicado (papel, aria-label, texto; nunca URL) para o mapa."""
    regex = re.compile(padrao, re.I)
    for _ in range(espera_s):
        for fr in page.frames:
            try:
                # o Power BI tem copias ocultas do mesmo texto: procura a primeira VISIVEL, nao so a primeira
                alvo = next((a for a in fr.get_by_text(regex).all()[:20] if a.is_visible()), None)
                if alvo is not None:
                    if cliques is not None:
                        cliques.append({"etapa": etapa, "alvo": curto(alvo.evaluate(_JS_ALVO))})
                    alvo.click(timeout=5000)
                    return True
            except Exception:
                continue
        page.wait_for_timeout(1000)
    return False


def _clicar_icone_caminhao(page, cliques):
    """Menu lateral externo e so de icones: tenta o icone de caminhao (classe/aria/title contendo truck ou caminh)."""
    alvo = page.main_frame.locator('[class*="truck" i], [aria-label*="caminh" i], [title*="caminh" i]').first
    try:
        if alvo.count():
            cliques.append({"etapa": "menu_caminhoes", "alvo": curto(alvo.evaluate(_JS_ALVO))})
            alvo.click(timeout=5000, force=True)
            return True
    except Exception:
        pass
    return False


_JS_MARCAR_MENU = """() => {
  // mesma leitura do mapa: aria do container ou do 1o descendente com aria; tipo = 1o descendente visual-*
  const itens = [...document.querySelectorAll('visual-container, visual-container-modern, .visual-container, .visualContainer')].map(e => {
    const dentro = e.querySelector('[class*="visual-"]');
    const aria = (e.getAttribute('aria-label') || (e.querySelector('[aria-label]') || {getAttribute: () => ''}).getAttribute('aria-label') || '').trim();
    const alvo = e.querySelector('.visual-image') || dentro || e;
    return {alvo, tipo: dentro && typeof dentro.className === 'string' ? dentro.className : '', aria, r: e.getBoundingClientRect()};
  }).filter(o => /visual-image/.test(o.tipo) && o.aria.startsWith('Indicador') && o.r.width > 10 && o.r.top < 120)
    .sort((a, b) => b.r.left - a.r.left);
  if (!itens.length) return false;
  itens[0].alvo.setAttribute('data-alvo-robo', 'menu');
  return true;
}"""


def _texto_visivel(page, padrao):
    regex = re.compile(padrao, re.I)
    for fr in page.frames:
        try:
            alvo = fr.get_by_text(regex).first
            if alvo.count() and alvo.is_visible():
                return True
        except Exception:
            continue
    return False


def _abrir_menu_relatorio(page, cliques):
    """Clica no icone de menu (visual-image 'Indicador', canto superior direito) do relatorio Power BI."""
    for fr in page.frames:
        try:
            if fr.evaluate(_JS_MARCAR_MENU):
                cliques.append({"etapa": "menu_relatorio", "alvo": "visual-image aria-label=Indicador (canto superior direito)"})
                fr.locator("[data-alvo-robo=menu]").first.click(timeout=5000, force=True)
                return True
        except Exception:
            continue
    return False


def _assentar(page, tempo_ms):
    """SPA: espera a rede aquietar e da um respiro para o framework desenhar a tela."""
    try:
        page.wait_for_load_state("networkidle", timeout=tempo_ms)
    except PWTimeout:
        pass
    page.wait_for_timeout(8000 if len(page.frames) > 1 else 3000)


def _entrar(page, cred, resultado, registrar, tempo_ms):
    """Abre a URL e faz login com UMA unica tentativa. Devolve True se entrou; senao deixa o motivo em resultado."""
    page.goto(cred["url"], wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=tempo_ms)
    except PWTimeout:
        pass
    login = registrar(page, "login")
    campo_senha = page.locator("input[type=password]:visible").first
    if login["captcha"]:
        resultado["erro"] = "captcha detectado: nada foi digitado"
        return False
    if not campo_senha.count():
        resultado["login"] = "sem_formulario"      # ja logado ou site mudou
        resultado["erro"] = "nenhum campo de senha visivel"
        return False
    campo_usuario = page.locator("input:visible:not([type=password]):not([type=hidden])"
                                 ":not([type=checkbox]):not([type=submit])").first
    campo_usuario.fill(cred["usuario"])
    campo_senha.fill(cred["senha"])
    botao = page.get_by_role("button", name=_BOTAO_LOGIN).first
    try:                                           # UMA tentativa; observa a resposta do envio
        with page.expect_response(lambda r: r.request.method == "POST", timeout=20000) as envio:
            botao.click() if botao.count() else campo_senha.press("Enter")
        resp = envio.value
        pu = urlsplit(resp.url)
        resultado["login_post"] = {"host": pu.netloc, "caminho": pu.path, "status": resp.status}
    except PWTimeout:
        resultado["login"] = "sem_resposta"        # nada foi enviado: seguro tentar de novo numa proxima rodada
        resultado["erro"] = "o clique em login nao gerou nenhum POST em 20 s"
    try:                                           # espera o formulario sumir (SPA ou navegacao)
        page.wait_for_selector("input[type=password]", state="detached", timeout=15000)
    except PWTimeout:
        pass
    try:
        page.wait_for_load_state("networkidle", timeout=tempo_ms)
    except PWTimeout:
        pass
    _assentar(page, tempo_ms)
    registrar(page, "apos_login")
    falhou = bool(page.locator("input[type=password]:visible").count())
    if resultado["login"] != "sem_resposta":
        resultado["login"] = "falhou" if falhou else "ok"
    return resultado["login"] == "ok"


def _ir_para_exportar(page, resultado, registrar, tempo_ms):
    """Ja logado: dashboard -> (icone Caminhoes) -> menu do relatorio -> EXPORTAR EXCEL. True se chegou."""
    if _clicar_icone_caminhao(page, resultado["cliques"]):
        _assentar(page, tempo_ms)
    registrar(page, "menu_caminhoes")              # mapeia mesmo que o menu lateral venha vazio
    if not _texto_visivel(page, r"exportar\s*excel"):
        if _abrir_menu_relatorio(page, resultado["cliques"]):
            _assentar(page, tempo_ms)
            registrar(page, "menu_relatorio")
    if _clicar_texto(page, r"exportar\s*excel", cliques=resultado["cliques"], etapa="exportar_excel"):
        _assentar(page, tempo_ms)
        registrar(page, "exportar_excel")
        return True
    resultado["erro"] = "item EXPORTAR EXCEL nao encontrado"
    return False


def diagnosticar(cred, saida, args_navegador=None, tempo_ms=45000):
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    segredos = [cred["senha"], cred["usuario"]]
    resultado = {"login": "nao_tentado", "captcha": False, "etapas": [], "hosts": [], "erro": None,
                 "login_post": None, "cliques": []}
    hosts = set()

    def registrar(page, etapa):
        e = _juntar(etapa, _estrutura(page, segredos), segredos)
        resultado["etapas"].append(e)
        resultado["captcha"] = resultado["captcha"] or e["captcha"]
        _foto(page, saida / f"{etapa}.png")
        return e

    with sync_playwright() as p:
        nav = p.chromium.launch(args=args_navegador or [])
        try:
            page = nav.new_context(locale="pt-BR", viewport={"width": 1366, "height": 800}).new_page()
            page.set_default_timeout(tempo_ms)
            page.on("request", lambda r: hosts.add(urlsplit(r.url).netloc))
            if _entrar(page, cred, resultado, registrar, tempo_ms):
                _ir_para_exportar(page, resultado, registrar, tempo_ms)
        except Exception as e:
            resultado["erro"] = ocultar(f"{type(e).__name__}: {str(e)[:200]}", segredos)
        finally:
            nav.close()
    resultado["hosts"] = sorted(h for h in hosts if h)
    (saida / "mapa.json").write_text(ocultar(json.dumps(resultado, ensure_ascii=False, indent=1), segredos),
                                     encoding="utf-8")
    return json.loads(ocultar(json.dumps(resultado, ensure_ascii=False), segredos))
