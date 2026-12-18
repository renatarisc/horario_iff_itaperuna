from django.contrib import admin

from .models import AtividadeLaboratorio, Aula, AulaManual, GradeHorario, GradeManual, HorarioAula, RegraExcecao


@admin.register(AtividadeLaboratorio)
class AtividadeLaboratorioAdmin(admin.ModelAdmin):
    list_display = ("descricao", "laboratorio", "dia", "semestre")
    list_filter = ("semestre", "laboratorio", "dia")
    filter_horizontal = ("horarios",)


@admin.register(HorarioAula)
class HorarioAulaAdmin(admin.ModelAdmin):
    list_display = ("chave", "turno", "ordem", "inicio", "fim", "apos_intervalo", "extra")
    list_filter = ("turno",)


@admin.register(RegraExcecao)
class RegraExcecaoAdmin(admin.ModelAdmin):
    list_display = ("descricao", "tipo", "semestre", "dia", "ativa")
    list_filter = ("tipo", "semestre", "ativa")
    search_fields = ("descricao",)
    filter_horizontal = ("horarios",)
    autocomplete_fields = ("professor", "turma", "laboratorio", "atribuicao", "curso", "disciplina")


@admin.register(GradeHorario)
class GradeHorarioAdmin(admin.ModelAdmin):
    list_display = ("nome", "semestre", "status", "penalidade", "criado_por", "criado_em")
    list_filter = ("semestre", "status")
    readonly_fields = ("penalidade", "log_geracao", "criado_por", "criado_em", "atualizado_em")


@admin.register(Aula)
class AulaAdmin(admin.ModelAdmin):
    list_display = ("grade", "dia", "horario", "turma", "atribuicao", "professor", "laboratorio", "fixada")
    list_filter = ("grade", "dia", "horario__turno", "turma__curso")
    search_fields = ("professor__nome", "atribuicao__disciplina__nome")
    autocomplete_fields = ("atribuicao", "laboratorio")
    readonly_fields = ("turma", "professor")
    list_select_related = ("grade", "horario", "turma__curso", "atribuicao__disciplina", "professor",
                           "laboratorio")


class AulaManualInline(admin.TabularInline):
    model = AulaManual
    extra = 0
    autocomplete_fields = ("atribuicao",)
    readonly_fields = ("turma",)


@admin.register(GradeManual)
class GradeManualAdmin(admin.ModelAdmin):
    list_display = ("nome", "semestre", "criado_por", "atualizado_em")
    list_filter = ("semestre",)
    inlines = [AulaManualInline]
