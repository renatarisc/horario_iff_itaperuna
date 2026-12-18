"""Carrega do banco, de uma vez, tudo o que as regras precisam para um semestre.

O gerador e o validador trabalham só com estas estruturas em memória
(sem consultas ao banco dentro dos laços).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Q

from apps.cadastros.choices import DiaSemana, Nivel, TurnoCurso
from apps.cadastros.models import Atribuicao, PreferenciaTurno, Turma
from apps.horarios.models import AtividadeLaboratorio, HorarioAula, RegraExcecao

from .premissas import normalizar_desativadas

DIAS = [d.value for d in DiaSemana]
MIN_AULAS_JUNTAS = 4  # exceção "aulas seguidas no mesmo dia" vale para disciplinas de 4 tempos ou mais
NIVEIS_SUPERIORES = frozenset({Nivel.GRADUACAO, Nivel.POS_GRADUACAO})
MIN_TEMPOS_INTEGRADO = 4  # premissa "integrado_dia": tempos mínimos por dia nas turmas integradas diurnas


def integrado_diurno(curso) -> bool:
    return curso.nivel == Nivel.TECNICO_INTEGRADO and curso.turno != TurnoCurso.NOTURNO


def separa_em_dias(curso) -> bool:
    """Premissa "distribuicao": só cursos diurnos que não são superiores separam 4 tempos em 2 + 2.
    Nos noturnos (e nos superiores) os tempos da disciplina ficam juntos no mesmo dia."""
    return curso.turno != TurnoCurso.NOTURNO and curso.nivel not in NIVEIS_SUPERIORES
Posicao = tuple[int, int]  # (dia, id do HorarioAula)


@dataclass(frozen=True)
class Slot:
    id: int
    turno: str
    ordem: int
    chave: str
    apos_intervalo: bool
    rotulo: str
    extra: bool = False  # tempo excepcional: só entra por aula manual, nunca é oferecido pelo gerador


@dataclass(frozen=True)
class Demanda:
    """Aulas semanais de uma atribuição (turma + disciplina + professor)."""

    atribuicao_id: int
    turma_id: int
    professor_id: int
    disciplina_id: int
    aulas: int
    laboratorio_id: int | None
    aulas_lab: int
    descricao: str


@dataclass
class Fixacao:
    atribuicao_id: int
    dia: int
    slot_ids: list[int]
    usa_lab: bool
    origem: str
    # Forçada (grade manual): entra exatamente onde está, mesmo violando premissas; só choque impede.
    forcada: bool = False


@dataclass
class Contexto:
    semestre: object
    slots: dict[int, Slot]
    slots_por_turno: dict[str, list[Slot]]
    demandas: dict[int, Demanda]
    turnos_turma: dict[int, tuple[str, ...]]
    almoco_turma: dict[int, str]
    # None = professor sem preferências cadastradas (tratado como disponível em tudo).
    disponibilidade: dict[int, set[tuple[int, str]] | None]
    bloqueio_geral: set[Posicao] = field(default_factory=set)
    bloqueio_turma: dict[int, set[Posicao]] = field(default_factory=lambda: defaultdict(set))
    bloqueio_professor: dict[int, set[Posicao]] = field(default_factory=lambda: defaultdict(set))
    # Docentes de grupos de reservas de horário (ex.: Inglês Nível 1 – Grupo A): ocupados nessas posições,
    # como numa aula (choque, não é premissa que se desmarca). professor_id -> {posição: "Inglês Nível 1 – Grupo A"}.
    reserva_professor: dict[int, dict[Posicao, str]] = field(default_factory=lambda: defaultdict(dict))
    bloqueio_laboratorio: dict[int, set[Posicao]] = field(default_factory=lambda: defaultdict(set))
    # Horários das atividades extras nos laboratórios (premissa "atividades_lab").
    bloqueio_atividade_lab: dict[int, set[Posicao]] = field(default_factory=lambda: defaultdict(set))
    fixacoes: list[Fixacao] = field(default_factory=list)
    nome_turma: dict[int, str] = field(default_factory=dict)
    nome_professor: dict[int, str] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    desativadas: frozenset = frozenset()
    # Atribuições com todas as aulas seguidas no mesmo dia (exceção à premissa "distribuicao").
    aulas_juntas: set[int] = field(default_factory=set)
    # Das aulas_juntas, as que vêm da regra por curso (noturno ou superior), não de exceção cadastrada.
    juntas_por_curso: set[int] = field(default_factory=set)
    # Disciplinas de cursos noturnos: todos os tempos seguidos no mesmo dia (premissa obrigatória "noturno_juntas").
    juntas_obrigatorias: set[int] = field(default_factory=set)
    # Premissas afrouxadas ao buscar sugestões: viram penalidade alta em vez de impedimento.
    relaxadas: frozenset = frozenset()
    # Turmas de cursos técnicos integrados diurnos (premissa "integrado_dia"): aula nos 5 dias,
    # pelo menos MIN_TEMPOS_INTEGRADO por dia, começando no 1º tempo da manhã (07h30).
    integrados_diurnos: set[int] = field(default_factory=set)

    def ativa(self, premissa: str) -> bool:
        return premissa not in self.desativadas

    def slot_por_chave(self, chave: str) -> Slot | None:
        return next((s for s in self.slots.values() if s.chave == chave), None)


def _carregar_slots():
    slots = {}
    por_turno = defaultdict(list)
    for h in HorarioAula.objects.order_by("inicio"):
        s = Slot(h.id, h.turno, h.ordem, h.chave, h.apos_intervalo, str(h), h.extra)
        slots[h.id] = s
        if not h.extra:  # a sequência de tempos do turno (gerador, tempos vagos) não inclui o extra
            por_turno[h.turno].append(s)
    for lista in por_turno.values():
        lista.sort(key=lambda s: s.ordem)
    return slots, dict(por_turno)


def definir_almocos(turmas) -> dict[int, str]:
    """Turmas integrais almoçam em M5 ou T1. As sem escolha são distribuídas
    alternadamente para não sobrecarregar o restaurante."""
    integrais = [t for t in turmas if t.curso.turno == TurnoCurso.INTEGRAL]
    almoco = {t.id: t.almoco for t in integrais if t.almoco}
    contagem = {"M5": 0, "T1": 0}
    for chave in almoco.values():
        contagem[chave] += 1
    for t in sorted(integrais, key=lambda t: (t.curso.sigla, t.etapa, t.identificador)):
        if t.id not in almoco:
            chave = "M5" if contagem["M5"] <= contagem["T1"] else "T1"
            almoco[t.id] = chave
            contagem[chave] += 1
    return almoco


def _expandir(regra, slots) -> list[Posicao]:
    dias = DIAS if regra.dia is None else [regra.dia]
    ids = [h.id for h in regra.horarios.all()] or list(slots)
    return [(d, s) for d in dias for s in ids]


def _excecoes_noturno(semestre) -> dict[tuple[int, int | None], str]:
    """Exceções à premissa "noturno_juntas": (curso, disciplina ou None = curso inteiro) -> motivo."""
    regras = RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO, ativa=True,
                                         curso__isnull=False).filter(
        Q(semestre=semestre) | Q(semestre__isnull=True))
    return {(r.curso_id, r.disciplina_id): r.descricao for r in regras}


def carregar_contexto(semestre, desativadas=()) -> Contexto:
    desativadas = normalizar_desativadas(desativadas)
    slots, por_turno = _carregar_slots()

    turmas = list(Turma.objects.filter(semestre=semestre).select_related("curso"))
    atribuicoes = Atribuicao.objects.filter(turma__semestre=semestre).select_related(
        "turma__curso", "disciplina__area", "professor"
    )
    demandas = {}
    nome_professor = {}
    sem_docente = []
    for a in atribuicoes:
        d = a.disciplina
        if a.professor_id is None:
            sem_docente.append(f"{d.nome} – {a.turma}")
            continue
        demandas[a.id] = Demanda(
            atribuicao_id=a.id,
            turma_id=a.turma_id,
            professor_id=a.professor_id,
            disciplina_id=d.id,
            aulas=d.aulas_semanais,
            laboratorio_id=a.laboratorio_id or d.laboratorio_id,
            aulas_lab=a.total_aulas_laboratorio,
            descricao=f"{d.nome} – {a.turma} ({a.professor})",
        )
        nome_professor[a.professor_id] = a.professor.nome

    disponibilidade: dict[int, set | None] = {pid: None for pid in nome_professor}
    for p in PreferenciaTurno.objects.filter(semestre=semestre, professor_id__in=nome_professor):
        if disponibilidade[p.professor_id] is None:
            disponibilidade[p.professor_id] = set()
        disponibilidade[p.professor_id].add((p.dia, p.turno))

    ctx = Contexto(
        semestre=semestre,
        slots=slots,
        slots_por_turno=por_turno,
        demandas=demandas,
        turnos_turma={t.id: t.curso.turnos for t in turmas},
        almoco_turma=definir_almocos(turmas),
        disponibilidade=disponibilidade,
        nome_turma={t.id: str(t) for t in turmas},
        nome_professor=nome_professor,
        desativadas=desativadas,
    )
    cursos = {t.id: t.curso for t in turmas}
    if ctx.ativa("integrado_dia"):
        for t in turmas:
            if integrado_diurno(t.curso):
                if "M" in ctx.turnos_turma[t.id] and por_turno.get("M"):
                    ctx.integrados_diurnos.add(t.id)
                else:
                    ctx.avisos.append(f"{t}: curso integrado sem turno da manhã; a premissa “integrados diurnos "
                                      "começando às 07h30” não se aplica a ela.")
    excecoes_noturno = _excecoes_noturno(semestre)
    for d in demandas.values():
        curso = cursos.get(d.turma_id)
        if curso is None:
            continue
        cabe = max((len(por_turno.get(t, [])) for t in ctx.turnos_turma.get(d.turma_id, ())), default=0)
        noturno = curso.turno == TurnoCurso.NOTURNO
        excecao = excecoes_noturno.get((curso.id, d.disciplina_id)) or excecoes_noturno.get((curso.id, None))
        if noturno and ctx.ativa("noturno_juntas") and d.aulas >= 2 and excecao:
            # Exceção cadastrada (por curso ou por curso e disciplina): os tempos podem ficar em dias diferentes.
            ctx.avisos.append(f"{d.descricao}: exceção à premissa “tempos juntos nos cursos noturnos” "
                              f"(motivo: {excecao}); os tempos podem ficar em dias diferentes.")
        elif noturno and ctx.ativa("noturno_juntas") and d.aulas >= 2:
            # Obrigatória: todos os tempos da disciplina seguidos no mesmo dia.
            if d.aulas <= cabe:
                ctx.juntas_obrigatorias.add(d.atribuicao_id)
                ctx.aulas_juntas.add(d.atribuicao_id)
                ctx.juntas_por_curso.add(d.atribuicao_id)
            else:
                ctx.avisos.append(f"{d.descricao}: {d.aulas} tempos não cabem numa só noite ({cabe} tempos); "
                                  "a premissa “tempos juntos nos cursos noturnos” não se aplica a ela.")
        elif ctx.ativa("distribuicao") and not separa_em_dias(curso) and MIN_AULAS_JUNTAS <= d.aulas <= cabe:
            # Superior diurno (ou noturno com a premissa desmarcada): preferência por tempos juntos.
            ctx.aulas_juntas.add(d.atribuicao_id)
            ctx.juntas_por_curso.add(d.atribuicao_id)
    for texto in sem_docente:
        ctx.avisos.append(f"Sem docente (não entra no horário): {texto}.")
    for pid, disp in disponibilidade.items():
        if disp is None:
            ctx.avisos.append(
                f"{nome_professor[pid]} não preencheu preferências: considerado disponível em todos os turnos."
            )

    regras = (
        RegraExcecao.objects.filter(ativa=True)
        .filter(semestre__isnull=True) | RegraExcecao.objects.filter(ativa=True, semestre=semestre)
    ).prefetch_related("horarios", "cursos", "turmas", "grupos").select_related("atribuicao__disciplina")
    T = RegraExcecao.Tipo
    curso_da_turma = {t.id: t.curso_id for t in turmas}
    for r in regras:
        if r.tipo == T.BLOQUEIO_CURSO:
            for g in r.grupos.all():
                for pos in _expandir(r, slots):
                    ctx.reserva_professor[g.professor_id][pos] = f"{r.descricao} – {g.nome}"
        if r.tipo == T.PROFESSOR_INDISPONIVEL and not ctx.ativa("regras_docente"):
            continue
        if r.tipo in (T.BLOQUEIO_GERAL, T.BLOQUEIO_CURSO, T.TURMA_INDISPONIVEL, T.LABORATORIO_INDISPONIVEL) \
                and not ctx.ativa("bloqueios"):
            continue
        if r.tipo == T.FIXAR_AULA and not ctx.ativa("fixacoes"):
            continue
        if r.tipo == T.AULAS_JUNTAS:
            if ctx.ativa("distribuicao") and r.atribuicao_id in demandas \
                    and demandas[r.atribuicao_id].aulas >= MIN_AULAS_JUNTAS:
                ctx.aulas_juntas.add(r.atribuicao_id)
                ctx.juntas_por_curso.discard(r.atribuicao_id)
            continue
        posicoes = _expandir(r, slots)
        if r.tipo == T.BLOQUEIO_GERAL:
            ctx.bloqueio_geral.update(posicoes)
        elif r.tipo == T.BLOQUEIO_CURSO:
            for turma_id, curso_id in curso_da_turma.items():
                if r.atinge_turma(turma_id, curso_id):
                    ctx.bloqueio_turma[turma_id].update(posicoes)
        elif r.tipo == T.TURMA_INDISPONIVEL:
            ctx.bloqueio_turma[r.turma_id].update(posicoes)
        elif r.tipo == T.PROFESSOR_INDISPONIVEL:
            ctx.bloqueio_professor[r.professor_id].update(posicoes)
        elif r.tipo == T.LABORATORIO_INDISPONIVEL:
            ctx.bloqueio_laboratorio[r.laboratorio_id].update(posicoes)
        elif r.tipo == T.FIXAR_AULA:
            ids = [h.id for h in r.horarios.all()]
            if r.atribuicao_id not in demandas or not ids:
                ctx.avisos.append(f"Regra ignorada (aula de outro semestre ou sem horários): {r}")
                continue
            ctx.fixacoes.append(Fixacao(
                r.atribuicao_id, r.dia, ids,
                usa_lab=demandas[r.atribuicao_id].aulas_lab > 0, origem=f"regra: {r.descricao}",
            ))

    if ctx.ativa("atividades_lab"):
        for at in AtividadeLaboratorio.objects.filter(semestre=semestre).prefetch_related("horarios"):
            ctx.bloqueio_atividade_lab[at.laboratorio_id].update((at.dia, h.id) for h in at.horarios.all())
    return ctx
