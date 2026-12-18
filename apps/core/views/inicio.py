from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import UserPassesTestMixin
from django.http import Http404
from django.shortcuts import redirect
from django.views import View
from django.views.generic import TemplateView

from apps.core import atualizacao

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
        # No computador de casa o código já é o da pasta: o botão de atualizar é só do servidor.
        if self.request.user.is_superuser and not settings.DEBUG:
            ctx["pode_atualizar"] = True
            ctx["versao"] = atualizacao.versao()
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
