from django.contrib.auth.models import AbstractUser
from django.db import models


class Usuario(AbstractUser):
    """Usuário do sistema.

    Modelo próprio desde o início do projeto: permite acrescentar campos
    no futuro (ex.: SIAPE, telefone) sem migração dolorosa do auth.User.
    O vínculo com o cadastro de professor fica em cadastros.Professor.usuario.
    """

    cursos_coordenados = models.ManyToManyField(
        "cadastros.Curso", blank=True, related_name="coordenadores", verbose_name="cursos que coordena",
        help_text="Só para o grupo Coordenação: turmas, disciplinas, matrizes e atribuições ficam limitadas a estes cursos.",
    )

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"

    @property
    def eh_diretor(self):
        from .grupos import DIRECAO

        return self.is_superuser or self.groups.filter(name=DIRECAO).exists()

    @property
    def cursos_limitados(self):
        """Ids dos cursos que o usuário pode alterar, ou None quando não há limite.
        Só a Coordenação (sem ser Direção nem administrador) fica limitada aos cursos que coordena."""
        from .grupos import COORDENACAO

        if not hasattr(self, "_cursos_limitados"):
            if self.eh_diretor or not self.groups.filter(name=COORDENACAO).exists():
                self._cursos_limitados = None
            else:
                self._cursos_limitados = set(self.cursos_coordenados.values_list("pk", flat=True))
        return self._cursos_limitados
