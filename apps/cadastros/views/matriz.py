from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from ..models import Disciplina, MatrizCurricular


def _matrizes(user):
    """Matrizes que o usuário pode ver/alterar (a Coordenação só as dos seus cursos)."""
    qs = MatrizCurricular.objects.select_related("curso")
    cursos = getattr(user, "cursos_limitados", None)
    return qs if cursos is None else qs.filter(curso__in=cursos)


class MatrizDetalheView(View):
    """Matriz curricular: componentes por série/período com carga horária e os totais."""

    def get(self, request, pk):
        if not request.user.has_perm("cadastros.view_matrizcurricular"):
            raise PermissionDenied
        matriz = get_object_or_404(_matrizes(request.user), pk=pk)
        return render(request, "cadastros/matriz_detalhe.html", {
            "matriz": matriz,
            "quadro": matriz.quadro(),
            "pode_editar": request.user.has_perm("cadastros.change_matrizcurricular"),
            "pode_editar_componentes": request.user.has_perm("cadastros.change_disciplina"),
        })


class ComponenteForm(forms.ModelForm):
    class Meta:
        model = Disciplina
        fields = ["etapa", "nome", "sigla", "nucleo", "aulas_semanais", "area", "laboratorio", "aulas_laboratorio"]
        widgets = {
            "nome": forms.TextInput(attrs={"size": 34}),
            "sigla": forms.TextInput(attrs={"size": 8}),
            "etapa": forms.NumberInput(attrs={"style": "width:4.5em"}),
            "aulas_semanais": forms.NumberInput(attrs={"style": "width:4.5em"}),
            "aulas_laboratorio": forms.NumberInput(attrs={"style": "width:4.5em"}),
        }


class MatrizComponentesView(View):
    """Inclui/edita/exclui os componentes curriculares (disciplinas) de uma matriz."""

    def dispatch(self, request, pk):
        for acao in ("add", "change", "delete"):
            if not request.user.has_perm(f"cadastros.{acao}_disciplina"):
                raise PermissionDenied
        self.matriz = get_object_or_404(_matrizes(request.user), pk=pk)
        self.Formset = forms.modelformset_factory(Disciplina, form=ComponenteForm, extra=5, can_delete=True)
        return super().dispatch(request, pk)

    def _qs(self):
        return self.matriz.componentes().order_by("etapa", "nome")

    def _render(self, formset):
        return render(self.request, "cadastros/matriz_componentes.html", {"matriz": self.matriz, "formset": formset})

    def get(self, request, pk):
        return self._render(self.Formset(queryset=self._qs()))

    def post(self, request, pk):
        formset = self.Formset(request.POST, queryset=self._qs())
        for form in formset.forms:
            form.instance.curso = self.matriz.curso
            form.instance.matriz = self.matriz.ano
        if not formset.is_valid():
            return self._render(formset)
        erros = []
        with transaction.atomic():
            instancias = formset.save(commit=False)
            for obj in formset.deleted_objects:
                if obj.atribuicoes.exists():
                    erros.append(f"“{obj.nome}” tem atribuições e não foi excluída.")
                else:
                    obj.delete()
            for obj in instancias:
                obj.curso = self.matriz.curso
                obj.matriz = self.matriz.ano
                obj.save()
        for e in erros:
            messages.warning(request, e)
        messages.success(request, "Componentes curriculares salvos.")
        if "continuar" in request.POST:
            return redirect("cadastros:matriz_componentes", pk=pk)
        return redirect("cadastros:matriz_detalhe", pk=pk)
