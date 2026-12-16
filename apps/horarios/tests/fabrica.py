"""Criação de dados mínimos para os testes."""
from apps.cadastros.choices import DiaSemana, Nivel, TipoAtividadeEnsino, TipoEtapa, Turno, TurnoCurso
from apps.cadastros.models import (
    AreaConhecimento, AtividadeEnsino, Atribuicao, Curso, Disciplina, Laboratorio, PerfilRAD, PreferenciaTurno, Professor,
    SemestreLetivo, Turma,
)

_seq = {"n": 0}


def _n():
    _seq["n"] += 1
    return _seq["n"]


def semestre():
    return SemestreLetivo.objects.create(ano=2030, semestre=1, ativo=True)


def curso(turno=TurnoCurso.INTEGRAL, nivel=Nivel.TECNICO_CONCOMITANTE):
    """Curso técnico diurno genérico. Integrado (nivel=TECNICO_INTEGRADO) só nos testes da premissa
    "integrado_dia", que exige ao menos 20 tempos semanais por turma."""
    n = _n()
    tipo = TipoEtapa.PERIODO if turno == TurnoCurso.NOTURNO else TipoEtapa.ANO
    return Curso.objects.create(nome=f"Curso {n}", sigla=f"C{n}", nivel=nivel,
                                turno=turno, tipo_etapa=tipo, quantidade_etapas=3)


def turma(sem, c, almoco=""):
    return Turma.objects.create(semestre=sem, curso=c, etapa=1, identificador=f"T{_n()}", almoco=almoco)


def area():
    return AreaConhecimento.objects.create(nome=f"Área {_n()}")


def laboratorio():
    n = _n()
    return Laboratorio.objects.create(nome=f"Lab {n}", sigla=f"L{n}")


def professor(perfil="MINISTRANTE", orientacao=0, semestre_=None):
    n = _n()
    prof = Professor.objects.create(nome=f"Prof {n}", siape=f"S{n}", perfil=PerfilRAD.buscar(perfil))
    if orientacao:
        AtividadeEnsino.objects.create(professor=prof, semestre=semestre_ or SemestreLetivo.atual(),
                                       tipo=TipoAtividadeEnsino.ESTAGIO, horas=orientacao, detalhamento="Aluno")
    return prof


def atribuir(t, prof, aulas, area_=None, lab=None):
    d = Disciplina.objects.create(curso=t.curso, etapa=t.etapa, nome=f"Disc {_n()}", sigla=f"D{_n()}",
                                  aulas_semanais=aulas, area=area_, laboratorio=lab)
    return Atribuicao.objects.create(turma=t, disciplina=d, professor=prof)


def preferencias(prof, sem, pares):
    PreferenciaTurno.objects.bulk_create(
        PreferenciaTurno(professor=prof, semestre=sem, dia=d, turno=t) for d, t in pares)


TODOS_MANHA_TARDE = [(d, t) for d in DiaSemana for t in (Turno.MANHA, Turno.TARDE)]
