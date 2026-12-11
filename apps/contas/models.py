from django.contrib.auth.models import AbstractUser


class Usuario(AbstractUser):
    """Usuário do sistema.

    Modelo próprio desde o início do projeto: permite acrescentar campos
    no futuro (ex.: SIAPE, telefone) sem migração dolorosa do auth.User.
    O vínculo com o cadastro de professor fica em cadastros.Professor.usuario.
    """

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"

    @property
    def eh_diretor(self):
        from .grupos import DIRECAO

        return self.is_superuser or self.groups.filter(name=DIRECAO).exists()
