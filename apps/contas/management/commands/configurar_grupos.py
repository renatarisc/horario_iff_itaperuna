from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError

from apps.contas.grupos import PERMISSOES


class Command(BaseCommand):
    help = "Cria/atualiza os grupos de acesso (Direção de Ensino, Coordenação, Professor, Apoio)."

    def handle(self, *args, **options):
        for nome, codigos in PERMISSOES.items():
            grupo, criado = Group.objects.get_or_create(name=nome)
            perms = []
            for codigo in codigos:
                app_label, codename = codigo.split(".")
                try:
                    perms.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
                except Permission.DoesNotExist as exc:
                    raise CommandError(f"Permissão inexistente: {codigo}. Rode as migrações antes.") from exc
            grupo.permissions.set(perms)
            acao = "criado" if criado else "atualizado"
            self.stdout.write(self.style.SUCCESS(f"Grupo '{nome}' {acao} com {len(perms)} permissões."))
