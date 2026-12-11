from django.contrib import admin

from .models import (
    AreaConhecimento, AtividadeEnsino, Atribuicao, Curso, Disciplina, Laboratorio, MatrizCurricular, PerfilRAD,
    PreferenciaTurno, Professor, SemestreLetivo, Turma,
)


@admin.register(MatrizCurricular)
class MatrizCurricularAdmin(admin.ModelAdmin):
    list_display = ("curso", "ano", "forma_oferta", "regime", "quantidade_series", "minutos_hora_aula")
    list_filter = ("forma_oferta", "regime")


@admin.register(AtividadeEnsino)
class AtividadeEnsinoAdmin(admin.ModelAdmin):
    list_display = ("professor", "semestre", "tipo", "horas")
    list_filter = ("semestre", "tipo")
    search_fields = ("professor__nome",)


@admin.register(AreaConhecimento)
class AreaConhecimentoAdmin(admin.ModelAdmin):
    list_display = ("nome",)
    search_fields = ("nome",)


class DisciplinaInline(admin.TabularInline):
    model = Disciplina
    extra = 0
    fields = ("matriz", "etapa", "nome", "sigla", "nucleo", "aulas_semanais", "area", "laboratorio",
              "aulas_laboratorio")
    autocomplete_fields = ("area", "laboratorio")


@admin.register(Curso)
class CursoAdmin(admin.ModelAdmin):
    list_display = ("sigla", "nome", "prefixo_turma", "nivel", "turno", "tipo_etapa", "quantidade_etapas", "ativo")
    list_filter = ("nivel", "turno", "ativo")
    search_fields = ("sigla", "nome")
    inlines = [DisciplinaInline]


@admin.register(Turma)
class TurmaAdmin(admin.ModelAdmin):
    list_display = ("__str__", "semestre", "curso", "etapa", "identificador", "codigo", "almoco")
    list_filter = ("semestre", "curso", "etapa")
    search_fields = ("codigo", "curso__sigla", "curso__nome")
    list_select_related = ("curso", "semestre")


@admin.register(Disciplina)
class DisciplinaAdmin(admin.ModelAdmin):
    list_display = ("nome", "sigla", "curso", "matriz", "etapa", "aulas_semanais", "area", "laboratorio")
    list_filter = ("curso", "matriz", "etapa", "area", "laboratorio")
    search_fields = ("sigla", "nome", "curso__sigla")
    autocomplete_fields = ("curso", "area", "laboratorio")
    list_select_related = ("curso", "area", "laboratorio")


@admin.register(Laboratorio)
class LaboratorioAdmin(admin.ModelAdmin):
    list_display = ("sigla", "nome", "bloco", "capacidade", "area_prioritaria")
    search_fields = ("sigla", "nome")
    filter_horizontal = ("cursos",)


class PreferenciaInline(admin.TabularInline):
    model = PreferenciaTurno
    extra = 0


@admin.register(Professor)
class ProfessorAdmin(admin.ModelAdmin):
    list_display = ("nome", "siape", "perfil", "carga_semestre_ativo", "ativo")
    list_filter = ("perfil", "ativo", "areas", "servidor_estudante", "reducao_carga")
    search_fields = ("nome", "siape", "email")
    filter_horizontal = ("areas",)
    autocomplete_fields = ("usuario",)
    inlines = [PreferenciaInline]

    @admin.display(description="carga no semestre ativo")
    def carga_semestre_ativo(self, obj):
        semestre = SemestreLetivo.atual()
        return obj.carga_total(semestre) if semestre else "–"


@admin.register(PerfilRAD)
class PerfilRADAdmin(admin.ModelAdmin):
    list_display = ("nome", "categoria", "min_aulas", "max_aulas", "apelidos")
    search_fields = ("nome", "apelidos")


@admin.register(Atribuicao)
class AtribuicaoAdmin(admin.ModelAdmin):
    list_display = ("turma", "disciplina", "professor", "laboratorio")
    list_filter = ("turma__semestre", "turma__curso", "professor")
    search_fields = ("disciplina__nome", "disciplina__sigla", "professor__nome")
    autocomplete_fields = ("turma", "disciplina", "professor", "laboratorio")
    list_select_related = ("turma__curso", "disciplina__curso", "professor")


@admin.register(PreferenciaTurno)
class PreferenciaTurnoAdmin(admin.ModelAdmin):
    list_display = ("professor", "semestre", "dia", "turno")
    list_filter = ("semestre", "dia", "turno")
    search_fields = ("professor__nome",)
    autocomplete_fields = ("professor",)
