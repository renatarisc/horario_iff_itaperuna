"""Tempos de aula oficiais do Campus Itaperuna e o bloqueio das reuniões de quarta."""
from datetime import time

from django.db import migrations

# (turno, ordem, início, fim, logo após o intervalo)
HORARIOS = [
    ("M", 1, time(7, 30), time(8, 20), False),
    ("M", 2, time(8, 20), time(9, 10), False),
    ("M", 3, time(9, 40), time(10, 30), True),    # intervalo 09h10–09h40
    ("M", 4, time(10, 30), time(11, 20), False),
    ("M", 5, time(11, 20), time(12, 10), False),
    ("T", 1, time(12, 20), time(13, 10), False),
    ("T", 2, time(13, 10), time(14, 0), False),
    ("T", 3, time(14, 0), time(14, 50), False),
    ("T", 4, time(15, 20), time(16, 10), True),   # intervalo 14h50–15h20
    ("T", 5, time(16, 10), time(17, 0), False),
    ("T", 6, time(17, 0), time(17, 50), False),
    # Noite conforme o levantamento inicial. Os horários oficiais (N1 18h10–19h00, N2 19h00–19h50,
    # intervalo 19h50–20h10) são gravados pela migração 0013.
    ("N", 1, time(18, 10), time(18, 50), False),
    ("N", 2, time(18, 50), time(19, 40), False),
    ("N", 3, time(20, 10), time(21, 0), True),    # intervalo 19h40–20h10
    ("N", 4, time(21, 0), time(21, 50), False),
]

QUARTA = 2


def criar(apps, schema_editor):
    HorarioAula = apps.get_model("horarios", "HorarioAula")
    RegraExcecao = apps.get_model("horarios", "RegraExcecao")
    for turno, ordem, inicio, fim, apos in HORARIOS:
        HorarioAula.objects.update_or_create(
            turno=turno, ordem=ordem, defaults={"inicio": inicio, "fim": fim, "apos_intervalo": apos}
        )
    regra, _ = RegraExcecao.objects.get_or_create(
        tipo="BLQ", semestre=None, dia=QUARTA,
        descricao="Reunião (quarta, 16h10 às 17h50)",
    )
    regra.horarios.set(HorarioAula.objects.filter(turno="T", ordem__in=[5, 6]))


def remover(apps, schema_editor):
    apps.get_model("horarios", "RegraExcecao").objects.filter(
        tipo="BLQ", descricao="Reunião (quarta, 16h10 às 17h50)").delete()
    apps.get_model("horarios", "HorarioAula").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("horarios", "0001_initial")]
    operations = [migrations.RunPython(criar, remover)]
