"""F5 (preparacao): o projeto Docker nao pode encostar nos outros projetos do servidor
(alfredo, quantica-fleet, radardispensa, torre) nem expor o portal na internet."""
import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((RAIZ / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICO = COMPOSE["services"]["portal"]
DOCKERFILE = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
IGNORE = (RAIZ / ".dockerignore").read_text(encoding="utf-8").split()
OUTROS = ("alfredo", "quantica", "radardispensa", "torre")


def test_projeto_tem_nome_proprio():
    assert COMPOSE["name"] == "agenteemplacamentos"
    assert SERVICO["container_name"].startswith("agenteemplacamentos")


def test_imagem_pronta_sem_build():
    # a API da Hostinger recusa 'build'; e a imagem nunca carrega dado
    assert "build" not in SERVICO
    assert SERVICO["image"].startswith("ghcr.io/sizervincio-cyber/agenteemplacamentos")


def test_so_escuta_em_localhost_e_nunca_80_ou_443():
    portas = SERVICO["ports"]
    assert portas, "sem porta publicada nao ha acesso nem por tunel"
    for p in portas:
        ip, host, _cont = str(p).split(":")
        assert ip == "127.0.0.1", f"porta exposta fora do localhost: {p}"
        assert host not in ("80", "443"), "80 e 443 pertencem a outros projetos"


def test_rede_e_volumes_sao_exclusivos():
    assert set(COMPOSE["networks"]) == {"agenteemplacamentos_net", "agenteemplacamentos_saida"}
    for n in COMPOSE["networks"].values():
        assert n["name"].startswith("agenteemplacamentos")
    assert SERVICO["networks"] == ["agenteemplacamentos_net"]
    for nome, v in COMPOSE["volumes"].items():
        assert v["name"].startswith("agenteemplacamentos") and nome.startswith("agenteemplacamentos")
    texto = (RAIZ / "deploy" / "docker-compose.yml").read_text(encoding="utf-8").lower()
    code = [l for l in texto.splitlines() if not l.strip().startswith("#")]
    for outro in OUTROS:
        assert not any(outro in l for l in code), f"referencia ao projeto {outro}"


def test_dados_montados_somente_leitura_e_so_na_pasta_propria():
    montagens = [v for v in SERVICO["volumes"] if str(v).startswith("/")]
    assert montagens == ["/opt/agenteemplacamentos/dados:/dados:ro",
                         "/opt/agenteemplacamentos/diagnostico:/diagnostico:ro"]   # fotos desfocadas do robo
    assert SERVICO["environment"]["PORTAL_DIAGNOSTICO"] == "/diagnostico"


def test_endurecimento_do_conteiner():
    assert SERVICO["read_only"] is True
    assert SERVICO["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in SERVICO["security_opt"]
    assert not SERVICO.get("privileged") and SERVICO.get("network_mode") != "host"
    assert "pid" not in SERVICO and "ipc" not in SERVICO
    assert SERVICO["mem_limit"] and SERVICO["cpus"] and SERVICO["pids_limit"]  # servidor pequeno e compartilhado


def test_segredos_sao_placeholders_nunca_valores():
    env = SERVICO["environment"]
    for k in ("PORTAL_SENHA_HASH_B64", "PORTAL_SEGREDO"):
        assert env[k].startswith("${") and ":?" in env[k], f"{k} deve ser obrigatorio e vir de fora"


def test_dockerfile_roda_sem_root_e_sem_dados():
    assert "USER 10001:10001" in DOCKERFILE
    assert "COPY dados" not in DOCKERFILE and "COPY . " not in DOCKERFILE
    assert "HEALTHCHECK" in DOCKERFILE and "--factory" in DOCKERFILE


@pytest.mark.parametrize("padrao", ["dados", "*.db", "*.csv", "*.xlsx", ".env", "backups", "logs", ".git"])
def test_dockerignore_barra_dados_e_segredos(padrao):
    assert padrao in IGNORE


def test_script_de_snapshot_so_escreve_na_pasta_do_projeto():
    sh = (RAIZ / "deploy" / "enviar_snapshot.sh").read_text(encoding="utf-8")
    assert "/opt/agenteemplacamentos/dados" in sh and "--delete" not in sh
    for outro in OUTROS:
        assert f"/opt/{outro}" not in sh and f"/var/www/{outro}" not in sh


def test_pasta_de_logs_pertence_ao_usuario_do_portal():
    # sem isto o volume /logs nasce do root e o portal (uid 10001, rootfs somente leitura) nao grava auditoria
    assert "USER 10001:10001" in DOCKERFILE
    ordem = DOCKERFILE.index
    assert "mkdir -p /logs" in DOCKERFILE and "chown 10001:10001 /logs" in DOCKERFILE
    assert ordem("chown 10001:10001 /logs") < ordem("USER 10001:10001")


def test_volume_de_logs_novo_para_nascer_com_o_dono_certo():
    # volume nomeado so herda o dono da imagem na criacao; o antigo (root) nao pode ser reaproveitado
    assert "agenteemplacamentos_logs" not in COMPOSE["volumes"]


# ------------------------------------------------------------------ coletor automatico (servico irmao do portal)

COLETOR = COMPOSE["services"].get("coletor", {})
PREPARAR = COMPOSE["services"].get("preparar", {})


def test_coletor_roda_a_mesma_imagem_sem_rede_e_sem_porta():
    assert COLETOR, "servico 'coletor' ausente"
    assert COLETOR["image"] == SERVICO["image"] and "build" not in COLETOR
    assert COLETOR["container_name"] == "agenteemplacamentos-coletor"
    assert COLETOR["network_mode"] == "none" and "ports" not in COLETOR and "networks" not in COLETOR
    assert COLETOR["command"] == ["python", "-m", "coletor"]


def test_coletor_so_enxerga_as_pastas_do_projeto():
    montagens = sorted(v for v in COLETOR["volumes"] if str(v).startswith("/"))
    assert montagens == ["/opt/agenteemplacamentos/dados:/dados", "/opt/agenteemplacamentos/entrada:/entrada"]


def test_coletor_endurecido_e_com_limites():
    assert COLETOR["read_only"] is True and COLETOR["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in COLETOR["security_opt"]
    assert not COLETOR.get("privileged") and "pid" not in COLETOR and "user" not in COLETOR  # usa o uid 10001 da imagem
    assert COLETOR["mem_limit"] and COLETOR["cpus"] and COLETOR["pids_limit"]
    assert "coletor" in " ".join(COLETOR["healthcheck"]["test"]) and "--saude" in " ".join(COLETOR["healthcheck"]["test"])


def test_memoria_do_coletor_cobre_o_pico_medido():
    # medido com export sintetico 24,1 mil linhas x 54 colunas: pico ~290 MB na carga incremental
    mem = str(COLETOR["mem_limit"]).lower()
    mb = int(mem[:-1]) * (1024 if mem.endswith("g") else 1)
    assert mb >= 512


def test_preparar_so_acerta_o_dono_das_pastas_e_termina():
    assert PREPARAR["image"] == SERVICO["image"] and PREPARAR["restart"] == "no"
    assert PREPARAR["network_mode"] == "none" and str(PREPARAR["user"]) in ("0", "0:0", "root")
    assert PREPARAR["cap_drop"] == ["ALL"] and PREPARAR["cap_add"] == ["CHOWN"]
    assert PREPARAR["read_only"] is True
    cmd = " ".join(PREPARAR["entrypoint"])
    assert "chown" in cmd and "10001:10001" in cmd
    for pasta in ("/dados", "/entrada", "/diagnostico", "/segredos"):
        assert pasta in cmd
    # /segredos e 700 (dono 10001): sem CAP_DAC_READ_SEARCH o chown recursivo falharia e travaria portal e coletor
    partes = [x.strip() for x in cmd.split("-c", 1)[1].split("&&")]
    recursivo = [x for x in partes if "-R" in x]
    assert recursivo and all("/segredos" not in x for x in recursivo)
    assert any(x.startswith("chown 10001:10001") and "/segredos" in x and "-R" not in x for x in partes)
    assert "||" not in cmd, "nao esconder falha: o preparar so passa se tudo foi acertado"
    montagens = sorted(v for v in PREPARAR["volumes"])
    assert montagens == ["/opt/agenteemplacamentos/dados:/dados", "/opt/agenteemplacamentos/diagnostico:/diagnostico",
                         "/opt/agenteemplacamentos/entrada:/entrada", "/opt/agenteemplacamentos/segredos:/segredos"]


def test_portal_e_coletor_esperam_a_preparacao():
    for s in (SERVICO, COLETOR):
        assert s["depends_on"]["preparar"]["condition"] == "service_completed_successfully"


def test_imagem_leva_o_coletor_e_o_leitor_de_excel():
    assert "COPY coletor ./coletor" in DOCKERFILE
    prod = (RAIZ / "requirements-prod.txt").read_text(encoding="utf-8")
    assert "openpyxl" in prod
    assert "coletor" not in IGNORE


# ------------------------------------------------------------------ buscador (robo com navegador; unico servico com internet)

BUSCADOR = COMPOSE["services"].get("buscador", {})
DOCKERFILE_BUSCADOR = (RAIZ / "Dockerfile.buscador").read_text(encoding="utf-8") if (RAIZ / "Dockerfile.buscador").exists() else ""


def test_buscador_tem_rede_propria_e_nao_enxerga_o_portal():
    assert BUSCADOR, "servico 'buscador' ausente"
    assert BUSCADOR["networks"] == ["agenteemplacamentos_saida"]          # nao compartilha rede com o portal
    assert "ports" not in BUSCADOR and BUSCADOR.get("network_mode") != "host"
    assert BUSCADOR["image"] == "ghcr.io/sizervincio-cyber/agenteemplacamentos:buscador"   # mesmo pacote publico, outra tag
    assert BUSCADOR["restart"] == "unless-stopped"                        # agenda diaria: fica de pe e roda no horario
    assert BUSCADOR["command"] == ["python3", "-m", "buscador", "agendar"]
    env = BUSCADOR["environment"]
    assert env["BUSCADOR_DESTINO"] == "/entrada" and re.fullmatch(r"\d\d:\d\d", env["BUSCADOR_HORARIO"])


def test_buscador_le_credencial_e_so_escreve_na_entrada_e_no_diagnostico():
    montagens = sorted(v for v in BUSCADOR["volumes"] if str(v).startswith("/"))
    assert montagens == ["/opt/agenteemplacamentos/diagnostico:/diagnostico",
                         "/opt/agenteemplacamentos/entrada:/entrada",
                         "/opt/agenteemplacamentos/segredos:/segredos:ro"]
    # nunca ve a base: so deixa o arquivo na entrada; quem valida e grava e o coletor (sem rede) via skill
    assert not any("/dados" in str(v) for v in BUSCADOR["volumes"])


def test_buscador_endurecido_e_com_limites():
    assert BUSCADOR["read_only"] is True and BUSCADOR["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in BUSCADOR["security_opt"]
    assert not BUSCADOR.get("privileged") and "pid" not in BUSCADOR and "user" not in BUSCADOR
    assert BUSCADOR["mem_limit"] and BUSCADOR["cpus"] and BUSCADOR["pids_limit"]
    env = BUSCADOR["environment"]
    assert "BI_SENHA" not in env and "BI_USUARIO" not in env              # credencial so por arquivo


def test_imagem_do_buscador_roda_sem_root_e_sem_credencial():
    assert "FROM mcr.microsoft.com/playwright/python:v" in DOCKERFILE_BUSCADOR
    assert "USER 10001:10001" in DOCKERFILE_BUSCADOR and "COPY buscador ./buscador" in DOCKERFILE_BUSCADOR
    assert "COPY dados" not in DOCKERFILE_BUSCADOR and "COPY . " not in DOCKERFILE_BUSCADOR
    assert "buscador" not in IGNORE


def test_ci_constroi_e_publica_a_imagem_do_buscador():
    ci = (RAIZ / ".github" / "workflows" / "imagem.yml").read_text(encoding="utf-8")
    assert "Dockerfile.buscador" in ci and "agenteemplacamentos   # mesmo pacote" in ci and ":buscador" in ci


# ------------------------------------------------ Tailscale Funnel (HTTPS publico sem abrir porta)

TS = COMPOSE["services"]["tailscale"]


def test_tailscale_nao_publica_porta_e_fica_na_rede_do_projeto():
    assert "ports" not in TS and TS.get("network_mode") != "host"
    assert TS["networks"] == ["agenteemplacamentos_net"]
    assert TS["container_name"] == "agenteemplacamentos-tailscale"


def test_tailscale_sem_privilegio_e_com_limites():
    assert TS["environment"]["TS_USERSPACE"] == "true"
    assert TS["cap_drop"] == ["ALL"] and "cap_add" not in TS and not TS.get("privileged")
    assert "devices" not in TS
    assert "no-new-privileges:true" in TS["security_opt"]
    assert TS["mem_limit"] and TS["cpus"] and TS["pids_limit"]


def test_chave_do_tailscale_vem_de_arquivo_do_projeto_e_so_na_primeira_entrada():
    assert TS["env_file"] == ["/opt/agenteemplacamentos/segredos/tailscale.env"]
    assert "TS_AUTHKEY" not in TS["environment"]
    assert TS["environment"]["TS_AUTH_ONCE"] == "true"
    assert TS["volumes"] == ["agenteemplacamentos_tailscale:/var/lib/tailscale"]


ROTAS_MCP = ("/mcp", "/authorize", "/token", "/register", "/revoke", "/entrar",
             "/.well-known/oauth-protected-resource", "/.well-known/oauth-authorization-server")


def test_funnel_so_na_443_portal_na_raiz_e_rotas_do_mcp_por_caminho():
    # ChatGPT e Claude nao conectam em porta diferente de 443: MCP e OAuth moram na 443, por caminho
    cfg = COMPOSE["configs"][TS["configs"][0]["source"]]["content"].replace("$$", "$")
    serve = __import__("json").loads(cfg)
    p443 = "${TS_CERT_DOMAIN}:443"
    assert serve["TCP"] == {"443": {"HTTPS": True}}
    assert set(serve["Web"]) == {p443} and serve["AllowFunnel"] == {p443: True}
    rotas = serve["Web"][p443]["Handlers"]
    assert rotas["/"] == {"Proxy": "http://agenteemplacamentos-portal:8765"}
    assert set(rotas) == {"/", *ROTAS_MCP}
    # o Tailscale tira o ponto de montagem e cola o caminho do destino: destino = mesmo caminho no MCP
    for rota in ROTAS_MCP:
        assert rotas[rota] == {"Proxy": "http://agenteemplacamentos-mcp:8000" + rota}, rota


def test_rotas_do_mcp_na_443_nao_colidem_com_o_portal():
    fonte = (RAIZ / "portal" / "app.py").read_text(encoding="utf-8")
    for rota in ROTAS_MCP:
        assert f'"{rota}"' not in fonte and f'"{rota}/' not in fonte, rota


def test_portal_com_cookie_seguro_por_estar_atras_de_https():
    assert SERVICO["environment"]["PORTAL_COOKIE_SEGURO"] == "1"


MCP = COMPOSE["services"].get("mcp", {})


def test_mcp_roda_a_mesma_imagem_sem_porta_publicada():
    assert MCP["image"] == SERVICO["image"] and MCP["container_name"] == "agenteemplacamentos-mcp"
    assert MCP["command"] == ["python", "-m", "mcp_emplacamentos"]
    assert "ports" not in MCP and MCP["networks"] == ["agenteemplacamentos_net"]


def test_mcp_le_a_base_so_para_leitura_e_grava_so_o_proprio_estado():
    assert MCP["volumes"] == ["/opt/agenteemplacamentos/dados:/dados:ro",
                              "/opt/agenteemplacamentos/diagnostico:/diagnostico:ro",
                              "agenteemplacamentos_mcp:/estado"]
    assert MCP["read_only"] is True and MCP["depends_on"]["preparar"]["condition"] == "service_completed_successfully"


def test_mcp_endurecido_e_com_limites():
    assert MCP["cap_drop"] == ["ALL"] and "cap_add" not in MCP
    assert "no-new-privileges:true" in MCP["security_opt"]
    assert MCP["mem_limit"] and MCP["cpus"] and MCP["pids_limit"]


def test_mcp_sem_segredo_fixo_e_url_publica_por_variavel():
    env = MCP["environment"]
    assert env["PORTAL_SENHA_HASH_B64"].startswith("${PORTAL_SENHA_HASH_B64")
    assert env["MCP_URL_PUBLICA"] == "${MCP_URL_PUBLICA:-}"
    assert "PORTAL_SEGREDO" not in env   # o MCP nao assina cookie do portal


def test_imagem_leva_o_mcp_com_sdk_fixado_e_pasta_de_estado_do_usuario():
    docker = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY mcp_emplacamentos ./mcp_emplacamentos" in docker
    assert re.search(r"chown 10001:10001 .*/estado", docker)
    for req in ("requirements-prod.txt", "requirements.txt"):
        assert "mcp==2.3.0" in (RAIZ / req).read_text(encoding="utf-8").splitlines()


def test_ci_faz_fumaca_do_mcp():
    ci = "".join(p.read_text(encoding="utf-8") for p in (RAIZ / ".github" / "workflows").glob("*.yml"))
    assert "python -m mcp_emplacamentos" in ci and "/mcp" in ci


PLUGIN = RAIZ / "integracoes" / "chatgpt-plugin"


def test_pacote_do_plugin_aponta_o_mcp_na_443_nos_dois_formatos():
    import json
    from urllib.parse import urlsplit
    for manifesto, servidores in (("plugin.json", "mcp.json"), (".codex-plugin/plugin.json", ".mcp.json")):
        m = json.loads((PLUGIN / manifesto).read_text(encoding="utf-8"))
        assert m["name"] == "agente-emplacamentos" and (PLUGIN / m["interface"]["logo"]).is_file()
        assert (PLUGIN / m["mcpServers"]).resolve() == (PLUGIN / servidores).resolve()
        url = json.loads((PLUGIN / servidores).read_text(encoding="utf-8"))["mcpServers"]["emplacamentos"]["url"]
        partes = urlsplit(url)
        assert partes.scheme == "https" and partes.port is None and partes.path == "/mcp", url


def test_pacote_do_plugin_nao_carrega_segredo():
    texto = " ".join(p.read_text(encoding="utf-8", errors="ignore").lower()
                     for p in PLUGIN.rglob("*") if p.is_file() and p.suffix != ".png")
    for proibido in ("senha_hash", "segredo", "token\":", "authkey", "tskey", "password"):
        assert proibido not in texto, proibido
