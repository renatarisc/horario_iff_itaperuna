from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views import View
from django.views.generic import DetailView, ListView

from ..models import GradeHorario
from ..services.premissas import POR_CODIGO, rotulos
from ..services.validador import ERRO, validar_grade

# Nome de cada tipo de aviso, para o filtro da tela da grade.
TIPOS_AVISO = {
    "distribuicao": "Distribuição das aulas na semana",
    "tres_tempos": "Disciplinas de 3 tempos",
    "turnos_consecutivos": "Docente em turnos não consecutivos",
    "apos_17h": "Aulas após as 17h",
    "janelas": "Tempos vagos nas turmas",
    "laboratorio": "Aulas fora do laboratório",
    "carga_horaria": "Carga horária do docente",
    "preferencias": "Preferências de turno",
    "tempo_extra": "Aulas no tempo extra",
}


def rotulo_aviso(codigo):
    return TIPOS_AVISO.get(codigo) or (POR_CODIGO[codigo].rotulo if codigo in POR_CODIGO else codigo)


class GradeListView(PermissionRequiredMixin, ListView):
    # Lista de versões (com rascunhos): só para quem monta horários.
    permission_required = "horarios.add_gradehorario"
    template_name = "horarios/grade_lista.html"
    context_object_name = "grades"

    def get_queryset(self):
        return GradeHorario.objects.select_related("semestre", "criado_por")


def link_problema(grade_id, item) -> str | None:
    """Endereço do horário (turma ou docente) com o problema destacado. `item`: Violacao ou dict de quebra."""
    from urllib.parse import urlencode

    pega = item.get if isinstance(item, dict) else (lambda campo: getattr(item, campo, None))
    turma_id, professor_id = pega("turma_id"), pega("professor_id")
    if turma_id:
        url = reverse("relatorios:turma", args=[grade_id, turma_id])
    elif professor_id:
        url = reverse("relatorios:professor", args=[grade_id, professor_id])
    else:
        return None
    texto = pega("mensagem") or f"{pega('rotulo')}: {pega('onde')}"
    parametros = {"aviso": texto[:400]}
    posicoes = pega("posicoes") or ()
    if posicoes:
        parametros["problema"] = ",".join(f"{dia}-{horario}" for dia, horario in posicoes)
    return f"{url}?{urlencode(parametros)}"


def conferir_afrouxadas(grade):
    """Confere agora, na grade salva, cada premissa afrouxada na busca: [(rótulo, [(onde, link)])]."""
    from ..services.contexto import carregar_contexto
    from ..services.restricoes import listar_quebras
    from ..services.validador import _aulas, montar_estado

    ctx = carregar_contexto(grade.semestre, grade.premissas_desativadas)
    estado, _ = montar_estado(ctx, _aulas(grade))
    quebras = listar_quebras(estado, grade.premissas_afrouxadas)
    return [(POR_CODIGO[c].rotulo,
             [(q.onde, link_problema(grade.pk, q.como_dict(POR_CODIGO[c].rotulo))) for q in quebras if q.premissa == c])
            for c in grade.premissas_afrouxadas if c in POR_CODIGO]


class GradeDetailView(PermissionRequiredMixin, DetailView):
    """Resumo da grade com o resultado da validação de todas as regras."""

    permission_required = "horarios.view_gradehorario"
    model = GradeHorario
    template_name = "horarios/grade_detalhe.html"
    context_object_name = "grade"

    def get_object(self, queryset=None):
        grade = super().get_object(queryset)
        # Rascunho só para quem monta horários; os demais veem só o publicado.
        if not grade.publicada and not self.request.user.has_perm("horarios.add_gradehorario"):
            raise Http404
        return grade

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        violacoes = validar_grade(self.object)
        g = self.object.pk
        ctx["erros"] = [(v, link_problema(g, v)) for v in violacoes if v.nivel == ERRO]
        avisos = [v for v in violacoes if v.nivel != ERRO]
        contagem = {}
        for v in avisos:
            contagem[v.regra] = contagem.get(v.regra, 0) + 1
        tipo = self.request.GET.get("tipo_aviso", "")
        ctx["tipos_aviso"] = sorted(((c, rotulo_aviso(c), n) for c, n in contagem.items()), key=lambda t: t[1])
        ctx["tipo_aviso"] = tipo
        ctx["total_avisos"] = len(avisos)
        ctx["avisos"] = [(v, link_problema(g, v)) for v in avisos if not tipo or v.regra == tipo]
        ctx["quebras"] = [(rotulo, [(q["onde"], link_problema(g, q)) for q in lista])
                          for rotulo, lista in self.object.quebras_por_premissa]
        ctx["premissas_desativadas"] = rotulos(self.object.premissas_desativadas)
        ctx["turmas"] = self.object.semestre.turmas.select_related("curso")
        ctx["total_aulas"] = self.object.aulas.count()
        if self.object.premissas_afrouxadas and not self.object.sugestao:
            ctx["conferencia_afrouxadas"] = conferir_afrouxadas(self.object)
        return ctx


class PublicarGradeView(PermissionRequiredMixin, View):
    permission_required = "horarios.change_gradehorario"

    @transaction.atomic
    def post(self, request, pk):
        grade = get_object_or_404(GradeHorario, pk=pk)
        GradeHorario.objects.filter(semestre=grade.semestre, status=GradeHorario.Status.PUBLICADO) \
            .exclude(pk=grade.pk).update(status=GradeHorario.Status.RASCUNHO)
        grade.status = GradeHorario.Status.PUBLICADO
        grade.save(update_fields=["status", "atualizado_em"])
        messages.success(request, f"Horário '{grade.nome}' publicado para {grade.semestre}.")
        return redirect("horarios:detalhe", pk=grade.pk)


class ExcluirGradeView(PermissionRequiredMixin, View):
    permission_required = "horarios.delete_gradehorario"

    def post(self, request, pk):
        grade = get_object_or_404(GradeHorario, pk=pk)
        if grade.publicada:
            messages.error(request, "Não é possível excluir o horário publicado.")
            return redirect("horarios:detalhe", pk=grade.pk)
        grade.delete()
        messages.success(request, "Horário excluído.")
        return redirect("horarios:lista")
