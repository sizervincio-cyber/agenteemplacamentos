"""F5 (preparacao): o projeto Docker nao pode encostar nos outros projetos do servidor
(alfredo, quantica-fleet, radardispensa, torre) nem expor o portal na internet."""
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
    assert set(COMPOSE["networks"]) == {"agenteemplacamentos_net"}
    assert SERVICO["networks"] == ["agenteemplacamentos_net"]
    for nome, v in COMPOSE["volumes"].items():
        assert v["name"].startswith("agenteemplacamentos") and nome.startswith("agenteemplacamentos")
    texto = (RAIZ / "deploy" / "docker-compose.yml").read_text(encoding="utf-8").lower()
    code = [l for l in texto.splitlines() if not l.strip().startswith("#")]
    for outro in OUTROS:
        assert not any(outro in l for l in code), f"referencia ao projeto {outro}"


def test_dados_montados_somente_leitura_e_so_na_pasta_propria():
    montagens = [v for v in SERVICO["volumes"] if str(v).startswith("/")]
    assert montagens == ["/opt/agenteemplacamentos/dados:/dados:ro"]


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
