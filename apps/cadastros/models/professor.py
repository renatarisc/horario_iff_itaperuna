from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum

from apps.core.texto import normalizar

from ..choices import MAX_HORAS_ORIENTACAO, CategoriaPerfil, DiaSemana, TipoAtividadeEnsino, Turno


class PerfilRAD(models.Model):
    """Perfil do professor na RAD, com o mínimo e o máximo de aulas semanais (h/a)."""

    nome = models.CharField(max_length=100, unique=True)
    min_aulas = models.PositiveSmallIntegerField("mínimo de aulas (h/a)", default=0)
    max_aulas = models.PositiveSmallIntegerField("máximo de aulas (h/a)")
    apelidos = models.CharField(
        max_length=255, blank=True,
        help_text="Outros nomes usados nas planilhas para este perfil, separados por ponto e vírgula.",
    )
    categoria = models.CharField(
        "ocupação", max_length=3, choices=CategoriaPerfil.choices, default=CategoriaPerfil.OUTRA,
        help_text="Agrupa os perfis no painel de docentes (direção, coordenação, projetos...).",
    )

    class Meta:
        verbose_name = "perfil RAD"
        verbose_name_plural = "perfis RAD"
        ordering = ["nome"]

    def __str__(self):
        return f"{self.nome} ({self.min_aulas}–{self.max_aulas} h/a)"

    def nomes_normalizados(self) -> set[str]:
        return {normalizar(n) for n in [self.nome, *self.apelidos.split(";")] if n.strip()}

    @classmethod
    def buscar(cls, texto):
        alvo = normalizar(texto)
        return next((p for p in cls.objects.all() if alvo in p.nomes_normalizados()), None)


