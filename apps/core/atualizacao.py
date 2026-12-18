"""Atualização do sistema hospedado pelo botão da página inicial (só administrador): busca a versão nova no GitHub,
aplica as migrações, junta os arquivos estáticos e recarrega o site."""
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings

RAIZ = settings.BASE_DIR


class ErroAtualizacao(Exception):
    pass


def _python():
    """O Python do ambiente virtual: no servidor, `sys.executable` é o programa que serve o site."""
    pasta = Path(sys.prefix)
    for caminho in (pasta / "bin" / "python", pasta / "Scripts" / "python.exe"):
        if caminho.exists():
            return str(caminho)
    return sys.executable


def _rodar(*comando, prazo=180):
    # sem terminal para perguntar usuário e senha: se o acesso ao GitHub não estiver pronto, falha logo
    ambiente = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
        "HOME": os.environ.get("HOME") or str(Path.home()),
    }
    try:
        resultado = subprocess.run(
            comando, cwd=RAIZ, env=ambiente, capture_output=True, encoding="utf-8", errors="replace", timeout=prazo
        )
    except (OSError, subprocess.TimeoutExpired) as erro:
        raise ErroAtualizacao(f"{' '.join(comando[:2])}: {erro}") from erro
    saida = (resultado.stdout + resultado.stderr).strip()
    if resultado.returncode:
        raise ErroAtualizacao(saida[-600:] or f"{' '.join(comando[:2])} falhou.")
    return saida


def versao():
    """A versão em uso: código curto, data e título do último commit; vazio se não der para saber."""
    try:
        return _rodar("git", "log", "-1", "--format=%h · %cd · %s", "--date=format:%d/%m/%Y %H:%M", prazo=10)
    except ErroAtualizacao:
        return ""


def _arquivo_wsgi():
    """O arquivo que a hospedagem vigia: mexer nele recarrega o site. Vem do .env (ARQUIVO_WSGI)
    ou, no PythonAnywhere, é o único `*_wsgi.py` de /var/www."""
    if getattr(settings, "ARQUIVO_WSGI", ""):
        return Path(settings.ARQUIVO_WSGI)
    encontrados = list(Path("/var/www").glob("*_wsgi.py"))
    return encontrados[0] if len(encontrados) == 1 else None


def atualizar():
    """Busca e aplica a versão nova. Devolve (mudou, versão em uso, recarregou); levanta
    ErroAtualizacao com a mensagem do passo que falhou."""
    antes = versao()
    _rodar("git", "pull", "--ff-only")
    depois = versao()
    if depois == antes:
        return False, depois, False
    python = _python()
    _rodar(python, "manage.py", "migrate", "--noinput")
    _rodar(python, "manage.py", "collectstatic", "--noinput")
    wsgi = _arquivo_wsgi()
    if wsgi is None or not wsgi.exists():
        return True, depois, False
    # o toque que recarrega o site fica para daqui a pouco, num processo à parte: feito na hora,
    # derrubaria esta resposta antes de ela chegar ao navegador
    subprocess.Popen(
        [python, "-c", "import pathlib, sys, time; time.sleep(3); pathlib.Path(sys.argv[1]).touch()", str(wsgi)],
        cwd=RAIZ,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
    )
    return True, depois, True
