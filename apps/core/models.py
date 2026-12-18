from calendar import monthrange
from datetime import date

from django.db import models


def um_mes_depois(dia: date) -> date:
    """Mesmo dia no mês seguinte (ou o último dia, se o mês seguinte for mais curto)."""
    ano, mes = (dia.year + 1, 1) if dia.month == 12 else (dia.year, dia.month + 1)
    return date(ano, mes, min(dia.day, monthrange(ano, mes)[1]))


class ConfiguracaoSistema(models.Model):
    """Dados do site hospedado (registro único). Hoje: até quando a hospedagem gratuita vale."""

    validade_site = models.DateField("site vale até", null=True, blank=True)

    class Meta:
        verbose_name = "configuração do sistema"

    @classmethod
    def atual(cls):
        return cls.objects.get_or_create(pk=1)[0]
