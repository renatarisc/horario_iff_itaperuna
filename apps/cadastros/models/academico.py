from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.texto import abreviar

from ..choices import TURNOS_DO_CURSO, Nivel, Nucleo, TipoEtapa, TurnoCurso


class SemestreLetivo(models.Model):
    """Os horários são construídos por semestre letivo (ex.: 2026.1)."""

    ano = models.PositiveSmallIntegerField(validators=[MinValueValidator(2000)])
    semestre = models.PositiveSmallIntegerField(choices=[(1, "1º"), (2, "2º")])
    ativo = models.BooleanField(
        default=False, help_text="Semestre em planejamento/execução. Apenas um pode estar ativo."
    )

    class Meta:
        verbose_name = "semestre letivo"
        verbose_name_plural = "semestres letivos"
        ordering = ["-ano", "-semestre"]
        constraints = [
            models.UniqueConstraint(fields=["ano", "semestre"], name="semestre_unico"),
            models.UniqueConstraint(
                fields=["ativo"], condition=models.Q(ativo=True), name="um_semestre_ativo"
            ),
        ]

    def __str__(self):
        return f"{self.ano}.{self.semestre}"

    @classmethod
    def atual(cls):
        return cls.objects.filter(ativo=True).first() or cls.objects.first()


class AreaConhecimento(models.Model):
    """Área de atuação de professores e área das disciplinas."""

    nome = models.CharField(max_length=100, unique=True)

    class Meta:
        verbose_name = "área de conhecimento"
        verbose_name_plural = "áreas de conhecimento"
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class Curso(models.Model):
    nome = models.CharField(max_length=150)
    sigla = models.CharField(max_length=20, unique=True)
    prefixo_turma = models.CharField(
        "prefixo das turmas", max_length=20, blank=True,
        help_text="Como as turmas deste curso aparecem nas planilhas (ex.: INFO em INFO1A).",
    )
    nivel = models.CharField(max_length=2, choices=Nivel.choices)
    turno = models.CharField(max_length=3, choices=TurnoCurso.choices)
    tipo_etapa = models.CharField(
        "regime", max_length=3, choices=TipoEtapa.choices,
        help_text="Anual (séries/anos, ex.: técnicos integrados) ou semestral (períodos, ex.: graduações).",
    )
    quantidade_etapas = models.PositiveSmallIntegerField(
        "quantidade de anos/períodos", validators=[MinValueValidator(1), MaxValueValidator(10)]
    )
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return f"{self.sigla} – {self.nome} ({self.get_nivel_display()}, {self.get_turno_display()})"

    @property
    def turnos(self) -> tuple[str, ...]:
        return TURNOS_DO_CURSO[self.turno]

    def clean(self):
        if self.tipo_etapa == TipoEtapa.ANO and self.quantidade_etapas and self.quantidade_etapas > 3:
            raise ValidationError({"quantidade_etapas": "Cursos de regime anual têm no máximo 3 anos."})


class Turma(models.Model):
    """Turma de um ano/período de um curso em um semestre letivo (1 a 3 por etapa)."""

    class Almoco(models.TextChoices):
        AUTOMATICO = "", "Automático (o sistema equilibra)"
        CEDO = "M5", "11h20 às 12h10 (sem a 5ª aula da manhã)"
        TARDE = "T1", "12h20 às 13h10 (sem a 1ª aula da tarde)"

    semestre = models.ForeignKey(SemestreLetivo, on_delete=models.PROTECT, related_name="turmas")
    curso = models.ForeignKey(Curso, on_delete=models.PROTECT, related_name="turmas")
    etapa = models.PositiveSmallIntegerField(
        "ano/período", validators=[MinValueValidator(1), MaxValueValidator(10)]
    )
    identificador = models.CharField(max_length=5, blank=True, default="A",
                                     help_text="Ex.: A, B, C. Vazio quando há uma só turma.")
    codigo = models.CharField(
        "código", max_length=30, blank=True,
        help_text="Código usado nas planilhas (ex.: INFO1A). Preenchido pela importação.",
    )
    almoco = models.CharField(
        "horário de almoço", max_length=2, choices=Almoco.choices, blank=True, default="",
        help_text="Somente para cursos integrais.",
    )
    sala = models.CharField(max_length=30, blank=True,
                            help_text="Opcional. Ex.: B10, B11. Aparece no horário impresso da turma.")

    class Meta:
        ordering = ["curso__sigla", "etapa", "identificador"]
        constraints = [
            models.UniqueConstraint(
                fields=["semestre", "curso", "etapa", "identificador"], name="turma_unica"
            )
        ]

    def __str__(self):
        if self.codigo:
            return self.codigo
        sufixo = "º ano" if self.curso.tipo_etapa == TipoEtapa.ANO else "º período"
        return f"{self.curso.sigla} {self.etapa}{sufixo} {self.identificador}".strip()

    def clean(self):
        if self.curso_id and self.etapa and self.etapa > self.curso.quantidade_etapas:
            raise ValidationError({"etapa": f"O curso tem apenas {self.curso.quantidade_etapas} etapas."})
        if self.almoco and self.curso_id and self.curso.turno != TurnoCurso.INTEGRAL:
            raise ValidationError({"almoco": "Horário de almoço só se aplica a cursos integrais."})


