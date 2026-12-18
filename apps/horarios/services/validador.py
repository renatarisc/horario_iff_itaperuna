"""Validação de uma grade (gerada ou ajustada à mão) contra todas as regras."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from apps.cadastros.choices import MIN_TURNOS_PREFERENCIA, DiaSemana
from apps.cadastros.models import Professor
from apps.horarios.models import Aula, GradeHorario, horas_reservas_por_professor

from .contexto import DIAS, MIN_TEMPOS_INTEGRADO, Contexto, carregar_contexto
from .restricoes import Estado, Impedimento, avaliar_desejaveis, avaliar_integrados, avaliar_tempos_vagos

ERRO = "erro"
AVISO = "aviso"


@dataclass(frozen=True)
class Violacao:
    nivel: str  # ERRO (regra obrigatória) ou AVISO (regra desejável)
    regra: str
    mensagem: str
    # Onde o problema aparece (para abrir o horário com ele destacado).
    turma_id: int | None = None
    professor_id: int | None = None
    posicoes: tuple = ()

    @classmethod
    def de(cls, nivel, o):
        return cls(nivel, o.regra, o.mensagem, o.turma_id, o.professor_id, o.posicoes)


def montar_estado(ctx: Contexto, aulas, ignorar_aula_id=None) -> tuple[Estado, list[Violacao]]:
    """Reconstrói o estado a partir das aulas, apontando as que violam regras obrigatórias."""
    estado = Estado(ctx)
    nome_dia = dict(DiaSemana.choices)
    violacoes = []
    for aula in sorted(aulas, key=lambda a: (a.dia, ctx.slots[a.horario_id].ordem, a.id or 0)):
        if ignorar_aula_id is not None and aula.id == ignorar_aula_id:
            continue
        d = ctx.demandas.get(aula.atribuicao_id)
        if d is None:
            violacoes.append(Violacao(ERRO, "atribuicao", f"Aula {aula.id} de atribuição de outro semestre."))
            continue
        slot = ctx.slots[aula.horario_id]
        usa_lab = aula.laboratorio_id is not None
        for imp in estado.impedimentos(d, aula.dia, [slot], usa_lab):
            # Problema do docente (preferência, turnos, almoço, regra própria) abre o horário dele.
            do_docente = imp.premissa in ("preferencia", "turnos_professor", "almoco_professor", "regras_docente") \
                or imp.codigo == "professor_ocupado"
            violacoes.append(Violacao(
                ERRO, imp.codigo, f"{nome_dia[aula.dia]} {slot.chave} · {d.descricao}: {imp.mensagem}",
                turma_id=None if do_docente else d.turma_id, professor_id=d.professor_id,
                posicoes=((aula.dia, slot.id),)))
        estado.alocar(d, aula.dia, [slot], usa_lab, aula.fixada)
    return estado, violacoes


def _aulas(grade):
    return list(grade.aulas.only("id", "atribuicao_id", "dia", "horario_id", "laboratorio_id", "fixada"))


def validar_grade(grade: GradeHorario) -> list[Violacao]:
    return validar_aulas(grade.semestre, _aulas(grade), grade.premissas_desativadas)


def validar_aulas(semestre, aulas, desativadas=()) -> list[Violacao]:
    """Valida um conjunto de aulas (salvas ou não) contra todas as regras do semestre."""
    ctx = carregar_contexto(semestre, desativadas)
    estado, violacoes = montar_estado(ctx, aulas)

    # Todas as aulas semanais de cada atribuição foram alocadas?
    alocadas = Counter(a.demanda.atribuicao_id for a in estado.alocacoes)
    com_lab = Counter(a.demanda.atribuicao_id for a in estado.alocacoes if a.laboratorio_id)
    for d in ctx.demandas.values():
        n = alocadas[d.atribuicao_id]
        if n != d.aulas:
            violacoes.append(Violacao(ERRO, "quantidade",
                                      f"{d.descricao}: {n} de {d.aulas} aulas alocadas.", turma_id=d.turma_id,
                                      posicoes=tuple((a.dia, a.slot_id) for a in estado.alocacoes
                                                     if a.demanda.atribuicao_id == d.atribuicao_id)))
        if d.aulas_lab and com_lab[d.atribuicao_id] < d.aulas_lab:
            violacoes.append(Violacao(AVISO, "laboratorio",
                                      f"{d.descricao}: {com_lab[d.atribuicao_id]} de {d.aulas_lab} "
                                      "aulas no laboratório.", turma_id=d.turma_id,
                                      posicoes=tuple((a.dia, a.slot_id) for a in estado.alocacoes
                                                     if a.demanda.atribuicao_id == d.atribuicao_id)))

    violacoes += [Violacao.de(ERRO, o) for o in avaliar_tempos_vagos(estado)]
    violacoes += [Violacao.de(ERRO, o) for o in avaliar_integrados(estado)]
    violacoes += [Violacao(ERRO, "noturno_juntas", f"{d.descricao}: tempos separados (curso noturno: devem ficar "
                                                   "juntos no mesmo dia).", turma_id=d.turma_id, posicoes=pos)
                  for d, pos in estado.noturnas_partidas()]
    violacoes += validar_cadastros(ctx)
    nome_dia = dict(DiaSemana.choices)
    violacoes += [Violacao(AVISO, "tempo_extra",
                           f"{nome_dia[a.dia]} {ctx.slots[a.slot_id].chave} · {a.demanda.descricao}: aula no tempo extra "
                           "(excepcional, fora da grade normal do turno).",
                           turma_id=a.demanda.turma_id, posicoes=((a.dia, a.slot_id),))
                  for a in estado.alocacoes if ctx.slots[a.slot_id].extra]
    violacoes += [Violacao.de(AVISO, o) for o in avaliar_desejaveis(estado)]
    return violacoes


def validar_cadastros(ctx: Contexto) -> list[Violacao]:
    """Regras que não dependem da grade: carga horária e preferências."""
    violacoes = []
    aulas_por_turma = Counter()
    for d in ctx.demandas.values():
        aulas_por_turma[d.turma_id] += d.aulas
    minimo = MIN_TEMPOS_INTEGRADO * len(DIAS)
    for turma_id in sorted(ctx.integrados_diurnos, key=lambda t: ctx.nome_turma.get(t, "")):
        if aulas_por_turma[turma_id] < minimo:
            violacoes.append(Violacao(
                ERRO, "integrado_dia",
                f"{ctx.nome_turma.get(turma_id)}: {aulas_por_turma[turma_id]} tempo(s) semanais com docente; "
                f"integrado diurno precisa de no mínimo {minimo} ({MIN_TEMPOS_INTEGRADO} por dia nos 5 dias).",
                turma_id=turma_id))
    aulas_por_prof = Counter()
    for d in ctx.demandas.values():
        aulas_por_prof[d.professor_id] += d.aulas
    reservas = horas_reservas_por_professor(ctx.semestre)
    for p in Professor.objects.filter(id__in=set(aulas_por_prof) | set(reservas)).select_related("perfil"):
        ensino = p.horas_atividades_ensino(ctx.semestre)
        total = aulas_por_prof[p.id] + ensino + reservas.get(p.id, 0)
        detalhe = f"{total} h/a (aulas {aulas_por_prof[p.id]} + atividades de ensino {ensino}" + (
            f" + reservas de horário {reservas[p.id]}" if reservas.get(p.id) else "") + ")"
        if p.perfil is None:
            violacoes.append(Violacao(AVISO, "carga_horaria", f"{p.nome}: sem perfil RAD cadastrado.",
                                      professor_id=p.id))
        elif total > p.perfil.max_aulas:
            violacoes.append(Violacao(
                ERRO, "carga_horaria",
                f"{p.nome}: {detalhe} excede o máximo de {p.perfil.max_aulas} h/a ({p.perfil.nome}).",
                professor_id=p.id))
        elif total < p.perfil.min_aulas:
            violacoes.append(Violacao(
                AVISO, "carga_horaria",
                f"{p.nome}: {detalhe} abaixo do mínimo de {p.perfil.min_aulas} h/a ({p.perfil.nome}).",
                professor_id=p.id))
        disp = ctx.disponibilidade.get(p.id)
        if ctx.ativa("preferencia") and disp is not None and len(disp) < MIN_TURNOS_PREFERENCIA:
            violacoes.append(Violacao(
                AVISO, "preferencias",
                f"{p.nome} disponibilizou {len(disp)} turnos (mínimo {MIN_TURNOS_PREFERENCIA}).",
                professor_id=p.id))
    return violacoes


def checar_movimento(aula: Aula, novo_dia: int, novo_horario_id: int) -> list[Impedimento]:
    """Impedimentos para mover uma aula para outro dia/horário dentro da mesma grade."""
    ctx = carregar_contexto(aula.grade.semestre, aula.grade.premissas_desativadas)
    estado, _ = montar_estado(ctx, _aulas(aula.grade), ignorar_aula_id=aula.id)
    d = ctx.demandas[aula.atribuicao_id]
    problemas = estado.impedimentos(d, novo_dia, [ctx.slots[novo_horario_id]], aula.laboratorio_id is not None)
    if d.aulas == 3 and ctx.ativa("tres_tempos") and estado.aulas_atrib_dia[d.atribuicao_id][aula.dia] >= 2 \
            and not estado._seguidas(estado._slots_atrib_dia(d, aula.dia)):
        problemas.append(Impedimento(
            "tres_tempos", "as aulas que ficam no dia de origem deixariam de ser seguidas (disciplina de 3 tempos)",
            "tres_tempos"))
    if d.atribuicao_id in ctx.juntas_obrigatorias and ctx.ativa("noturno_juntas") \
            and estado.aulas_atrib_dia[d.atribuicao_id][aula.dia] >= 2 \
            and not estado._seguidas(estado._slots_atrib_dia(d, aula.dia)):
        problemas.append(Impedimento(
            "noturno_juntas", "os tempos que ficam no dia de origem deixariam de ser seguidos (curso noturno)",
            "noturno_juntas"))
    return problemas
