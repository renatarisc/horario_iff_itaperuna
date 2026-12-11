from django.shortcuts import get_object_or_404, redirect
from django.views.generic import TemplateView

from apps.cadastros.models import AreaConhecimento, Laboratorio, Professor
from apps.cadastros.choices import AreaPrioritaria

from .. import metricas, painel
from ..services import grade_do_professor, grade_dos_laboratorios, posicoes_do_pedido
from .base import GradeAcessoMixin


def _inteiro(valor):
    return int(valor) if valor and str(valor).isdigit() else None


def _opcoes_busca(grade):
    """Docentes com aulas na grade, para a busca por nome."""
    return Professor.objects.filter(aulas__grade=grade).distinct().order_by("nome_ordem")


class ProfessorRelatorioView(GradeAcessoMixin, TemplateView):
    """Ficha do docente: métricas, horário semanal, atividades de ensino e evolução por semestre."""

    template_name = "relatorios/professor.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        professor = get_object_or_404(Professor, pk=self.kwargs["professor_id"])
        grade = self.get_grade()
        m = metricas.com_faixa(metricas.metricas_da_grade(grade, [professor.id]))[0]
        ctx.update(titulo=professor.nome, professor=professor, m=m,
                   quadro=grade_do_professor(grade, professor, posicoes_do_pedido(self.request)),
                   atividades=professor.atividades_ensino.filter(semestre=grade.semestre),
                   evolucao=painel.evolucao([professor.id]),
                   pode_ver_painel=self.request.user.has_perm("horarios.add_gradehorario"),
                   opcoes_busca=_opcoes_busca(grade))
        return ctx


class TodosProfessoresView(GradeAcessoMixin, TemplateView):
    """Painel dos docentes: busca, indicadores e situação da carga de cada um diante do perfil RAD."""

    template_name = "relatorios/painel_docentes.html"
    ORDENS = {"situacao": "Situação", "carga": "Maior carga", "nome": "Nome"}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        grade = self.get_grade()
        get = self.request.GET
        todas = metricas.metricas_da_grade(grade)
        area_id = _inteiro(get.get("area"))
        da_area = [m for m in todas if not area_id or any(a.id == area_id for a in m["professor"].areas.all())]
        situacao = get.get("situacao") if get.get("situacao") in metricas.SITUACOES else ""
        lista = [m for m in da_area if not situacao or m["situacao"] == situacao]
        ordem = get.get("ordem") if get.get("ordem") in self.ORDENS else "situacao"
        if ordem == "carga":
            lista.sort(key=lambda m: (-m["total"], m["professor"].nome_ordem))
        elif ordem == "situacao":
            lista.sort(key=lambda m: (metricas.ORDEM_SITUACAO[m["situacao"]], -m["total"]))
        ctx.update(
            titulo="Painel dos docentes", lista=metricas.com_faixa(lista), resumo=metricas.resumo(da_area),
            areas=AreaConhecimento.objects.filter(professores__aulas__grade=grade).distinct().order_by("nome"),
            area_id=area_id, situacao=situacao, ordem=ordem, ordens=self.ORDENS,
            filtrado=bool(area_id or situacao or get.get("ordem")),
            ocupacoes=painel.ocupacoes(),
        )
        return ctx


