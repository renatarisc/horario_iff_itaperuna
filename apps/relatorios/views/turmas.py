from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from apps.cadastros.models import Curso, Turma

from ..services import grade_da_turma, posicoes_do_pedido
from .base import GradeAcessoMixin


class TurmaRelatorioView(GradeAcessoMixin, TemplateView):
    """Horário de segunda a sexta de uma turma."""

    template_name = "relatorios/turma.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        grade = self.get_grade()
        turma = get_object_or_404(Turma.objects.select_related("curso"), pk=self.kwargs["turma_id"],
                                  semestre=grade.semestre)
        ctx.update(turma=turma, quadros=[grade_da_turma(grade, turma, posicoes_do_pedido(self.request))])
        return ctx


class CursoRelatorioView(GradeAcessoMixin, TemplateView):
    """Todas as turmas de um curso."""

    template_name = "relatorios/quadros.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        grade = self.get_grade()
        curso = get_object_or_404(Curso, pk=self.kwargs["curso_id"])
        turmas = curso.turmas.filter(semestre=grade.semestre).select_related("curso")
        ctx.update(titulo=f"Horário – {curso}", quadros=[grade_da_turma(grade, t) for t in turmas])
        return ctx


class TodosCursosView(GradeAcessoMixin, TemplateView):
    """Horários de todos os cursos (todas as turmas do semestre)."""

    template_name = "relatorios/quadros.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        grade = self.get_grade()
        turmas = grade.semestre.turmas.select_related("curso")
        ctx.update(titulo="Horário de todos os cursos", quadros=[grade_da_turma(grade, t) for t in turmas])
        return ctx
