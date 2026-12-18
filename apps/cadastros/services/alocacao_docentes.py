"""Alocação automática de docentes nas disciplinas sem professor.

Para cada atribuição sem docente, escolhe um docente ativo da área da disciplina,
sem ultrapassar o máximo do perfil RAD e equilibrando a carga horária:
primeiro quem está abaixo do mínimo do perfil; depois quem tem a menor ocupação
(carga atual em relação ao máximo do perfil).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction

from ..choices import MAX_HORAS_ORIENTACAO
from ..models import Atribuicao, AtividadeEnsino, Professor


@dataclass
class ResultadoAlocacao:
    alocadas: list[str] = field(default_factory=list)
    nao_alocadas: list[str] = field(default_factory=list)
    ids: list[int] = field(default_factory=list)  # atribuições que receberam docente

    def linhas(self) -> list[str]:
        if not self.alocadas and not self.nao_alocadas:
            return []
        linhas = [f"Alocação automática de docentes: {len(self.alocadas)} disciplina(s) alocada(s), "
                  f"{len(self.nao_alocadas)} sem docente."]
        linhas += [f"  • {t}" for t in self.alocadas]
        linhas += [f"  ⚠ {t}" for t in self.nao_alocadas]
        return linhas


def _cargas(semestre, professores) -> Counter:
    carga = Counter()
    for a in Atribuicao.objects.filter(turma__semestre=semestre, professor__isnull=False).select_related("disciplina"):
        carga[a.professor_id] += a.disciplina.aulas_semanais
    ensino = Counter()
    for at in AtividadeEnsino.objects.filter(semestre=semestre):
        ensino[at.professor_id] += at.horas
    for prof_id, horas in ensino.items():
        carga[prof_id] += min(horas, MAX_HORAS_ORIENTACAO)
    from apps.horarios.models import horas_reservas_por_professor

    for prof_id, horas in horas_reservas_por_professor(semestre).items():
        carga[prof_id] += horas
    return carga


def _ocupacao(prof, carga):
    abaixo_do_minimo = carga < prof.minimo_aulas
    maximo = prof.limite_aulas or 20
    return (not abaixo_do_minimo, carga / maximo if maximo else carga, carga, prof.nome)


@transaction.atomic
def alocar_docentes(semestre, atribuicoes=None) -> ResultadoAlocacao:
    resultado = ResultadoAlocacao()
    pendentes = atribuicoes if atribuicoes is not None else Atribuicao.objects.filter(
        turma__semestre=semestre, professor__isnull=True)
    pendentes = sorted(pendentes.select_related("disciplina__area", "turma__curso"),
                       key=lambda a: (-a.disciplina.aulas_semanais, a.disciplina.nome))
    if not pendentes:
        return resultado
    professores = list(Professor.objects.filter(ativo=True).select_related("perfil").prefetch_related("areas"))
    carga = _cargas(semestre, professores)
    for a in pendentes:
        d = a.disciplina
        rotulo = f"{d.nome} – {a.turma} ({d.aulas_semanais} h/a)"
        if d.area_id is None:
            resultado.nao_alocadas.append(f"{rotulo}: disciplina sem área de conhecimento.")
            continue
        da_area = [p for p in professores if any(ar.id == d.area_id for ar in p.areas.all())]
        if not da_area:
            resultado.nao_alocadas.append(f"{rotulo}: nenhum docente ativo da área {d.area}.")
            continue
        cabem = [p for p in da_area
                 if p.limite_aulas is None or carga[p.id] + d.aulas_semanais <= p.limite_aulas]
        if not cabem:
            resultado.nao_alocadas.append(
                f"{rotulo}: todos os docentes da área {d.area} atingiriam o máximo do perfil RAD.")
            continue
        escolhido = min(cabem, key=lambda p: _ocupacao(p, carga[p.id]))
        a.professor = escolhido
        a.save(update_fields=["professor"])
        resultado.ids.append(a.pk)
        carga[escolhido.id] += d.aulas_semanais
        resultado.alocadas.append(f"{rotulo} → {escolhido.nome} (carga: {carga[escolhido.id]} h/a)")
    return resultado
