"""Transforma um horário manual em horário (GradeHorario), para que ele possa ser publicado.

As aulas do manual entram exatamente onde estão, todas travadas. O horário criado guarda a origem
(Manual) e o horário manual de onde veio, para poder ser atualizado a partir dele enquanto não for
publicado.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from apps.cadastros.models import Atribuicao

from ..models import Aula, GradeHorario, GradeManual
from .validador import ERRO, validar_aulas


@dataclass
class Conferencia:
    """O que acontece ao transformar o manual em horário."""

    aulas: list = field(default_factory=list)       # Aula ainda não salvas
    fora: list[str] = field(default_factory=list)   # aulas do manual que não entram como estão
    faltando: list[tuple] = field(default_factory=list)  # (turma, colocadas, total, faltam) das incompletas
    erros: list = field(default_factory=list)       # violações de regras obrigatórias
    total_avisos: int = 0

    @property
    def completo(self) -> bool:
        return not (self.fora or self.faltando or self.erros)


def _montar_aulas(manual: GradeManual) -> tuple[list[Aula], list[str]]:
    aulas, fora = [], []
    professor_ocupado, laboratorio_ocupado = {}, {}
    manuais = manual.aulas.select_related(
        "atribuicao__professor", "atribuicao__disciplina__laboratorio", "atribuicao__laboratorio", "turma", "horario",
    ).order_by("dia", "horario__inicio", "id")
    for a in manuais:
        atr = a.atribuicao
        onde = f"{a.get_dia_display()} {a.horario.chave} · {a.turma} · {atr.disciplina.nome}"
        if not atr.professor_id:
            fora.append(f"{onde}: disciplina sem docente — não entra (atribua o docente e atualize).")
            continue
        chave = (atr.professor_id, a.dia, a.horario_id)
        if chave in professor_ocupado:
            fora.append(f"{onde}: {atr.professor.nome} já tem aula neste horário em {professor_ocupado[chave]} "
                        "— não entra.")
            continue
        professor_ocupado[chave] = a.turma
        lab = atr.laboratorio_efetivo if a.usa_laboratorio else None
        if lab:
            k = (lab.id, a.dia, a.horario_id)
            if k in laboratorio_ocupado:
                fora.append(f"{onde}: laboratório {lab.sigla} já ocupado por {laboratorio_ocupado[k]} "
                            "— entra fora do laboratório.")
                lab = None
            else:
                laboratorio_ocupado[k] = a.turma
        aulas.append(Aula(atribuicao=atr, turma_id=a.turma_id, professor_id=atr.professor_id, laboratorio=lab,
                          dia=a.dia, horario_id=a.horario_id, fixada=True))
    return aulas, fora


def _faltando(semestre, aulas) -> list[tuple]:
    colocadas = Counter(a.turma_id for a in aulas)
    total, turmas = Counter(), {}
    for atr in Atribuicao.objects.filter(turma__semestre=semestre, professor__isnull=False) \
            .select_related("turma__curso", "disciplina"):
        total[atr.turma_id] += atr.disciplina.aulas_semanais
        turmas[atr.turma_id] = atr.turma
    linhas = [(turmas[t], colocadas[t], n, n - colocadas[t]) for t, n in total.items() if colocadas[t] < n]
    return sorted(linhas, key=lambda x: (x[0].curso.sigla, x[0].etapa, x[0].identificador))


def conferir(manual: GradeManual) -> Conferencia:
    aulas, fora = _montar_aulas(manual)
    violacoes = validar_aulas(manual.semestre, aulas)
    return Conferencia(
        aulas=aulas, fora=fora, faltando=_faltando(manual.semestre, aulas),
        erros=[v for v in violacoes if v.nivel == ERRO and v.regra != "quantidade"],
        total_avisos=sum(1 for v in violacoes if v.nivel != ERRO),
    )


def _registro(manual: GradeManual, conf: Conferencia, acao: str) -> str:
    linhas = [f"{acao} a partir do horário manual '{manual.nome}' em {timezone.localtime():%d/%m/%Y %H:%M}.",
              f"{len(conf.aulas)} aula(s) copiada(s), todas travadas."]
    if conf.fora:
        linhas.append("Aulas do manual que não entraram como estavam:")
        linhas += [f"  - {t}" for t in conf.fora]
    if conf.faltando:
        linhas.append("Turmas incompletas: " + ", ".join(f"{t} ({c} de {n})" for t, c, n, _ in conf.faltando) + ".")
    return "\n".join(linhas)


def transformar(manual: GradeManual, nome: str, usuario=None) -> tuple[GradeHorario, Conferencia]:
    conf = conferir(manual)
    with transaction.atomic():
        grade = GradeHorario.objects.create(
            semestre=manual.semestre, nome=nome, origem=GradeHorario.Origem.MANUAL, grade_manual=manual,
            criado_por=usuario, log_geracao=_registro(manual, conf, "Criado"),
        )
        for a in conf.aulas:
            a.grade = grade
        Aula.objects.bulk_create(conf.aulas)
    return grade, conf


class NaoPodeAtualizar(Exception):
    pass


def atualizar(grade: GradeHorario) -> Conferencia:
    """Refaz as aulas do horário com o conteúdo atual do horário manual de origem."""
    if not grade.do_manual or grade.grade_manual is None:
        raise NaoPodeAtualizar("Este horário não veio de um horário manual (ou o manual foi excluído).")
    if grade.publicada:
        raise NaoPodeAtualizar("O horário publicado não é atualizado, para não mudar o que todos estão vendo. "
                               "Transforme o manual num novo horário e publique o novo.")
    conf = conferir(grade.grade_manual)
    with transaction.atomic():
        grade.aulas.all().delete()
        for a in conf.aulas:
            a.grade = grade
        Aula.objects.bulk_create(conf.aulas)
        grade.log_geracao = _registro(grade.grade_manual, conf, "Atualizado")
        grade.save(update_fields=["log_geracao", "atualizado_em"])
    return conf
