"""Máximos de aulas dos perfis RAD A, B, C e Gestão (definidos pela Direção em 10/12/2026).

Atualiza os perfis existentes (comparando o nome sem acentos, maiúsculas e espaços)
e cria os que ainda não existirem. Os valores continuam editáveis na tela "Perfis RAD".
"""
import re
import unicodedata

from django.db import migrations

PERFIS = [
    # nome, máximo de aulas (h/a)
    ("PERFIL GESTÃO (COORDENAÇÃO)", 12),
    ("PERFIL GESTÃO (DIREÇÃO, REITORIA OU PRÓ-REITORIA)", 8),
    ("PERFIL A - 40H", 20),
    ("PERFIL A - 20H", 10),
    ("PERFIL B - 20H", 8),
    ("PERFIL B - 40H", 16),
    ("PERFIL C - 20H", 5),
    ("PERFIL C - 40H", 10),
]


def _chave(texto):
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower())


def atualizar(apps, schema_editor):
    PerfilRAD = apps.get_model("cadastros", "PerfilRAD")
    existentes = {_chave(p.nome): p for p in PerfilRAD.objects.all()}
    for nome, maximo in PERFIS:
        perfil = existentes.get(_chave(nome))
        if perfil is None:
            PerfilRAD.objects.create(nome=nome, min_aulas=0, max_aulas=maximo)
            continue
        perfil.max_aulas = maximo
        perfil.min_aulas = min(perfil.min_aulas, maximo)
        perfil.save(update_fields=["max_aulas", "min_aulas"])


class Migration(migrations.Migration):
    dependencies = [("cadastros", "0012_atividade_ensino_1ha")]
    operations = [migrations.RunPython(atualizar, migrations.RunPython.noop)]
