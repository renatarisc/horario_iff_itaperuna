from django.contrib.auth.mixins import UserPassesTestMixin


class DirecaoRequiredMixin(UserPassesTestMixin):
    """Restringe a view à Direção de Ensino (ou superusuário)."""

    def test_func(self):
        return self.request.user.eh_diretor
