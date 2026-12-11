from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from ..choices import FORMA_OFERTA_DO_NIVEL, FormaOferta, Nucleo, TipoEtapa

SEMANAS_PADRAO = {TipoEtapa.ANO: 40, TipoEtapa.PERIODO: 20}


def _horas(valor) -> Decimal:
    return Decimal(valor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class MatrizCurricular(models.Model):
    """Matriz curricular de um curso, identificada pelo ano de implantação.

    Os componentes curriculares são as disciplinas do curso com `matriz` igual ao ano
    desta matriz; a série/período do componente é o campo `etapa` da disciplina.
    """

    curso = models.ForeignKey("cadastros.Curso", on_delete=models.PROTECT, related_name="matrizes")
    ano = models.PositiveSmallIntegerField(
        "ano de implantação", validators=[MinValueValidator(1990), MaxValueValidator(2100)])
    forma_oferta = models.CharField("forma de oferta", max_length=3, choices=FormaOferta.choices)
    regime = models.CharField(max_length=3, choices=TipoEtapa.choices)
    quantidade_series = models.PositiveSmallIntegerField(
        "quantidade de séries/períodos", validators=[MinValueValidator(1), MaxValueValidator(10)])
    minutos_hora_aula = models.PositiveSmallIntegerField(
        "minutos da hora/aula", default=50, validators=[MinValueValidator(1), MaxValueValidator(120)],
        help_text="Duração de uma hora/aula no campus (padrão: 50 minutos).",
    )
    semanas_letivas = models.PositiveSmallIntegerField(
        "semanas letivas por série/período", null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text="Usado para converter aulas semanais em carga horária. Vazio = 40 (anual) ou 20 (semestral).",
    )
    horas_estagio = models.DecimalField(
        "estágio profissional supervisionado (h) – não obrigatório", max_digits=7, decimal_places=2,
        null=True, blank=True,
    )
    horas_atividades_complementares = models.DecimalField(
        "atividades complementares (h)", max_digits=7, decimal_places=2, null=True, blank=True,
        help_text="Deixe vazio se o curso não tem atividades complementares.",
    )
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        verbose_name = "matriz curricular"
        verbose_name_plural = "matrizes curriculares"
        ordering = ["curso__nome", "-ano"]
        constraints = [models.UniqueConstraint(fields=["curso", "ano"], name="matriz_unica")]

    def __str__(self):
        return f"{self.curso.nome} – matriz {self.ano}"

    @classmethod
    def padrao_para(cls, curso, ano):
        return cls(curso=curso, ano=ano, forma_oferta=FORMA_OFERTA_DO_NIVEL.get(curso.nivel, FormaOferta.SUPERIOR),
                   regime=curso.tipo_etapa, quantidade_series=curso.quantidade_etapas)

    def clean(self):
        if self.regime == TipoEtapa.ANO and self.quantidade_series and self.quantidade_series > 3:
            raise ValidationError({"quantidade_series": "Matrizes de regime anual têm no máximo 3 séries."})

    @property
    def semanas(self) -> int:
        return self.semanas_letivas or SEMANAS_PADRAO.get(self.regime, 40)

    @property
    def rotulo_serie(self) -> str:
        return "série" if self.regime == TipoEtapa.ANO else "período"

    @property
    def ordinal(self) -> str:
        return "ª" if self.regime == TipoEtapa.ANO else "º"

    @property
    def total_da_serie(self) -> str:
        return "Total da série" if self.regime == TipoEtapa.ANO else "Total do período"

    def componentes(self):
        from .academico import Disciplina

        return Disciplina.objects.filter(curso_id=self.curso_id, matriz=self.ano).select_related("area")

    def horas_do_componente(self, disciplina) -> Decimal:
        return _horas(Decimal(disciplina.aulas_semanais * self.semanas * self.minutos_hora_aula) / 60)

    def quadro(self) -> dict:
        """Componentes por série com carga em h/a e em horas, e os totais da matriz."""
        por_serie = defaultdict(list)
        soma_nucleo = defaultdict(Decimal)
        soma_ha_nucleo = defaultdict(int)
        for d in self.componentes().order_by("etapa", "nucleo", "nome"):
            horas = self.horas_do_componente(d)
            total_ha = d.aulas_semanais * self.semanas
            por_serie[d.etapa].append({"disciplina": d, "total_ha": total_ha, "horas": horas})
            soma_nucleo[d.nucleo] += horas
            soma_ha_nucleo[d.nucleo] += total_ha

        series = []
        for etapa in sorted(por_serie, key=lambda e: (e is None, e or 0)):
            itens = por_serie[etapa]
            series.append({
                "etapa": etapa,
                "itens": itens,
                "aulas_semanais": sum(i["disciplina"].aulas_semanais for i in itens),
                "total_ha": sum(i["total_ha"] for i in itens),
                "horas": sum((i["horas"] for i in itens), Decimal(0)),
            })

        b, p, t = (soma_nucleo[n] for n in (Nucleo.BASICO, Nucleo.POLITECNICO, Nucleo.TECNOLOGICO))
        sem_nucleo = soma_nucleo[""]
        estagio = self.horas_estagio or Decimal(0)
        complementares = self.horas_atividades_complementares
        total = b + p + t + sem_nucleo
        totais = [
            ("Subtotal do Núcleo Básico", b),
            ("Subtotal do Núcleo Politécnico", p),
            ("Subtotal do Núcleo Tecnológico", t),
            ("Subtotal do Núcleo Básico + Núcleo Politécnico", b + p),
            ("Subtotal do Núcleo Básico + Núcleo Politécnico + Núcleo Tecnológico", b + p + t),
            ("Total de Horas de Estágio Profissional Supervisionado (não obrigatório)", estagio),
            ("Carga Horária Total (obrigatória)", total),
            ("Carga Horária Total da parte profissionalizante (Politécnico + Tecnológico)", p + t),
            ("Atividades Complementares", complementares if complementares is not None else None),
            ("Carga Horária Total + Atividades Complementares + Estágio Profissional Supervisionado "
             "(não obrigatório)", total + (complementares or 0) + estagio),
        ]
        return {
            "series": series,
            "totais": totais,
            "sem_nucleo": sem_nucleo,
            "sem_nucleo_qtd": sum(1 for s in series for i in s["itens"] if not i["disciplina"].nucleo),
            "sem_serie": None in por_serie,
            "ha_por_nucleo": dict(soma_ha_nucleo),
        }
