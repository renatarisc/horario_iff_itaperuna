"""Horários oficiais da noite confirmados pela Direção (corrige os da 0002, que eram do levantamento).

N1 18h10–19h00 · N2 19h00–19h50 · intervalo 19h50–20h10 · N3 20h10–21h00 · N4 21h00–21h50.
"""
from datetime import time

from django.db import migrations

NOITE = [
    (1, time(18, 10), time(19, 0), False),
    (2, time(19, 0), time(19, 50), False),
    (3, time(20, 10), time(21, 0), True),   # intervalo 19h50–20h10
    (4, time(21, 0), time(21, 50), False),
]

ANTES = [
    (1, time(18, 10), time(18, 50), False),
    (2, time(18, 50), time(19, 40), False),
    (3, time(20, 10), time(21, 0), True),
    (4, time(21, 0), time(21, 50), False),
]


def _gravar(apps, tabela):
    HorarioAula = apps.get_model("horarios", "HorarioAula")
    for ordem, inicio, fim, apos in tabela:
        HorarioAula.objects.update_or_create(
            turno="N", ordem=ordem, defaults={"inicio": inicio, "fim": fim, "apos_intervalo": apos})


class Migration(migrations.Migration):
    dependencies = [("horarios", "0012_excecao_noturno_separado")]
    operations = [migrations.RunPython(lambda apps, se: _gravar(apps, NOITE), lambda apps, se: _gravar(apps, ANTES))]