class Professor(models.Model):
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="professor", help_text="Conta usada pelo professor para entrar no sistema.",
    )
    nome = models.CharField(max_length=150)
    nome_ordem = models.CharField(
        max_length=150, editable=False, db_index=True, default="",
        help_text="Nome sem acentos e em minúsculas, para ordenar a lista.")
    siape = models.CharField("SIAPE", max_length=20, unique=True, null=True, blank=True)
    email = models.EmailField(blank=True)
    areas = models.ManyToManyField(
        "cadastros.AreaConhecimento", blank=True, related_name="professores",
        verbose_name="áreas de atuação",
    )
    perfil = models.ForeignKey(PerfilRAD, on_delete=models.PROTECT, null=True, blank=True,
                               related_name="professores", verbose_name="perfil RAD")
    servidor_estudante = models.BooleanField(default=False)
    reducao_carga = models.BooleanField("redução de carga horária", default=False)
    aceita_ter_qua_qui = models.BooleanField(
        "aceita adequar Ter/Qua/Qui seguidos", null=True, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "professores"
        ordering = ["nome_ordem"]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.siape = self.siape or None  # vazio não conflita com a unicidade
        self.nome_ordem = normalizar(self.nome)
        super().save(*args, **kwargs)

    @classmethod
    def buscar(cls, nome):
        alvo = normalizar(nome)
        return next((p for p in cls.objects.all() if normalizar(p.nome) == alvo), None)

    @property
    def limite_aulas(self) -> int | None:
        return self.perfil.max_aulas if self.perfil else None

    @property
    def minimo_aulas(self) -> int:
        return self.perfil.min_aulas if self.perfil else 0

    def aulas_atribuidas(self, semestre) -> int:
        total = self.atribuicoes.filter(turma__semestre=semestre).aggregate(
            t=Sum("disciplina__aulas_semanais")
        )["t"]
        return total or 0

    def horas_atividades_ensino(self, semestre) -> int:
        """Atividades de ensino (NDE, orientações) do semestre, limitadas a MAX_HORAS_ORIENTACAO."""
        if semestre is None:
            return 0
        total = self.atividades_ensino.filter(semestre=semestre).aggregate(t=Sum("horas"))["t"] or 0
        return min(total, MAX_HORAS_ORIENTACAO)

    def horas_reservas(self, semestre) -> int:
        """Tempos nos grupos de reservas de horário (ex.: Inglês Nível 1 – Grupo A)."""
        from apps.horarios.models import horas_reservas_por_professor

        return horas_reservas_por_professor(semestre, [self.pk]).get(self.pk, 0)

    def carga_total(self, semestre) -> int:
        """Aulas atribuídas + atividades de ensino + grupos de reservas de horário (conta contra o perfil RAD)."""
        return self.aulas_atribuidas(semestre) + self.horas_atividades_ensino(semestre) + self.horas_reservas(semestre)


class Atribuicao(models.Model):
    """Qual professor ministra qual disciplina em qual turma (planilha de alocação).

    O laboratório é definido aqui porque turmas diferentes podem usar laboratórios
    diferentes na mesma disciplina. Sem laboratório aqui, vale o padrão da disciplina.
    """

    turma = models.ForeignKey("cadastros.Turma", on_delete=models.CASCADE, related_name="atribuicoes")
    disciplina = models.ForeignKey("cadastros.Disciplina", on_delete=models.PROTECT,
                                   related_name="atribuicoes")
    professor = models.ForeignKey(
        Professor, on_delete=models.PROTECT, null=True, blank=True, related_name="atribuicoes",
        help_text="Vazio = o sistema escolhe um docente da área da disciplina, equilibrando a carga.",
    )
    laboratorio = models.ForeignKey(
        "cadastros.Laboratorio", on_delete=models.PROTECT, null=True, blank=True,
        related_name="atribuicoes", verbose_name="laboratório",
    )
    aulas_laboratorio = models.PositiveSmallIntegerField(
        "aulas no laboratório (h/a)", null=True, blank=True, help_text="Vazio = todas.")

    class Meta:
        verbose_name = "atribuição de disciplina"
        verbose_name_plural = "atribuições de disciplinas"
        ordering = ["turma", "disciplina__nome"]
        constraints = [
            models.UniqueConstraint(fields=["turma", "disciplina"], name="atribuicao_unica")
        ]

    def __str__(self):
        return f"{self.turma} · {self.disciplina.nome} · {self.professor or 'sem docente'}"

    @property
    def laboratorio_efetivo(self):
        return self.laboratorio if self.laboratorio_id else self.disciplina.laboratorio

    @property
    def total_aulas_laboratorio(self) -> int:
        if self.laboratorio_id:
            n = self.aulas_laboratorio
            return self.disciplina.aulas_semanais if n is None else min(n, self.disciplina.aulas_semanais)
        return self.disciplina.total_aulas_laboratorio

    def clean(self):
        if not (self.turma_id and self.disciplina_id):
            return
        d, t = self.disciplina, self.turma
        if d.curso_id != t.curso_id:
            raise ValidationError("A disciplina não pertence ao curso desta turma.")
        if d.etapa and d.etapa != t.etapa:
            raise ValidationError("A disciplina é de outro ano/período.")


class PreferenciaTurno(models.Model):
    """Turno (dia + manhã/tarde/noite) em que o professor aceita ser alocado."""

    professor = models.ForeignKey(Professor, on_delete=models.CASCADE, related_name="preferencias")
    semestre = models.ForeignKey("cadastros.SemestreLetivo", on_delete=models.CASCADE,
                                 related_name="preferencias")
    dia = models.PositiveSmallIntegerField(choices=DiaSemana.choices)
    turno = models.CharField(max_length=1, choices=Turno.choices)

    class Meta:
        verbose_name = "preferência de turno"
        verbose_name_plural = "preferências de turno"
        ordering = ["professor", "dia", "turno"]
        constraints = [
            models.UniqueConstraint(fields=["professor", "semestre", "dia", "turno"],
                                    name="preferencia_unica")
        ]

    def __str__(self):
        return f"{self.professor} – {self.get_dia_display()} ({self.get_turno_display()})"


class AtividadeEnsino(models.Model):
    """Atividades de ensino do docente no semestre (NDE e orientações).

    Cada atividade vale 1 h/a. Pode haver quantas o docente tiver, mas na carga
    contam no máximo MAX_HORAS_ORIENTACAO h/a.
    """

    professor = models.ForeignKey(Professor, on_delete=models.CASCADE, related_name="atividades_ensino")
    semestre = models.ForeignKey("cadastros.SemestreLetivo", on_delete=models.CASCADE,
                                 related_name="atividades_ensino")
    tipo = models.CharField(max_length=3, choices=TipoAtividadeEnsino.choices)
    horas = models.PositiveSmallIntegerField(
        "h/a semanais", default=1, editable=False)
    detalhamento = models.TextField(
        "detalhes", blank=True, help_text="Nomes dos alunos orientados (um por linha) ou detalhes da representação.")

    class Meta:
        verbose_name = "atividade de ensino"
        verbose_name_plural = "atividades de ensino"
        ordering = ["professor__nome_ordem", "tipo"]

    def __str__(self):
        return f"{self.professor} – {self.get_tipo_display()} ({self.horas} h/a)"

    @property
    def eh_orientacao(self) -> bool:
        return self.tipo != TipoAtividadeEnsino.NDE

    @property
    def alunos(self) -> list[str]:
        return [n.strip() for n in self.detalhamento.splitlines() if n.strip()]

    def clean(self):
        if self.eh_orientacao and not self.detalhamento.strip():
            raise ValidationError({"detalhamento": "Informe os nomes dos alunos orientados."})
