import uuid

from django.conf import settings
from django.db import models


class ProgressoGeracao(models.Model):
    """Andamento de uma geração de horário feita em segundo plano (lido pela barra de progresso).

    Fica no banco (e não em memória) para funcionar com mais de um processo do servidor.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    total = models.PositiveSmallIntegerField(default=0)
    feitas = models.PositiveSmallIntegerField(default=0)
    etapa = models.CharField(max_length=120, default="Preparando os dados")
    grade = models.ForeignKey("horarios.GradeHorario", on_delete=models.SET_NULL, null=True, blank=True,
                              related_name="+")
    erro = models.TextField(blank=True)
    sugestoes_lote = models.UUIDField(null=True, blank=True)  # sugestões salvas quando nada cumpriu tudo
    concluido = models.BooleanField(default=False)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "progresso de geração"
        verbose_name_plural = "progressos de geração"