class Disciplina(models.Model):
    """Disciplina (componente curricular) da matriz de um curso.

    A matriz é identificada pelo curso + ano (`matriz`); a série/período é `etapa`.
    """

    curso = models.ForeignKey(Curso, on_delete=models.PROTECT, related_name="disciplinas")
    matriz = models.PositiveSmallIntegerField(
        "matriz curricular", null=True, blank=True, help_text="Ano da matriz (ex.: 2025)."
    )
    etapa = models.PositiveSmallIntegerField(
        "ano/período", null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Se vazio, é deduzido pela turma na importação da alocação.",
    )
    nome = models.CharField(max_length=150)
    sigla = models.CharField(max_length=20, blank=True, help_text="Vazio = gerada a partir do nome.")
    aulas_semanais = models.PositiveSmallIntegerField(
        "aulas semanais (h/a)", validators=[MinValueValidator(1), MaxValueValidator(20)]
    )
    area = models.ForeignKey(
        AreaConhecimento, on_delete=models.PROTECT, null=True, blank=True, related_name="disciplinas",
        verbose_name="área",
        help_text="Usada para sugerir docentes da mesma área na alocação automática.",
    )
    nucleo = models.CharField(
        "núcleo", max_length=1, choices=Nucleo.choices, blank=True,
        help_text="Núcleo do componente curricular na matriz (pode ser preenchido depois).",
    )
    laboratorio = models.ForeignKey(
        "cadastros.Laboratorio", on_delete=models.PROTECT, null=True, blank=True,
        related_name="disciplinas", verbose_name="laboratório padrão",
        help_text="Usado quando a atribuição da turma (Cadastros › Atribuições de disciplinas) não "
                  "informa laboratório. Se a atribuição informar, vale o da atribuição.",
    )
    aulas_laboratorio = models.PositiveSmallIntegerField(
        "aulas no laboratório (h/a)", null=True, blank=True,
        help_text="Quantas das aulas semanais exigem o laboratório. Vazio = todas.",
    )

    class Meta:
        ordering = ["curso__sigla", "etapa", "nome"]
        constraints = [
            models.UniqueConstraint(fields=["curso", "matriz", "nome"], name="disciplina_unica")
        ]

    def __str__(self):
        etapa = f" {self.etapa}" if self.etapa else ""
        return f"{self.nome} ({self.curso.sigla}{etapa})"

    def save(self, *args, **kwargs):
        if not self.sigla:
            self.sigla = abreviar(self.nome)
        super().save(*args, **kwargs)

    @property
    def total_aulas_laboratorio(self) -> int:
        if not self.laboratorio_id:
            return 0
        if self.aulas_laboratorio is None:
            return self.aulas_semanais
        return min(self.aulas_laboratorio, self.aulas_semanais)

    def clean(self):
        if self.curso_id and self.etapa and self.etapa > self.curso.quantidade_etapas:
            raise ValidationError({"etapa": f"O curso tem apenas {self.curso.quantidade_etapas} etapas."})
        if self.aulas_laboratorio and not self.laboratorio_id:
            raise ValidationError({"laboratorio": "Informe o laboratório."})

