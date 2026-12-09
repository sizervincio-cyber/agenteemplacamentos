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


def iniciar(com_captcha=False, spa=False, menu_pbi=False):
    chamadas = {"login": 0}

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
                self._enviar(DASH_PBI if menu_pbi else DASH) if self._logado() else self._login()
            elif caminho == "/dashboard-truck/exportar":
                self._enviar(EXPORTAR) if self._logado() else self._login()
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
