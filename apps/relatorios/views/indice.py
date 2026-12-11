from django.views.generic import TemplateView

from apps.cadastros.models import Curso, Professor, SemestreLetivo
from apps.horarios.models import GradeHorario


class IndiceRelatoriosView(TemplateView):
    """Ponto de entrada: escolhe a grade e lista cursos, turmas e professores."""

    template_name = "relatorios/indice.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        grades = GradeHorario.objects.select_related("semestre")
        if not user.has_perm("horarios.add_gradehorario"):
            grades = grades.filter(status=GradeHorario.Status.PUBLICADO)
        escolhida = self.request.GET.get("grade")
        grade = None
        if escolhida and escolhida.isdigit():
            grade = grades.filter(pk=escolhida).first()
        if grade is None:
            semestre = SemestreLetivo.atual()
            grade = grades.filter(semestre=semestre, status=GradeHorario.Status.PUBLICADO).first() \
                or grades.filter(semestre=semestre).first()
        ctx.update(grades=grades, grade=grade)
        if grade:
            turmas = grade.semestre.turmas.select_related("curso")
            ctx["cursos"] = [
                (c, [t for t in turmas if t.curso_id == c.id])
                for c in Curso.objects.filter(turmas__semestre=grade.semestre).distinct()
            ]
            ctx["professores"] = Professor.objects.filter(aulas__grade=grade).distinct()
        return ctx
