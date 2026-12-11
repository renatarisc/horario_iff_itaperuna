from django.conf import settings
from django.db import models

from apps.cadastros.choices import DiaSemana


class GradeManual(models.Model):
    """Grade montada à mão pela Direção de Ensino (parcial ou completa).

    Na geração automática ela pode ser escolhida em "Usar grade manual": as aulas dela entram
    travadas e o gerador só completa o que falta, sem mudar nada do que foi colocado aqui.
    """

    semestre = models.ForeignKey("cadastros.SemestreLetivo", on_delete=models.CASCADE,
                                 related_name="grades_manuais")
    nome = models.CharField(max_length=120)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "horário manual"
        verbose_name_plural = "horários manuais"
        ordering = ["-atualizado_em"]
        constraints = [models.UniqueConstraint(fields=["semestre", "nome"], name="grade_manual_nome_unico")]

    def __str__(self):
        return self.nome


class AulaManual(models.Model):
    """Um tempo de aula colocado à mão numa grade manual."""

    grade = models.ForeignKey(GradeManual, on_delete=models.CASCADE, related_name="aulas")
    atribuicao = models.ForeignKey("cadastros.Atribuicao", on_delete=models.CASCADE, related_name="aulas_manuais")
    turma = models.ForeignKey("cadastros.Turma", on_delete=models.CASCADE, related_name="+")
    dia = models.PositiveSmallIntegerField(choices=DiaSemana.choices)
    horario = models.ForeignKey("horarios.HorarioAula", on_delete=models.PROTECT, related_name="aulas_manuais")
    usa_laboratorio = models.BooleanField("no laboratório", default=False)

    class Meta:
        verbose_name = "aula do horário manual"
        verbose_name_plural = "aulas do horário manual"
        ordering = ["dia", "horario__inicio"]
        constraints = [
            models.UniqueConstraint(fields=["grade", "turma", "dia", "horario"], name="manual_turma_sem_choque"),
        ]

    def __str__(self):
        return f"{self.get_dia_display()} {self.horario.chave} · {self.atribuicao}"

    def save(self, *args, **kwargs):
        self.turma_id = self.atribuicao.turma_id
        super().save(*args, **kwargs)
