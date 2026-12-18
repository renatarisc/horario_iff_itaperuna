import sqlite3
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import UserPassesTestMixin
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from apps.core import atualizacao
from apps.core.models import ConfiguracaoSistema, um_mes_depois

from apps.cadastros.models import Atribuicao, Professor, SemestreLetivo, Turma
from apps.horarios.models import GradeHorario


class InicioView(TemplateView):
    template_name = "core/inicio.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        semestre = SemestreLetivo.atual()
        ctx["semestre"] = semestre
        if semestre:
            ctx["totais"] = {
                "turmas": Turma.objects.filter(semestre=semestre).count(),
                "atribuicoes": Atribuicao.objects.filter(turma__semestre=semestre).count(),
                "professores": Professor.objects.filter(ativo=True).count(),
            }
            ctx["grades"] = GradeHorario.objects.filter(semestre=semestre)[:5]
            ctx["grade_vigente"] = GradeHorario.vigente(semestre)
        professor = getattr(self.request.user, "professor", None)
        ctx["professor"] = professor
        if self.request.user.is_superuser:
            ctx["pode_baixar_banco"] = _banco_sqlite() is not None
            # No computador de casa o código já é o da pasta: o botão de atualizar é só do servidor.
            if not settings.DEBUG:
                ctx["pode_atualizar"] = True
                ctx["versao"] = atualizacao.versao()
                ctx["validade_site"] = ConfiguracaoSistema.atual().validade_site
        return ctx


class AtualizarSistemaView(UserPassesTestMixin, View):
    """Busca a versão nova no GitHub, aplica e recarrega o site (só no servidor, só administrador)."""

    def test_func(self):
        return self.request.user.is_superuser

    def post(self, request):
        if settings.DEBUG:
            raise Http404
        try:
            mudou, versao, recarregou = atualizacao.atualizar()
        except atualizacao.ErroAtualizacao as erro:
            messages.error(request, f"Não foi possível atualizar: {erro}")
        else:
            if not mudou:
                messages.info(request, "O sistema já está na versão mais recente.")
            elif recarregou:
                messages.success(request, f"Sistema atualizado para {versao}. O site recarrega em alguns segundos: "
                                          "se aparecer uma página de erro, espere um pouco e abra de novo.")
            else:
                messages.success(request, f"Versão {versao} baixada. Falta recarregar o site na aba Web do PythonAnywhere.")
        return redirect("core:inicio")


def _banco_sqlite():
    """Caminho do banco SQLite em uso, ou None se o banco for outro (ex.: PostgreSQL)."""
    banco = settings.DATABASES["default"]
    return Path(banco["NAME"]) if banco["ENGINE"].endswith("sqlite3") else None


class BaixarBancoView(UserPassesTestMixin, View):
    """Cópia do banco de dados para guardar como backup (só administrador). Feita pelo próprio SQLite,
    sai inteira mesmo com o sistema em uso."""

    def test_func(self):
        return self.request.user.is_superuser

    def get(self, request):
        origem = _banco_sqlite()
        if origem is None:
            raise Http404("Cópia disponível só para banco SQLite.")
        with tempfile.TemporaryDirectory() as pasta:
            copia = Path(pasta) / "copia.sqlite3"
            de, para = sqlite3.connect(origem), sqlite3.connect(copia)
            try:
                de.backup(para)
            finally:
                de.close()
                para.close()
            conteudo = copia.read_bytes()
        nome = f"teacher-clock-banco-{timezone.localtime():%Y-%m-%d-%Hh%M}.sqlite3"
        resp = HttpResponse(conteudo, content_type="application/octet-stream")
        resp["Content-Disposition"] = f'attachment; filename="{nome}"'
        return resp


class RenoveiSiteView(UserPassesTestMixin, View):
    """Anota que a hospedagem foi renovada hoje: na conta gratuita do PythonAnywhere ela vale mais um mês."""

    def test_func(self):
        return self.request.user.is_superuser

    def post(self, request):
        validade = um_mes_depois(timezone.localdate())
        ConfiguracaoSistema.objects.update_or_create(pk=1, defaults={"validade_site": validade})
        messages.success(request, f"Anotado: o site vale até {validade:%d/%m/%Y}. O sistema avisa uma semana antes.")
        proximo = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(proximo, {request.get_host()}, require_https=request.is_secure()):
            proximo = reverse("core:inicio")
        return redirect(proximo)
