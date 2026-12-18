"""Direção de Ensino passa a poder incluir usuários (editar e excluir continuam só com o administrador).

Só acrescenta a permissão ao grupo, se ele já existir; não mexe em usuários nem em outros dados."""
from django.contrib.auth.management import create_permissions
from django.db import migrations

DIRECAO = "Direção de Ensino"


def liberar(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    grupo = Group.objects.filter(name=DIRECAO).first()
    if grupo is None:  # banco novo: o comando configurar_grupos já dá a permissão
        return
    config = apps.get_app_config("contas")
    config.models_module = True
    create_permissions(config, apps=apps, verbosity=0)
    perm = Permission.objects.filter(content_type__app_label="contas", codename="add_usuario").first()
    if perm:
        grupo.permissions.add(perm)


def desfazer(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    grupo = Group.objects.filter(name=DIRECAO).first()
    perm = Permission.objects.filter(content_type__app_label="contas", codename="add_usuario").first()
    if grupo and perm:
        grupo.permissions.remove(perm)


class Migration(migrations.Migration):
    dependencies = [("contas", "0002_cursos_do_coordenador"), ("auth", "0012_alter_user_first_name_max_length")]
    operations = [migrations.RunPython(liberar, desfazer)]
