from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect
from django.views import View
from django.views.generic import FormView

from apps.relatorios.services import grade_da_turma

from ..forms import MoverAulaForm
from ..models import Aula
from ..services.validador import checar_movimento


class MoverAulaView(PermissionRequiredMixin, FormView):
    """Ajuste manual: mover uma aula para outro dia/horário, conferindo as regras."""

    permission_required = "horarios.change_aula"
    template_name = "horarios/mover_aula.html"
    form_class = MoverAulaForm

    def dispatch(self, request, *args, **kwargs):
        self.aula = get_object_or_404(
            Aula.objects.select_related("grade__semestre", "atribuicao__disciplina", "turma__curso",
                                        "professor", "horario"),
            pk=kwargs["pk"],
        )
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return {"dia": self.aula.dia, "horario": self.aula.horario}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["aula"] = self.aula
        ctx["quadro"] = grade_da_turma(self.aula.grade, self.aula.turma)
        return ctx

    def form_valid(self, form):
        dia, horario, forcar = (form.cleaned_data[k] for k in ("dia", "horario", "forcar"))
        problemas = checar_movimento(self.aula, dia, horario.id)
        bloqueantes = [p for p in problemas if not p.pode_forcar]
        if bloqueantes or (problemas and not forcar):
            for p in problemas:
                form.add_error(None, p.mensagem)
            return self.form_invalid(form)
        self.aula.dia, self.aula.horario = dia, horario
        try:
            with transaction.atomic():
                self.aula.save()
        except IntegrityError:
            form.add_error(None, "Choque de horário detectado pelo banco de dados.")
            return self.form_invalid(form)
        if problemas:
            messages.warning(self.request, "Aula movida violando regras: "
                             + "; ".join(p.mensagem for p in problemas))
        else:
            messages.success(self.request, "Aula movida.")
        return redirect("relatorios:turma", grade_id=self.aula.grade_id, turma_id=self.aula.turma_id)


class AlternarFixacaoView(PermissionRequiredMixin, View):
    """Trava/destrava uma aula (aulas travadas são mantidas ao gerar de novo)."""

    permission_required = "horarios.change_aula"

    def post(self, request, pk):
        aula = get_object_or_404(Aula, pk=pk)
        aula.fixada = not aula.fixada
        aula.save(update_fields=["fixada"])
        return redirect("relatorios:turma", grade_id=aula.grade_id, turma_id=aula.turma_id)
