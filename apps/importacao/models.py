from django.conf import settings
from django.db import models


class ImportacaoRealizada(models.Model):
    """Histórico das importações confirmadas (só para consulta na tela de importação)."""

    tipo = models.CharField("planilha", max_length=40)
    nome_arquivo = models.CharField("arquivo", max_length=255)
    semestre = models.ForeignKey("cadastros.SemestreLetivo", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="+")
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    realizada_em = models.DateTimeField("importada em", auto_now_add=True)

    class Meta:
        ordering = ["-realizada_em"]
        verbose_name = "importação realizada"
        verbose_name_plural = "importações realizadas"

    def __str__(self):
        return f"{self.tipo} – {self.nome_arquivo}"
