"""Perfis RAD conforme a planilha de perfis do campus (podem ser editados no admin)."""
from django.db import migrations

PERFIS = [
    # nome, mínimo, máximo, apelidos usados em outras planilhas
    ("CARGO DE DIREÇÃO GERAL", 0, 8, ""),
    ("CARGO DE DIREÇÃO DE ENSINO", 4, 8, ""),
    ("COORDENAÇÃO DE CURSO", 8, 12, ""),
    # A planilha de preferências chama este perfil de "COORDENAÇÃO DIVERSA" (confirmado pela Direção).
    ("COORDENAÇÃO - OUTRAS", 8, 12, "COORDENAÇÃO DIVERSA"),
    ("COORDENAÇÃO DE PROJETO", 8, 16, "COORDENADOR DE PROJETO"),
    ("COORDENAÇÃO CPPD", 8, 16, "INTEGRANTE DE CPPD"),
    ("ATUAÇÃO STRICTO", 8, 12, "ATUANTE EM MESTRADO/DOUTORADO"),
    ("MINISTRANTE", 8, 20, "PROFESSOR MINISTRANTE"),
]


def criar(apps, schema_editor):
    PerfilRAD = apps.get_model("cadastros", "PerfilRAD")
    for nome, minimo, maximo, apelidos in PERFIS:
        PerfilRAD.objects.get_or_create(
            nome=nome, defaults={"min_aulas": minimo, "max_aulas": maximo, "apelidos": apelidos})


class Migration(migrations.Migration):
    dependencies = [("cadastros", "0003_planilhas")]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
