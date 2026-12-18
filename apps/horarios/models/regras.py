from django.core.exceptions import ValidationError
from django.db import models

from apps.cadastros.choices import DiaSemana, Turno


class HorarioAula(models.Model):
    """Um tempo de aula (50 min) de um turno. Ex.: M1 = 07h30–08h20.

    Os horários oficiais do campus são criados por migração e podem ser
    ajustados pelo admin, caso o campus mude a organização dos tempos.
    """

    turno = models.CharField(max_length=1, choices=Turno.choices)
    ordem = models.PositiveSmallIntegerField(help_text="1ª, 2ª, 3ª... aula do turno")
    inicio = models.TimeField("início")
    fim = models.TimeField()
    apos_intervalo = models.BooleanField(
        "logo após o intervalo", default=False,
        help_text="Marque na primeira aula depois do intervalo do turno.",
    )
    extra = models.BooleanField(
        "tempo extra", default=False,
        help_text="Tempo excepcional (ex.: N5, 21h50–22h40, no noturno): só usado à mão no horário manual; "
                  "o gerador não coloca aula nele e os quadros só o mostram quando há aula.",
    )

    class Meta:
        verbose_name = "horário de aula"
        verbose_name_plural = "horários de aula"
        ordering = ["inicio"]
        constraints = [models.UniqueConstraint(fields=["turno", "ordem"], name="horario_aula_unico")]

    def __str__(self):
        return f"{self.chave} {self.inicio:%Hh%M}–{self.fim:%Hh%M}"

    @property
    def chave(self) -> str:
        return f"{self.turno}{self.ordem}"


class RegraExcecao(models.Model):
    """Regras específicas cadastradas pela Direção de Ensino.

    Sem semestre = vale para todos os semestres (ex.: reunião de quarta à tarde).
    Sem dia = todos os dias. Sem horário = o dia inteiro.
    """

    class Tipo(models.TextChoices):
        BLOQUEIO_GERAL = "BLQ", "Bloqueio geral (nenhuma turma tem aula)"
        BLOQUEIO_CURSO = "BCU", "Reserva de horário para cursos/turmas"
        PROFESSOR_INDISPONIVEL = "PRO", "Professor indisponível"
        TURMA_INDISPONIVEL = "TUR", "Turma sem aula"
        LABORATORIO_INDISPONIVEL = "LAB", "Laboratório indisponível"
        FIXAR_AULA = "FIX", "Fixar aula em dia/horário"
        AULAS_JUNTAS = "JUN", "Aulas seguidas no mesmo dia (exceção à distribuição)"
        NOTURNO_SEPARADO = "NOS", "Curso noturno: tempos podem ficar em dias diferentes (exceção)"

    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    semestre = models.ForeignKey(
        "cadastros.SemestreLetivo", on_delete=models.CASCADE, null=True, blank=True,
        related_name="excecoes", help_text="Vazio = vale para todos os semestres.",
    )
    dia = models.PositiveSmallIntegerField(choices=DiaSemana.choices, null=True, blank=True,
                                           help_text="Vazio = todos os dias.")
    horarios = models.ManyToManyField(
        HorarioAula, blank=True, related_name="excecoes",
        help_text="Vazio = o dia todo. Para fixar aula, escolha exatamente os tempos da aula.",
    )
    professor = models.ForeignKey("cadastros.Professor", on_delete=models.CASCADE, null=True, blank=True)
    turma = models.ForeignKey("cadastros.Turma", on_delete=models.CASCADE, null=True, blank=True)
    laboratorio = models.ForeignKey("cadastros.Laboratorio", on_delete=models.CASCADE, null=True,
                                    blank=True, verbose_name="laboratório")
    atribuicao = models.ForeignKey("cadastros.Atribuicao", on_delete=models.CASCADE, null=True,
                                   blank=True, verbose_name="aula a fixar")
    curso = models.ForeignKey("cadastros.Curso", on_delete=models.CASCADE, null=True, blank=True,
                              help_text="Exceção por curso (todas as disciplinas do curso).")
    cursos = models.ManyToManyField(
        "cadastros.Curso", blank=True, related_name="bloqueios",
        help_text="Cursos cujas turmas ficam sem aula no dia/horário (ex.: Clube de Leitura, "
                  "preparação para olimpíadas).",
    )
    turmas = models.ManyToManyField(
        "cadastros.Turma", blank=True, related_name="bloqueios_curso", verbose_name="turmas atingidas",
        help_text="Reserva de horário: turmas específicas. Curso sem turma marcada = todas as turmas do curso.",
    )
    disciplina = models.ForeignKey("cadastros.Disciplina", on_delete=models.CASCADE, null=True, blank=True,
                                   help_text="Opcional: restringe a exceção do curso a uma disciplina.")
    descricao = models.CharField("descrição/motivo", max_length=255)
    ativa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "regra de exceção"
        verbose_name_plural = "regras de exceção"
        ordering = ["tipo", "dia"]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.descricao}"

    _CAMPO_OBRIGATORIO = {
        Tipo.PROFESSOR_INDISPONIVEL: "professor",
        Tipo.TURMA_INDISPONIVEL: "turma",
        Tipo.LABORATORIO_INDISPONIVEL: "laboratorio",
        Tipo.FIXAR_AULA: "atribuicao",
        Tipo.AULAS_JUNTAS: "atribuicao",
        Tipo.NOTURNO_SEPARADO: "curso",
    }

    def clean(self):
        campo = self._CAMPO_OBRIGATORIO.get(self.tipo)
        if campo and not getattr(self, f"{campo}_id"):
            raise ValidationError({campo: "Obrigatório para este tipo de regra."})
        if self.tipo == self.Tipo.FIXAR_AULA and self.dia is None:
            raise ValidationError({"dia": "Informe o dia em que a aula deve ser fixada."})
        if self.disciplina_id and self.curso_id and self.disciplina.curso_id != self.curso_id:
            raise ValidationError({"disciplina": "A disciplina não é deste curso."})

    def atinge_turma(self, turma_id: int, curso_id: int) -> bool:
        """Reserva de horário: o curso está na regra e, se houver turmas marcadas desse curso,
        a turma é uma delas. Use com `cursos` e `turmas` pré-carregados."""
        if not any(c.id == curso_id for c in self.cursos.all()):
            return False
        do_curso = [t.id for t in self.turmas.all() if t.curso_id == curso_id]
        return not do_curso or turma_id in do_curso

    @property
    def texto_reserva(self) -> str:
        """Motivo com os grupos e docentes, se houver (ex.: "Inglês Nível 1 (Grupo A: Ana · Grupo B: Rui)")."""
        grupos = list(self.grupos.all())
        if not grupos:
            return self.descricao
        return f"{self.descricao} (" + " · ".join(f"{g.nome}: {g.professor.nome}" for g in grupos) + ")"

    @property
    def tempos_por_semana(self) -> int:
        """Quantos tempos a regra ocupa por semana (dia vazio = 5 dias; sem horário = 0, não se conta o dia todo)."""
        return (1 if self.dia is not None else 5) * len(self.horarios.all())


