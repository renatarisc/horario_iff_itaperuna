from django.db import models

from ..choices import AreaPrioritaria


class Laboratorio(models.Model):
    """Laboratório. Pode ser compartilhado por vários cursos."""

    nome = models.CharField(max_length=120)
    sigla = models.CharField(max_length=20, unique=True)
    bloco = models.CharField(max_length=20, blank=True)
    capacidade = models.PositiveSmallIntegerField(null=True, blank=True)
    area_prioritaria = models.CharField(
        "área prioritária", max_length=3, choices=AreaPrioritaria.choices, blank=True,
    )
    cursos = models.ManyToManyField(
        "cadastros.Curso", blank=True, related_name="laboratorios",
        verbose_name="cursos que utilizam este laboratório",
    )
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        verbose_name = "laboratório"
        verbose_name_plural = "laboratórios"
        ordering = ["sigla"]

    def __str__(self):
        return f"{self.sigla} – {self.nome}"
