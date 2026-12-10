"""Site FALSO que imita a estrutura do bi-scania (login -> menu Caminhoes -> EXPORTAR EXCEL) so para testar o robo.
Nada aqui vem do site real: usuario, senha e linhas sao ficticios."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

USUARIO = "robo@exemplo.invalid"
SENHA = "Sen#ha:Falsa=123"
CARD = "24.103"

LOGIN = """<!doctype html><html><head><title>Entrar</title></head><body><h1>Acesso</h1>{aviso}{captcha}
<form method="post" action="/login"><label for="u">E-mail</label><input id="u" name="usuario" type="text" value="">
<label for="s">Senha</label><input id="s" name="senha" type="password"><button type="submit">Entrar</button></form></body></html>"""

DASH = """<!doctype html><html><head><title>Dashboard</title></head><body><h1>Painel Truck</h1><div id="nav"></div><div class="visual-container" aria-label="Menu da pagina"><div class="visual-actionButton menu">menu</div></div><i class="fa fa-truck" id="ic" title="x"></i>
<script>setTimeout(()=>{document.getElementById('nav').innerHTML='<div style="cursor:pointer" id="m" role="button" aria-label="Caminh\\u00f5es">Caminh\\u00f5es</div><div id="sub" hidden><div style="cursor:pointer" id="e">EXPORTAR EXCEL</div></div>';
document.getElementById('m').onclick=()=>{document.getElementById('sub').hidden=false};
document.getElementById('ic').onclick=()=>{document.getElementById('sub').hidden=false};
document.getElementById('e').onclick=()=>{location.href='/dashboard-truck/exportar?token=SEGREDO'}},2000)</script></body></html>"""

EXPORTAR = """<!doctype html><html><head><title>Exportar</title></head><body><h1>EXPORTAR EXCEL</h1>
<div>QUANTIDADE DE REGISTROS</div><div>%s</div><div>&Uacute;LTIMA ATUALIZA&Ccedil;&Atilde;O</div><div>09/12/2026</div>
<div>PER&Iacute;ODO SELECIONADO</div><div>01/08/2026 a 09/12/2026</div>
<p>Pr&eacute;-Filtros</p><p>Apenas PJ e PF | Caminh&atilde;o | Segmentos Pesados e Semi-Pesados | Chassis Enriquecidos = SIM</p>
<table><tr><th>CHASSI</th><th>PLACA</th></tr><tr><td>SINT0000000000001</td><td>SIN1A01</td></tr></table>
<button>Exportar dados</button></body></html>""" % CARD


# Variante SPA (como o site real, em Vue): botao sem submit de formulario, envio por fetch com atraso, erro em tela.
LOGIN_SPA = """<!doctype html><html><head><title>Entrar</title></head><body>
<form onsubmit="return false"><input id="inputEmail" type="email" placeholder="Digite email">
<input id="inputPassword" type="password" placeholder="Senha"><button type="button" id="b">LOGIN</button></form>
<div id="msg" role="alert"></div>
<script>document.getElementById('b').onclick=()=>setTimeout(()=>fetch('/api/login',{method:'POST',
headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({usuario:inputEmail.value,senha:inputPassword.value})})
.then(r=>{if(r.ok){location.href='/dashboard-truck'}else{document.getElementById('msg').textContent='Credenciais inv\\u00e1lidas'}}),1500)</script></body></html>"""


# Variante "menu so no relatorio": sem menu lateral externo; o item EXPORTAR EXCEL so aparece depois de clicar no icone
# (visual-image "Indicador") no canto superior direito do relatorio, como no Power BI real.
DASH_PBI = """<!doctype html><html><head><title>Dashboard</title></head><body><h1>Painel Truck</h1>
<div class="visual-container" style="position:absolute;left:1100px;top:24px;width:58px;height:39px">
<div class="visual-actionButton" aria-label="Indicador " style="width:58px;height:39px">Limpar Filtros</div></div>
<div class="visual-container" style="position:absolute;left:1000px;top:24px;width:39px;height:39px">
<div class="visual-image" aria-label="Indicador " style="width:39px;height:39px;cursor:pointer" id="h"></div></div>
<div id="pag" style="position:absolute;left:900px;top:80px"></div>
<script>document.getElementById('h').onclick=()=>{document.getElementById('pag').innerHTML=
'<div style="cursor:pointer" id="e">EXPORTAR EXCEL</div>';document.getElementById('e').onclick=()=>{location.href='/dashboard-truck/exportar?token=SEGREDO'}}</script></body></html>"""


# Pagina de exportacao estilo Power BI: cards, tabela com "..." que so aparece ao passar o mouse, menu, dialogo e download.
def exportar_pbi(prefiltro, mais_sem_rotulo, rede_ocupada=False, cards_atrasados=False, menu_coberto=False, exportar_coberto=False):
    mais = ('<div id="mais" style="position:absolute;right:8px;top:6px;cursor:pointer">&bull;&bull;&bull;</div>'
            if mais_sem_rotulo else
            '<button id="mais" aria-label="Mais op&ccedil;&otilde;es" style="position:absolute;right:8px;top:6px">...</button>')
    return """<!doctype html><html><head><title>Exportar</title><style>#menu:not([hidden]){display:flex;flex-direction:column}#mais{display:none}#tab:hover #mais{display:block}
