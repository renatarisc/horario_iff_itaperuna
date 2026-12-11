from django.db import models


class DiaSemana(models.IntegerChoices):
    SEGUNDA = 0, "Segunda"
    TERCA = 1, "Terça"
    QUARTA = 2, "Quarta"
    QUINTA = 3, "Quinta"
    SEXTA = 4, "Sexta"


class Turno(models.TextChoices):
    MANHA = "M", "Manhã"
    TARDE = "T", "Tarde"
    NOITE = "N", "Noite"


# Ordem dos turnos no dia, usada para saber se dois turnos são consecutivos.
ORDEM_TURNO = {Turno.MANHA: 0, Turno.TARDE: 1, Turno.NOITE: 2}


class TurnoCurso(models.TextChoices):
    INTEGRAL = "INT", "Integral (manhã e tarde)"
    VESPERTINO = "VES", "Vespertino (tarde)"
    NOTURNO = "NOT", "Noturno (noite)"


TURNOS_DO_CURSO = {
    TurnoCurso.INTEGRAL: (Turno.MANHA, Turno.TARDE),
    TurnoCurso.VESPERTINO: (Turno.TARDE,),
    TurnoCurso.NOTURNO: (Turno.NOITE,),
}


class Nivel(models.TextChoices):
    TECNICO_INTEGRADO = "TI", "Técnico integrado ao ensino médio"
    TECNICO_CONCOMITANTE = "TC", "Técnico concomitante"
    TECNICO_SUBSEQUENTE = "TS", "Técnico subsequente"
    GRADUACAO = "GR", "Graduação"
    POS_GRADUACAO = "PG", "Pós-graduação"


class TipoEtapa(models.TextChoices):
    """Regime do curso. Os valores antigos (ANO/PER) foram mantidos para não migrar dados."""

    ANO = "ANO", "Anual"
    PERIODO = "PER", "Semestral"


class FormaOferta(models.TextChoices):
    INTEGRADA = "INT", "Integrada ao ensino médio"
    CONCOMITANTE = "CON", "Concomitante ao ensino médio"
    SUBSEQUENTE = "SUB", "Subsequente ao ensino médio"
    SUPERIOR = "SUP", "Superior"
    POS_GRADUACAO = "POS", "Pós-graduação"


FORMA_OFERTA_DO_NIVEL = {
    Nivel.TECNICO_INTEGRADO: FormaOferta.INTEGRADA,
    Nivel.TECNICO_CONCOMITANTE: FormaOferta.CONCOMITANTE,
    Nivel.TECNICO_SUBSEQUENTE: FormaOferta.SUBSEQUENTE,
    Nivel.GRADUACAO: FormaOferta.SUPERIOR,
    Nivel.POS_GRADUACAO: FormaOferta.POS_GRADUACAO,
}


class Nucleo(models.TextChoices):
    BASICO = "B", "Básico"
    POLITECNICO = "P", "Politécnico"
    TECNOLOGICO = "T", "Tecnológico"


class AreaPrioritaria(models.TextChoices):
    ELETROTECNICA = "ELE", "Eletrotécnica"
    QUIMICA = "QUI", "Química"
    FISICA = "FIS", "Física"
    INFORMATICA = "INF", "Informática"
    ADMINISTRACAO = "ADM", "Administração"
    MECANICA = "MEC", "Mecânica"
    AUTOMACAO = "AUT", "Automação"
    MULTIDISCIPLINAR = "MUL", "Multidisciplinar"


class CategoriaPerfil(models.TextChoices):
    """Ocupação que o perfil RAD representa (usada no painel de docentes)."""

    DIRECAO = "DIR", "Direção"
    COORDENACAO = "COO", "Coordenação"
    PROJETO = "PRJ", "Projetos"
    STRICTO = "STR", "Pós-graduação stricto sensu"
    MINISTRANTE = "MIN", "Ministrante (somente aulas)"
    OUTRA = "OUT", "Outra"


class TipoAtividadeEnsino(models.TextChoices):
    NDE = "NDE", "Atividade de representação (NDE)"
    TCC_GRADUACAO = "TCG", "Orientação de TCC – Graduação"
    TCC_POS = "TCP", "Orientação de TCC – Pós-graduação"
    TCC_TECNICO = "TCT", "Orientação de TCC – Técnico"
    ESTAGIO = "EST", "Orientação de Estágio"


MAX_HORAS_ORIENTACAO = 4  # soma das atividades de ensino (h/a)
MIN_TURNOS_PREFERENCIA = 9