class CompararProfessoresView(GradeAcessoMixin, TemplateView):
    """Métricas de até MAX_COMPARAR docentes lado a lado, com a evolução no mesmo gráfico.

    Até LADO_A_LADO docentes, cada um é uma coluna; com mais (ex.: a área inteira), cada um vira uma linha.
    """

    template_name = "relatorios/comparar.html"
    MAX_COMPARAR = 20
    LADO_A_LADO = 4
    LINHAS = [
        ("total", "Carga total (h/a)"), ("aulas", "Aulas"), ("ensino", "Atividades de ensino"),
        ("faixa", "Faixa do perfil RAD"), ("situacao_rotulo", "Situação"), ("dias", "Dias com aula"),
        ("max_dia", "Máximo de aulas num dia"), ("janelas", "Janelas (tempos vagos)"),
        ("preferencias", "Preferências atendidas"), ("turmas", "Turmas"), ("disciplinas", "Disciplinas"),
        ("cursos", "Cursos"),
    ]

    def _ids(self):
        ids = []
        for v in self.request.GET.getlist("prof"):
            if v.isdigit() and int(v) not in ids:
                ids.append(int(v))
        return ids

    def get(self, request, *args, **kwargs):
        area_id = _inteiro(request.GET.get("area"))
        if request.GET.get("todos_area") and area_id:
            # Acrescenta todos os docentes da área e volta para um endereço limpo (sem o botão na URL).
            ids = self._ids()
            ids += [p.id for p in _opcoes_busca(self.get_grade()).filter(areas__id=area_id) if p.id not in ids]
            query = "&".join(f"prof={i}" for i in ids[:self.MAX_COMPARAR])
            return redirect(f"{request.path}?{query}&area={area_id}")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        grade = self.get_grade()
        ids = self._ids()[:self.MAX_COMPARAR]
        area_id = _inteiro(self.request.GET.get("area"))
        sufixo_area = f"&area={area_id}" if area_id else ""
        por_id = {m["professor"].id: m for m in metricas.metricas_da_grade(grade, ids)}
        colunas = metricas.com_faixa([por_id[i] for i in ids if i in por_id])
        for m in colunas:
            outros = "&".join(f"prof={o}" for o in ids if o != m["professor"].id)
            m["remover_url"] = "?" + outros + sufixo_area
            m["faixa"] = f"{m['minimo']}–{m['limite']}" if m["limite"] is not None else "sem perfil"
            m["preferencias"] = f"{m['preferencias']}%" if m["preferencias"] is not None else "–"
        for m in colunas:
            m["valores"] = [m[c] for c, _ in self.LINHAS]
        linhas = [{"rotulo": r, "valores": [m[c] for m in colunas]} for c, r in self.LINHAS]
        opcoes = _opcoes_busca(grade)
        if area_id:
            opcoes = opcoes.filter(areas__id=area_id)
        ctx.update(titulo="Comparar docentes", colunas=colunas, linhas=linhas, ids=ids,
                   lado_a_lado=len(colunas) <= self.LADO_A_LADO, metricas_cols=self.LINHAS,
                   limpar_url="?" + sufixo_area.lstrip("&"), max_series=painel.MAX_SERIES,
                   cabe_mais=len(ids) < self.MAX_COMPARAR, max_comparar=self.MAX_COMPARAR,
                   opcoes=[p for p in opcoes if p.id not in ids], area_id=area_id,
                   areas=AreaConhecimento.objects.filter(professores__aulas__grade=grade).distinct().order_by("nome"),
                   evolucao=painel.evolucao(ids) if ids else None)
        return ctx


class HorariosProfessoresView(GradeAcessoMixin, TemplateView):
    """Horário semanal de todos os docentes, em sequência (para imprimir)."""

    template_name = "relatorios/horarios_professores.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        grade = self.get_grade()
        ctx.update(titulo="Horários de todos os professores",
                   quadros=[grade_do_professor(grade, p) for p in _opcoes_busca(grade)])
        return ctx


class LaboratoriosRelatorioView(GradeAcessoMixin, TemplateView):
    """Ocupação semanal dos laboratórios (aulas + atividades extras), com filtros."""

    template_name = "relatorios/laboratorios.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        area = self.request.GET.get("area", "")
        lab_id = _inteiro(self.request.GET.get("laboratorio"))
        labs = Laboratorio.objects.order_by("sigla")
        if area:
            labs = labs.filter(area_prioritaria=area)
        if lab_id:
            labs = labs.filter(pk=lab_id)
        ctx.update(
            titulo="Ocupação dos laboratórios",
            quadros=grade_dos_laboratorios(self.get_grade(), labs),
            areas=AreaPrioritaria.choices, area=area, lab_id=lab_id,
            todos_labs=Laboratorio.objects.order_by("sigla"),
        )
        return ctx