class GrupoReserva(models.Model):
    """Grupo de uma reserva de horário com docente próprio (ex.: Inglês Nível 1 – Grupo A).

    As turmas da reserva ficam sem aula; o docente do grupo fica ocupado nesses tempos e eles
    contam na carga horária dele."""

    regra = models.ForeignKey(RegraExcecao, on_delete=models.CASCADE, related_name="grupos")
    nome = models.CharField("grupo", max_length=60)
    professor = models.ForeignKey("cadastros.Professor", on_delete=models.CASCADE, related_name="grupos_reserva",
                                  verbose_name="docente")
    ordem = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "grupo da reserva de horário"
        verbose_name_plural = "grupos da reserva de horário"
        ordering = ["ordem", "id"]
        constraints = [models.UniqueConstraint(fields=["regra", "professor"], name="grupo_reserva_docente_unico")]

    def __str__(self):
        return f"{self.regra.descricao} – {self.nome} ({self.professor})"


def grupos_do_semestre(semestre, professor_ids=None):
    """Grupos de reservas ativas que valem no semestre (as sem semestre valem em todos)."""
    qs = GrupoReserva.objects.filter(
        regra__tipo=RegraExcecao.Tipo.BLOQUEIO_CURSO, regra__ativa=True,
    ).filter(models.Q(regra__semestre=semestre) | models.Q(regra__semestre__isnull=True)) \
        .select_related("regra", "professor").prefetch_related("regra__horarios")
    if professor_ids is not None:
        qs = qs.filter(professor_id__in=professor_ids)
    return list(qs)


def horas_reservas_por_professor(semestre, professor_ids=None) -> dict[int, int]:
    """{professor_id: tempos semanais nos grupos de reservas de horário} (contam na carga horária)."""
    horas = {}
    if semestre is None:
        return horas
    for g in grupos_do_semestre(semestre, professor_ids):
        horas[g.professor_id] = horas.get(g.professor_id, 0) + g.regra.tempos_por_semana
    return horas
