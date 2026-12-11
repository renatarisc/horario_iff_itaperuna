from django.http import Http404
from django.shortcuts import get_object_or_404

from apps.horarios.models import GradeHorario


class GradeAcessoMixin:
    """Carrega a grade da URL. Rascunhos só são visíveis para quem monta horários."""

    def get_grade(self):
        if not hasattr(self, "_grade"):
            grade = get_object_or_404(GradeHorario.objects.select_related("semestre"),
                                      pk=self.kwargs["grade_id"])
            if not grade.publicada and not self.request.user.has_perm("horarios.add_gradehorario"):
                raise Http404
            self._grade = grade
        return self._grade

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["grade"] = self.get_grade()
        ctx["pode_ajustar"] = self.request.user.has_perm("horarios.change_aula")
        return ctx
