"""Métricas de carga e de qualidade do horário de cada docente (painel, ficha e comparação)."""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Sum

from apps.cadastros.choices import MAX_HORAS_ORIENTACAO
from apps.cadastros.models import AtividadeEnsino, PreferenciaTurno, Professor
from apps.horarios.models import Aula, horas_reservas_por_professor

# Ordem de exibição das situações (os casos que pedem atenção primeiro).
SITUACOES = {
    "acima": "Acima do máximo",
    "abaixo": "Abaixo do mínimo",
    "sem_perfil": "Sem perfil RAD",
    "dentro": "Dentro da faixa",
}
ORDEM_SITUACAO = {s: i for i, s in enumerate(SITUACOES)}


def _situacao(total, perfil):
    if perfil is None:
        return "sem_perfil"
    if total > perfil.max_aulas:
        return "acima"
    if total < perfil.min_aulas:
        return "abaixo"
    return "dentro"


def _janelas(aulas):
    """Tempos vagos entre a primeira e a última aula do docente, em cada turno de cada dia."""
    ordens = defaultdict(set)
    for a in aulas:
        ordens[(a.dia, a.horario.turno)].add(a.horario.ordem)
    return sum(max(o) - min(o) + 1 - len(o) for o in ordens.values())


def _metricas(professor, aulas, ensino, prefs, reservas=0):
    total = len(aulas) + ensino + reservas
    perfil = professor.perfil
    por_dia = defaultdict(int)
    for a in aulas:
        por_dia[a.dia] += 1
    atendidas = None
    if prefs and aulas:
        atendidas = round(100 * sum((a.dia, a.horario.turno) in prefs for a in aulas) / len(aulas))
    situacao = _situacao(total, perfil)
    return {
        "professor": professor,
        "areas": ", ".join(a.nome for a in professor.areas.all()),
        "aulas": len(aulas),
        "ensino": ensino,
        "reservas": reservas,
        "total": total,
        "minimo": perfil.min_aulas if perfil else None,
        "limite": perfil.max_aulas if perfil else None,
        "situacao": situacao,
        "situacao_rotulo": SITUACOES[situacao],
        "dias": len(por_dia),
        "max_dia": max(por_dia.values(), default=0),
        "janelas": _janelas(aulas),
        "preferencias": atendidas,
        "turmas": len({a.turma_id for a in aulas}),
        "disciplinas": len({a.atribuicao.disciplina_id for a in aulas}),
        "cursos": len({a.turma.curso_id for a in aulas}),
    }


def metricas_da_grade(grade, professor_ids=None):
    """Métricas de cada docente com aulas na grade (ou só dos `professor_ids`), na ordem do nome."""
    aulas = Aula.objects.filter(grade=grade).select_related("horario", "turma", "atribuicao")
    if professor_ids is not None:
        aulas = aulas.filter(professor_id__in=professor_ids)
    por_prof = defaultdict(list)
    for a in aulas:
        por_prof[a.professor_id].append(a)
    reservas = horas_reservas_por_professor(grade.semestre, professor_ids)
    ids = set(por_prof) | set(professor_ids or []) | set(reservas)
    ensino = dict(AtividadeEnsino.objects.filter(semestre=grade.semestre, professor_id__in=ids)
                  .values("professor_id").annotate(t=Sum("horas")).values_list("professor_id", "t"))
    prefs = defaultdict(set)
    for p, dia, turno in PreferenciaTurno.objects.filter(semestre=grade.semestre, professor_id__in=ids) \
            .values_list("professor_id", "dia", "turno"):
        prefs[p].add((dia, turno))
    professores = Professor.objects.filter(id__in=ids).select_related("perfil").prefetch_related("areas")
    return [_metricas(p, por_prof[p.id], min(ensino.get(p.id, 0), MAX_HORAS_ORIENTACAO), prefs[p.id],
                      reservas.get(p.id, 0))
            for p in professores.order_by("nome_ordem")]


def com_faixa(metricas):
    """Acrescenta as posições (em %) da faixa do perfil e da carga, numa escala comum a todos."""
    escala = max([m["total"] for m in metricas] + [m["limite"] or 0 for m in metricas] + [1])
    for m in metricas:
        m["carga_pct"] = m["total"] / escala * 100
        if m["limite"] is not None:
            m["faixa_ini"] = m["minimo"] / escala * 100
            m["faixa_larg"] = (m["limite"] - m["minimo"]) / escala * 100
    return metricas


def resumo(metricas):
    contagem = defaultdict(int)
    for m in metricas:
        contagem[m["situacao"]] += 1
    return {
        "docentes": len(metricas),
        "media": sum(m["total"] for m in metricas) / len(metricas) if metricas else 0,
        "situacoes": [{"codigo": c, "rotulo": r, "n": contagem[c]} for c, r in SITUACOES.items()],
    }
