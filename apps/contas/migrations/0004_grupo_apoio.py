"""Cria o grupo Apoio: só vê e imprime os relatórios do horário publicado.

Só acrescenta o grupo, sem permissões (os relatórios pedem apenas login), num sistema já configurado; não mexe em usuários nem em outros dados.
Num banco novo, o comando configurar_grupos cria todos os grupos."""
from django.db import migrations

APOIO = "Apoio"


def criar(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    if not Group.objects.filter(name="Direção de Ensino").exists():
        return
    # Sem permissões: os relatórios pedem apenas login.
    Group.objects.get_or_create(name=APOIO)


def desfazer(apps, schema_editor):
    apps.get_model("auth", "Group").objects.filter(name=APOIO).delete()


class Migration(migrations.Migration):
    dependencies = [("contas", "0003_direcao_inclui_usuario"), ("horarios", "0020_grupos_reserva")]
    operations = [migrations.RunPython(criar, desfazer)]
