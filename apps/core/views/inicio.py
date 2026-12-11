from django.views.generic import TemplateView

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
        return ctx
