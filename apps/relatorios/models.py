import base64
from functools import cached_property

from django.db import models


class Local(models.TextChoices):
    NAO_EXIBIR = "", "Não exibir"
    CABECALHO = "CAB", "Cabeçalho"
    RODAPE = "ROD", "Rodapé"
    AMBOS = "AMB", "Cabeçalho e rodapé"


class Lado(models.TextChoices):
    ESQUERDA = "ESQ", "À esquerda"
    DIREITA = "DIR", "À direita"


class ConfiguracaoRelatorio(models.Model):
    """Cabeçalho e rodapé dos relatórios impressos e das planilhas exportadas (registro único).

    O endereço da ferramenta nunca é exibido.
    """

    nome_instituicao = models.CharField("nome da instituição", max_length=200, blank=True)
    local_nome = models.CharField("onde exibir o nome", max_length=3, choices=Local.choices, blank=True,
                                  default=Local.CABECALHO)
    logo = models.BinaryField("logo", blank=True, null=True, editable=True)
    logo_tipo = models.CharField(max_length=40, blank=True)
    local_logo = models.CharField("onde exibir a logo", max_length=3, choices=Local.choices, blank=True,
                                  default=Local.CABECALHO)
    exibir_data_hora = models.BooleanField("exibir data e hora de geração", default=True)
    local_data_hora = models.CharField(
        "onde exibir a data e hora", max_length=3, blank=True, default=Local.RODAPE,
        choices=[(Local.CABECALHO, Local.CABECALHO.label), (Local.RODAPE, Local.RODAPE.label),
                 (Local.AMBOS, Local.AMBOS.label)])
    exibir_creditos = models.BooleanField("exibir os créditos da ferramenta (Teacher Clock)", default=False)
    local_creditos = models.CharField(
        "onde exibir os créditos", max_length=3, default=Local.RODAPE,
        choices=[(Local.CABECALHO, Local.CABECALHO.label), (Local.RODAPE, Local.RODAPE.label)])
    lado_creditos = models.CharField("lado dos créditos", max_length=3, choices=Lado.choices, default=Lado.DIREITA)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "cabeçalho e rodapé dos relatórios"
        verbose_name_plural = "cabeçalho e rodapé dos relatórios"

    def __str__(self):
        return "Cabeçalho e rodapé dos relatórios"

    @classmethod
    def atual(cls) -> "ConfiguracaoRelatorio":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def logo_data_uri(self) -> str:
        if not self.logo:
            return ""
        return f"data:{self.logo_tipo};base64,{base64.b64encode(bytes(self.logo)).decode()}"

    @staticmethod
    def _em(local, onde):
        return local == onde or local == Local.AMBOS

    def itens(self, onde) -> dict:
        """O que aparece no cabeçalho (CAB) ou no rodapé (ROD)."""
        return {
            "nome": self.nome_instituicao if self.nome_instituicao and self._em(self.local_nome, onde) else "",
            "logo": self.logo_data_uri if self._em(self.local_logo, onde) else "",
            "data_hora": self.exibir_data_hora and self._em(self.local_data_hora, onde),
            # "ESQ" ou "DIR" quando os créditos do Teacher Clock ficam nesta faixa.
            "creditos": self.lado_creditos if self.exibir_creditos and self.local_creditos == onde else "",
        }

    @cached_property
    def cabecalho(self):
        return self.itens(Local.CABECALHO)

    @cached_property
    def rodape(self):
        return self.itens(Local.RODAPE)
