"""Cadastro de grades manuais: a Direção monta o horário à mão, turma a turma, numa grade semanal."""
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import IntegrityError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from apps.cadastros.models import Atribuicao, Curso, SemestreLetivo, Turma

from ..forms import CopiarParaManualForm, GradeManualForm
from ..models import AulaManual, GradeHorario, GradeManual, HorarioAula
from ..services.manual import colocar, copiar_para_manual, montar_tela

PERMISSAO = "horarios.add_gradehorario"


def _semestre():
    semestre = SemestreLetivo.atual()
    if semestre is None:
        raise Http404("Cadastre um semestre letivo antes.")
    return semestre


class GradeManualListaView(PermissionRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        if SemestreLetivo.atual() is None and request.user.is_authenticated:
            messages.warning(request, "Cadastre um semestre letivo antes de fazer o horário manual.")
            return redirect("cadastros:novo", "semestres")
        return super().dispatch(request, *args, **kwargs)

    permission_required = PERMISSAO

    def get(self, request, form=None):
        semestre = _semestre()
        grades = GradeManual.objects.filter(semestre=semestre).select_related("criado_por")
        for g in grades:
            g.total = g.aulas.count()
            g.turmas = g.aulas.values("turma").distinct().count()
        return render(request, "horarios/manual_lista.html", {
            "semestre": semestre, "grades": grades, "form": form or GradeManualForm()})

    def post(self, request):
        semestre = _semestre()
        form = GradeManualForm(request.POST)
        if form.is_valid():
            if GradeManual.objects.filter(semestre=semestre, nome=form.cleaned_data["nome"]).exists():
                form.add_error("nome", "Já existe um horário manual com este nome no semestre.")
            else:
                grade = form.save(commit=False)
                grade.semestre, grade.criado_por = semestre, request.user
                grade.save()
                messages.success(request, f"Horário manual '{grade.nome}' criado. Escolha o curso e a turma.")
                return redirect("horarios:manual_editar", pk=grade.pk)
        return self.get(request, form=form)


class CopiarParaManualView(PermissionRequiredMixin, View):
    """Cria um horário manual a partir de um horário gerado (para ajustá-lo à mão)."""

    permission_required = PERMISSAO

    def _tela(self, request, grade, form):
        return render(request, "horarios/copiar_para_manual.html", {"grade": grade, "form": form})

    def get(self, request, pk):
        grade = get_object_or_404(GradeHorario, pk=pk)
        return self._tela(request, grade, CopiarParaManualForm(grade=grade))

    def post(self, request, pk):
        grade = get_object_or_404(GradeHorario, pk=pk)
        form = CopiarParaManualForm(request.POST, grade=grade)
        if not form.is_valid():
            return self._tela(request, grade, form)
        manual = copiar_para_manual(grade, form.cleaned_data["nome"], request.user, form.cleaned_data["turmas"])
        messages.success(request, f"Horário manual '{manual.nome}' criado com {manual.aulas.count()} aula(s) "
                                  f"copiada(s) de '{grade.nome}'. Escolha o curso e a turma para ajustar.")
        return redirect("horarios:manual_editar", pk=manual.pk)


class GradeManualEditarView(PermissionRequiredMixin, View):
    permission_required = PERMISSAO

    def get(self, request, pk):
        grade = get_object_or_404(GradeManual, pk=pk)
        turmas = list(Turma.objects.filter(semestre=grade.semestre).select_related("curso"))
        cursos = (Curso.objects.filter(turmas__semestre=grade.semestre).distinct().order_by("sigla"))
        turma = None
        if (t := request.GET.get("turma", "")).isdigit():
            turma = next((x for x in turmas if x.id == int(t)), None)
        curso_id = turma.curso_id if turma else None
        if curso_id is None and (c := request.GET.get("curso", "")).isdigit():
            curso_id = int(c)
        if curso_id is None and turmas:
            # Abre na primeira turma que já tem aulas manuais; senão, na primeira do semestre.
            com_aulas = set(grade.aulas.values_list("turma_id", flat=True))
            turma = next((x for x in turmas if x.id in com_aulas), turmas[0])
            curso_id = turma.curso_id
        turmas_curso = [x for x in turmas if x.curso_id == curso_id]
        if turma is None and turmas_curso:
            turma = turmas_curso[0]
        contagem = {}
        for turma_id in grade.aulas.values_list("turma_id", flat=True):
            contagem[turma_id] = contagem.get(turma_id, 0) + 1
        for x in turmas_curso:
            x.manuais = contagem.get(x.id, 0)
        contexto = {
            "grade": grade, "cursos": cursos, "curso_id": curso_id, "turmas": turmas_curso, "turma": turma,
            "tela": montar_tela(grade, turma, mostrar_extra=request.GET.get("extra") == "1") if turma else None,
            "form_nome": GradeManualForm(instance=grade),
        }
        return render(request, "horarios/manual_editar.html", contexto)

    def post(self, request, pk):
        """Renomeia a grade."""
        grade = get_object_or_404(GradeManual, pk=pk)
        form = GradeManualForm(request.POST, instance=grade)
        if form.is_valid() and not GradeManual.objects.filter(
                semestre=grade.semestre, nome=form.cleaned_data["nome"]).exclude(pk=pk).exists():
            form.save()
            messages.success(request, "Nome atualizado.")
        else:
            messages.error(request, "Nome inválido ou já usado em outro horário manual.")
        return redirect(request.POST.get("voltar") or reverse("horarios:manual_editar", args=[pk]))


class GradeManualColocarView(PermissionRequiredMixin, View):
    """Coloca 1 tempo de uma disciplina numa célula (chamado pela tela, devolve JSON)."""

    permission_required = PERMISSAO

    def post(self, request, pk):
        grade = get_object_or_404(GradeManual, pk=pk)
        atribuicao = get_object_or_404(
            Atribuicao.objects.select_related("turma__curso", "disciplina__laboratorio", "laboratorio", "professor"),
            pk=request.POST.get("atribuicao"))
        horario = get_object_or_404(HorarioAula, pk=request.POST.get("horario"))
        try:
            dia = int(request.POST.get("dia", ""))
        except ValueError:
            return JsonResponse({"erro": "Dia inválido."}, status=400)
        if dia not in range(5):
            return JsonResponse({"erro": "Dia inválido."}, status=400)
        try:
            r = colocar(grade, atribuicao, dia, horario)
        except IntegrityError:
            return JsonResponse({"erro": "A turma já tem aula neste horário."}, status=400)
        if r.erro:
            return JsonResponse({"erro": r.erro}, status=400)
        for aviso in r.avisos:
            messages.warning(request, f"{atribuicao.disciplina.nome}: {aviso}")
        return JsonResponse({"ok": True, "avisos": r.avisos})


class GradeManualRemoverView(PermissionRequiredMixin, View):
    permission_required = PERMISSAO

    def post(self, request, pk):
        aula = get_object_or_404(AulaManual, pk=pk)
        grade = aula.grade
        aula.delete()
        grade.save(update_fields=["atualizado_em"])
        if request.headers.get("X-Requested-With") == "fetch":
            return JsonResponse({"ok": True})
        return redirect(reverse("horarios:manual_editar", args=[grade.pk]) + f"?turma={aula.turma_id}")


class GradeManualLimparTurmaView(PermissionRequiredMixin, View):
    permission_required = PERMISSAO

    def post(self, request, pk):
        grade = get_object_or_404(GradeManual, pk=pk)
        turma = get_object_or_404(Turma, pk=request.POST.get("turma"))
        n, _ = grade.aulas.filter(turma=turma).delete()
        messages.success(request, f"{n} aula(s) de {turma} retirada(s) do horário manual.")
        return redirect(reverse("horarios:manual_editar", args=[grade.pk]) + f"?turma={turma.pk}")


class GradeManualExcluirView(PermissionRequiredMixin, View):
    permission_required = "horarios.delete_gradehorario"

    def post(self, request, pk):
        grade = get_object_or_404(GradeManual, pk=pk)
        nome = grade.nome
        grade.delete()
        messages.success(request, f"Horário manual '{nome}' excluído.")
        return redirect("horarios:manual_lista")


class TransformarManualView(PermissionRequiredMixin, View):
    """Confere o horário manual e o transforma num horário (que pode ser publicado e sai nos relatórios)."""

    permission_required = PERMISSAO

    def _tela(self, request, manual, nome, erro=""):
        from ..services.manual_para_horario import conferir

        return render(request, "horarios/manual_transformar.html", {
            "manual": manual, "conf": conferir(manual), "nome": nome, "erro": erro,
            "horarios": manual.horarios.all(),
        })

    def get(self, request, pk):
        manual = get_object_or_404(GradeManual, pk=pk)
        return self._tela(request, manual, manual.nome)

    def post(self, request, pk):
        from ..services.manual_para_horario import transformar

        manual = get_object_or_404(GradeManual, pk=pk)
        nome = request.POST.get("nome", "").strip()[:120]
        if not nome:
            return self._tela(request, manual, nome, "Informe o nome do horário.")
        grade, conf = transformar(manual, nome, request.user)
        texto = f"Horário '{grade.nome}' criado a partir do manual com {len(conf.aulas)} aula(s)."
        if conf.completo:
            messages.success(request, texto + " Confira e publique quando quiser.")
        else:
            messages.warning(request, texto + " Há pendências (veja o registro abaixo); publique só depois de conferir.")
        return redirect("horarios:detalhe", pk=grade.pk)


class AtualizarDoManualView(PermissionRequiredMixin, View):
    """Refaz as aulas de um horário de origem manual com o conteúdo atual do horário manual."""

    permission_required = "horarios.change_gradehorario"

    def post(self, request, pk):
        from ..services.manual_para_horario import NaoPodeAtualizar, atualizar

        grade = get_object_or_404(GradeHorario, pk=pk)
        try:
            conf = atualizar(grade)
        except NaoPodeAtualizar as e:
            messages.error(request, str(e))
        else:
            texto = f"Horário atualizado a partir de '{grade.grade_manual.nome}': {len(conf.aulas)} aula(s)."
            (messages.success if conf.completo else messages.warning)(
                request, texto if conf.completo else texto + " Há pendências (veja o registro abaixo).")
        return redirect("horarios:detalhe", pk=grade.pk)
