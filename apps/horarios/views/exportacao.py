import re

from django.contrib.auth.mixins import PermissionRequiredMixin
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views import View

from ..models import GradeHorario
from ..services.exportacao import exportar_grade

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class BaixarGradeView(PermissionRequiredMixin, View):
    """Download de qualquer versão da grade em .xlsx. Rascunhos só para quem monta horários."""

    permission_required = "horarios.view_gradehorario"

    def get(self, request, pk):
        grade = get_object_or_404(GradeHorario.objects.select_related("semestre"), pk=pk)
        if not grade.publicada and not request.user.has_perm("horarios.add_gradehorario"):
            raise Http404
        nome = re.sub(r"[^\w.-]+", "_", f"horario_{grade.semestre}_{grade.nome}_v{grade.pk}").strip("_")
        resp = HttpResponse(exportar_grade(grade), content_type=XLSX)
        resp["Content-Disposition"] = f'attachment; filename="{nome}.xlsx"'
        return resp
