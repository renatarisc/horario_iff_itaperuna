from django.conf import settings
from django.db import models

from apps.cadastros.choices import DiaSemana


class GradeHorario(models.Model):
    """Uma versão do horário de um semestre (gerada automaticamente e/ou ajustada)."""

    class Status(models.TextChoices):
        RASCUNHO = "RAS", "Rascunho"
        PUBLICADO = "PUB", "Publicado"

    class Origem(models.TextChoices):
        AUTOMATICO = "AUT", "Automático"
        MANUAL = "MAN", "Manual"

    semestre = models.ForeignKey("cadastros.SemestreLetivo", on_delete=models.PROTECT,
                                 related_name="grades")
    nome = models.CharField(max_length=120)
    status = models.CharField(max_length=3, choices=Status.choices, default=Status.RASCUNHO)
    origem = models.CharField(max_length=3, choices=Origem.choices, default=Origem.AUTOMATICO,
                              help_text="Automático = gerado pelo sistema; Manual = transformado de um horário manual.")
    grade_manual = models.ForeignKey(
        "horarios.GradeManual", on_delete=models.SET_NULL, null=True, blank=True, related_name="horarios",
        verbose_name="horário manual de origem",
        help_text="Horário manual de onde as aulas vieram (para atualizar a partir dele).",
    )
    penalidade = models.IntegerField(
        default=0, help_text="Soma das penalidades das regras desejáveis (quanto menor, melhor)."
    )
    log_geracao = models.TextField("relatório da geração", blank=True)
    premissas_desativadas = models.JSONField(
        "premissas desmarcadas na geração", default=list, blank=True,
        help_text="Códigos das premissas que não foram consideradas ao gerar esta grade.",
    )
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name="+")
    # Sugestão: gerada quando nenhuma tentativa cumpriu todas as premissas. As sugestões de uma
    # mesma geração têm o mesmo lote; `quebras` diz qual premissa foi descumprida e onde.
    sugestao_lote = models.UUIDField("lote de sugestões", null=True, blank=True, db_index=True)
    quebras = models.JSONField("premissas quebradas", default=list, blank=True)
    # Premissas afrouxadas na busca ampliada que achou este horário (cumpridas no resultado final).
    premissas_afrouxadas = models.JSONField("premissas afrouxadas na busca", default=list, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "horário gerado"
        verbose_name_plural = "horários gerados"
        ordering = ["-criado_em"]
        constraints = [
            models.UniqueConstraint(
                fields=["semestre"], condition=models.Q(status="PUB"), name="uma_grade_publicada"
            )
        ]

    def __str__(self):
        origem = ", manual" if self.do_manual else ""
        return f"{self.semestre} – {self.nome} ({self.get_status_display()}{origem})"

    @property
    def sugestao(self):
        return self.sugestao_lote is not None

    @property
    def premissas_quebradas(self):
        """[(rótulo da premissa, [onde...])] na ordem em que aparecem."""
        grupos = {}
        for q in self.quebras:
            grupos.setdefault(q["rotulo"], []).append(q["onde"])
        return list(grupos.items())

    @property
    def rotulos_afrouxadas(self):
        from apps.horarios.services.premissas import rotulos

        return rotulos(self.premissas_afrouxadas)

    @property
    def quebras_por_premissa(self):
        """[(rótulo da premissa, [quebra (dict)...])] na ordem em que aparecem."""
        grupos = {}
        for q in self.quebras:
            grupos.setdefault(q["rotulo"], []).append(q)
        return list(grupos.items())

    @property
    def do_manual(self):
        return self.origem == self.Origem.MANUAL

    @property
    def publicada(self):
        return self.status == self.Status.PUBLICADO

    @classmethod
    def vigente(cls, semestre):
        """Grade publicada do semestre ou, na falta dela, o rascunho mais recente."""
        if semestre is None:
            return None
        return (
            cls.objects.filter(semestre=semestre, status=cls.Status.PUBLICADO).first()
            or cls.objects.filter(semestre=semestre).first()
        )


class Aula(models.Model):
    """Uma aula (um tempo de 50 min) alocada em uma grade.

    turma, professor e laboratório são copiados da atribuição para que o
    próprio banco garanta, por restrições únicas, que nenhum deles fique em
    dois lugares ao mesmo tempo.
    """

    grade = models.ForeignKey(GradeHorario, on_delete=models.CASCADE, related_name="aulas")
    atribuicao = models.ForeignKey("cadastros.Atribuicao", on_delete=models.CASCADE, related_name="aulas")
    turma = models.ForeignKey("cadastros.Turma", on_delete=models.CASCADE, related_name="+")
    professor = models.ForeignKey("cadastros.Professor", on_delete=models.PROTECT, related_name="aulas")
    laboratorio = models.ForeignKey("cadastros.Laboratorio", on_delete=models.PROTECT, null=True,
                                    blank=True, related_name="aulas", verbose_name="laboratório")
    dia = models.PositiveSmallIntegerField(choices=DiaSemana.choices)
    horario = models.ForeignKey("horarios.HorarioAula", on_delete=models.PROTECT, related_name="aulas")
    fixada = models.BooleanField(
        default=False, help_text="Aula travada: é mantida no lugar ao gerar novamente."
    )

    class Meta:
        ordering = ["dia", "horario__inicio"]
        constraints = [
            models.UniqueConstraint(fields=["grade", "turma", "dia", "horario"], name="turma_sem_choque"),
            models.UniqueConstraint(fields=["grade", "professor", "dia", "horario"],
                                    name="professor_sem_choque"),
            models.UniqueConstraint(
                fields=["grade", "laboratorio", "dia", "horario"], name="laboratorio_sem_choque",
                condition=models.Q(laboratorio__isnull=False),
            ),
        ]

    def __str__(self):
        return f"{self.get_dia_display()} {self.horario.chave} · {self.atribuicao}"

    def save(self, *args, **kwargs):
        self.turma_id = self.atribuicao.turma_id
        self.professor_id = self.atribuicao.professor_id
        super().save(*args, **kwargs)
