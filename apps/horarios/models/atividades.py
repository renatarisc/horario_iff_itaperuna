from django.core.exceptions import ValidationError
from django.db import models

from apps.cadastros.choices import DiaSemana


class AtividadeLaboratorio(models.Model):
    """Atividade extra (não é aula de uma disciplina) que ocupa um laboratório.

    Ex.: monitoria, projeto de pesquisa, manutenção. O laboratório fica indisponível
    para aulas nos horários escolhidos e a atividade aparece no relatório de laboratórios.
    """

    semestre = models.ForeignKey("cadastros.SemestreLetivo", on_delete=models.CASCADE,
                                 related_name="atividades_laboratorio")
    laboratorio = models.ForeignKey("cadastros.Laboratorio", on_delete=models.CASCADE,
                                    related_name="atividades", verbose_name="laboratório")
    descricao = models.CharField("atividade", max_length=150)
    responsavel = models.ForeignKey("cadastros.Professor", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="atividades_laboratorio", verbose_name="docente responsável")
    responsavel_externo = models.CharField(
        "outro responsável", max_length=150, blank=True, help_text="Quando o responsável não é docente.")
    dia = models.PositiveSmallIntegerField(choices=DiaSemana.choices)
    horarios = models.ManyToManyField("horarios.HorarioAula", related_name="atividades_laboratorio",
                                      verbose_name="horários")
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        verbose_name = "atividade extra em laboratório"
        verbose_name_plural = "atividades extras em laboratórios"
        ordering = ["laboratorio__sigla", "dia"]

    def __str__(self):
        return f"{self.descricao} ({self.laboratorio.sigla}, {self.get_dia_display()})"

    @property
    def nome_responsavel(self) -> str:
        return str(self.responsavel) if self.responsavel_id else self.responsavel_externo

    def conflitos(self, horarios) -> list[str]:
        """Outras atividades no mesmo laboratório, dia e horário."""
        ids = {h.id for h in horarios}
        outras = (AtividadeLaboratorio.objects.filter(semestre_id=self.semestre_id, laboratorio_id=self.laboratorio_id,
                                                      dia=self.dia, horarios__id__in=ids)
                  .exclude(pk=self.pk).distinct())
        return [str(o) for o in outras]

    def validar_horarios(self, horarios):
        conflitos = self.conflitos(horarios)
        if conflitos:
            raise ValidationError("O laboratório já tem atividade neste horário: " + "; ".join(conflitos))