.vc{position:absolute}</style></head><body><h1>EXPORTAR EXCEL</h1>
<div class="visual-container vc" style="left:29px;top:95px;width:431px;height:58px"><div class="visual-card" aria-label="QUANTIDADE DE REGISTROS: 24.103.">QUANTIDADE DE REGISTROS: 24.103</div></div>
<div class="visual-container vc" style="left:853px;top:43px;width:243px;height:34px"><div class="visual-card" aria-label="ULTIMA ATUALIZACAO">&Uacute;LTIMA ATUALIZA&Ccedil;&Atilde;O: 02/12/2026</div></div>
<div class="visual-container vc" style="left:793px;top:16px;width:327px;height:34px"><div class="visual-card" aria-label="PERIODO">PER&Iacute;ODO SELECIONADO: 01/08/2021 A 08/12/2026</div></div>
<div class="visual-container vc" style="left:477px;top:95px;width:166px;height:57px"><div class="visual-slicer" aria-label="Limpar sele&ccedil;&otilde;es">Chassis Enriquecidos<br>SIM</div></div>
<div class="visual-container vc" style="left:19px;top:160px;width:725px;height:38px"><div class="visual-card" aria-label="ROTULO_PREFILTRO">Pr&eacute;-Filtros realizados: %s</div></div>
<div class="visual-container vc" id="tab" style="left:28px;top:201px;width:900px;height:300px"><div class="visual-tableEx" aria-label="TABELA DE EXPORTA&Ccedil;&Atilde;O " style="position:relative;height:300px">%s
<table><tr><th>CHASSI</th><th>PLACA</th></tr><tr><td>SINT0000000000001</td><td>SIN1A01</td></tr></table></div></div>
<span style="display:none">Exportar dados</span>
%s
<div id="dlg" hidden style="position:absolute;left:300px;top:150px;background:#fff;border:1px solid #000">Quais dados voc&ecirc; deseja exportar?
<label><input type="radio" name="m" value="layout" checked> Dados com layout atual</label>
<label><input type="radio" name="m" value="resumido"> Dados resumidos</label>
<button id="ok">Exportar</button><button>Cancelar</button></div>%s<p id="erro" role="alert"></p>
<script>document.getElementById('mais').onclick=()=>{document.getElementById('menu').hidden=false;document.querySelectorAll('.capa-menu').forEach(c=>c.hidden=false)};
document.getElementById('exp').onclick=()=>{document.getElementById('menu').hidden=true;document.querySelectorAll('.capa-menu').forEach(c=>c.remove());document.getElementById('dlg').hidden=false;document.querySelectorAll('.capa-dlg').forEach(c=>c.hidden=false)};
document.getElementById('ok').onclick=async()=>{const m=document.querySelector('input[name=m]:checked').value;document.getElementById('dlg').hidden=true;document.querySelectorAll('.capa').forEach(c=>c.remove());
const r=await fetch('/baixar?modo='+m);if(!r.ok){document.getElementById('erro').textContent='N\u00e3o foi poss\u00edvel criar o arquivo';return}
const a=document.createElement('a');a.href=URL.createObjectURL(await r.blob());a.download='TABELA DE EXPORTA\u00c7\u00c3O.xlsx';document.body.appendChild(a);a.click()}</script>%s%s</body></html>""" % (prefiltro, mais, _menu(menu_coberto), _capa_dialogo(exportar_coberto),
                                          PING if rede_ocupada else "", ATRASO_CARDS if cards_atrasados else "")


# Menu dos tres pontos. Coberto = como no Power BI real: itens <div role=menuitem> sem teclado e uma camada
# transparente por cima que intercepta o mouse (o clique normal do robo fica esperando e estoura o tempo).
def _menu(coberto):
    if not coberto:
        return ('<div id="menu" role="menu" hidden style="position:absolute;left:800px;top:230px">'
                '<button role="menuitem"><span>Mostrar como uma tabela</span></button>'
                '<button id="exp" role="menuitem"><span style="pointer-events:none">Exportar dados</span></button>'
                '<button role="menuitem"><span>Obter insights</span></button><button role="menuitem"><span>Destaque</span></button>'
                '<button role="menuitem"><span>Classificar em ordem decrescente</span></button>'
                '<button role="menuitem"><span>Classificar por</span></button></div>')
    return ('<div id="menu" role="menu" hidden style="position:absolute;left:800px;top:230px">'
            '<div role="menuitem">Mostrar como uma tabela</div><div id="exp" role="menuitem">Exportar dados</div>'
            '<div role="menuitem">Obter insights</div><div role="menuitem">Classificar por</div></div>'
            '<div class="capa capa-menu" hidden style="position:absolute;left:790px;top:220px;width:320px;height:200px;z-index:9"></div>')


def _capa_dialogo(coberto):
    return ('<div class="capa capa-dlg" hidden style="position:absolute;left:280px;top:140px;width:700px;height:200px;z-index:9"></div>'
            if coberto else "")


PING = "<script>setInterval(()=>fetch('/ping').catch(()=>0),250)</script>"


# Power BI lento: os cards nascem vazios e o texto chega 6 s depois
ATRASO_CARDS = """<script>const cs=[...document.querySelectorAll('.visual-card,.visual-slicer')];const tx=cs.map(c=>c.innerHTML);
cs.forEach(c=>c.innerHTML='');setTimeout(()=>cs.forEach((c,i)=>c.innerHTML=tx[i]),6000)</script>"""

SEM_CAPACIDADE = """<!doctype html><html><body><h1>DASHBOARD</h1><div role="dialog"><p>A capacidade n&atilde;o est&aacute; dispon&iacute;vel</p>
<button>Ver detalhes</button><button>Fechar</button></div></body></html>"""


def xlsx_falso():
    import io
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["CHASSI", "PLACA"])
    wb.active.append(["SINT0000000000001", "SIN1A01"])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def iniciar(com_captcha=False, spa=False, menu_pbi=False, exportacao=False, falhas_export=0, mais_sem_rotulo=False,
            prefiltro="Apenas PJ e PF | Caminh&atilde;o | Segmentos Pesados e Semi-Pesados", rede_ocupada=False, sem_capacidade=False, cards_atrasados=False,
            menu_coberto=False, exportar_coberto=False):
    menu_pbi = menu_pbi or exportacao
    chamadas = {"login": 0, "downloads": [], "falhas": falhas_export}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _enviar(self, corpo, status=200, extra=None):
            dados = corpo.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(dados)

        def _logado(self):
            return "sessao=ok" in (self.headers.get("Cookie") or "")

        def _login(self, aviso=""):
            if spa:
                return self._enviar(LOGIN_SPA)
            cap = '<iframe src="https://www.google.com/recaptcha/api2/anchor"></iframe>' if com_captcha else ""
            self._enviar(LOGIN.format(aviso=aviso, captcha=cap))

        def do_GET(self):
            caminho = self.path.split("?")[0]
            if caminho in ("/", "/dashboard-truck"):
                self._enviar(SEM_CAPACIDADE if sem_capacidade else (DASH_PBI + (PING if rede_ocupada else "")) if menu_pbi else DASH) if self._logado() else self._login()
            elif caminho == "/dashboard-truck/exportar":
                if not self._logado():
                    return self._login()
                self._enviar(exportar_pbi(prefiltro, mais_sem_rotulo, rede_ocupada, cards_atrasados, menu_coberto,
                                          exportar_coberto) if exportacao else EXPORTAR)
            elif caminho == "/baixar":
                chamadas["downloads"].append(parse_qs(self.path.partition("?")[2]).get("modo", [""])[0])
                if chamadas["falhas"] > 0:
                    chamadas["falhas"] -= 1
                    return self._enviar("erro", 500)
                corpo = xlsx_falso()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
            else:
                self._enviar("nao encontrado", 404)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            form = parse_qs(self.rfile.read(n).decode("utf-8"))
            chamadas["login"] += 1
            if self.path == "/api/login":
                certo = form.get("usuario", [""])[0] == USUARIO and form.get("senha", [""])[0] == SENHA
                return self._enviar("{}", 200 if certo else 401, {"Set-Cookie": "sessao=ok; Path=/"} if certo else None)
            if form.get("usuario", [""])[0] == USUARIO and form.get("senha", [""])[0] == SENHA:
                self._enviar("", 302, {"Location": "/dashboard-truck", "Set-Cookie": "sessao=ok; Path=/"})
            else:
                self._login("<p role=\"alert\">Credenciais inv&aacute;lidas</p>")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/dashboard-truck", chamadas
