from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from ..choices import MAX_HORAS_ORIENTACAO
from ..models import AtividadeEnsino, Atribuicao, Professor, SemestreLetivo
from ..services.alocacao_docentes import alocar_docentes


class AtividadeForm(forms.ModelForm):
    class Meta:
        model = AtividadeEnsino
        fields = ["tipo", "detalhamento"]
        widgets = {"detalhamento": forms.Textarea(attrs={"rows": 2, "cols": 50,
                                                         "placeholder": "Descreva nomes dos alunos orientados (um por linha) ou informações sobre a representação"})}

    def clean(self):
        dados = super().clean()
        tipo = dados.get("tipo")
        if tipo and tipo != "NDE" and not (dados.get("detalhamento") or "").strip():
            self.add_error("detalhamento", "Informe os nomes dos alunos orientados.")
        return dados


AtividadesFormset = forms.modelformset_factory(
    AtividadeEnsino, form=AtividadeForm, extra=1, can_delete=True)


class AtividadesProfessorView(View):
    """Atividades de ensino de um docente no semestre ativo (NDE e orientações)."""

    def dispatch(self, request, pk):
        if not request.user.has_perm("cadastros.change_atividadeensino") or \
                not request.user.has_perm("cadastros.add_atividadeensino"):
            raise PermissionDenied
        self.professor = get_object_or_404(Professor, pk=pk)
        self.semestre = SemestreLetivo.atual()
        if self.semestre is None:
            raise Http404("Nenhum semestre letivo cadastrado.")
        return super().dispatch(request, pk)

    def _qs(self):
        return AtividadeEnsino.objects.filter(professor=self.professor, semestre=self.semestre)

    def _render(self, formset):
        return render(self.request, "cadastros/atividades_professor.html", {
            "professor": self.professor, "semestre": self.semestre, "formset": formset,
            "maximo": MAX_HORAS_ORIENTACAO,
        })

    def get(self, request, pk):
        return self._render(AtividadesFormset(queryset=self._qs()))

    def post(self, request, pk):
        formset = AtividadesFormset(request.POST, queryset=self._qs())
        if not formset.is_valid():
            return self._render(formset)
        with transaction.atomic():
            for obj in formset.save(commit=False):
                obj.professor, obj.semestre = self.professor, self.semestre
                obj.save()
            for obj in formset.deleted_objects:
                obj.delete()
        messages.success(request, f"Atividades de ensino de {self.professor} salvas.")
        return redirect("cadastros:atividades_professor", pk=pk)


class AlocarDocentesView(View):
    """Escolhe docentes (por área, equilibrando a carga) para as disciplinas sem professor."""

    def post(self, request):
        if not request.user.has_perm("cadastros.change_atribuicao"):
            raise PermissionDenied
        semestre = SemestreLetivo.atual()
        if semestre is None:
            raise Http404
        pendentes = Atribuicao.objects.filter(turma__semestre=semestre, professor__isnull=True)
        cursos = request.user.cursos_limitados
        if cursos is not None:  # Coordenação: só as disciplinas dos seus cursos
            pendentes = pendentes.filter(turma__curso__in=cursos)
        resultado = alocar_docentes(semestre, pendentes)
        if not resultado.alocadas and not resultado.nao_alocadas:
            messages.info(request, f"Todas as disciplinas de {semestre} já têm docente.")
        for linha in resultado.linhas():
            (messages.warning if "⚠" in linha else messages.success)(request, linha.strip())
        return redirect("cadastros:lista", slug="atribuicoes")
