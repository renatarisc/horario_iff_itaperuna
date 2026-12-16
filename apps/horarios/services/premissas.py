"""Premissas (regras) que a tela de geração permite marcar/desmarcar.

Algumas são estruturais e não podem ser desligadas (choques e turnos do curso).
"""
from __future__ import annotations

from dataclasses import dataclass

OBRIGATORIA = "obrigatória"
DESEJAVEL = "desejável"


@dataclass(frozen=True)
class Premissa:
    codigo: str
    rotulo: str
    tipo: str
    ajuda: str
    desativavel: bool = True


PREMISSAS = [
    Premissa("choques", "Sem choques de turma, docente ou laboratório", OBRIGATORIA,
             "Uma turma, um docente ou um laboratório nunca ficam em dois lugares ao mesmo tempo.",
             desativavel=False),
    Premissa("turnos_curso", "Aulas somente nos turnos do curso", OBRIGATORIA,
             "Curso integral: manhã e tarde; vespertino: tarde; noturno: noite.", desativavel=False),
    Premissa("carga_rad", "Carga horária dentro do máximo do perfil RAD", OBRIGATORIA,
             "Aulas + atividades de ensino do docente não passam do máximo do perfil RAD "
             "(ex.: Perfil C - 20h: 5 tempos). Os limites ficam no cadastro “Perfis RAD”.",
             desativavel=False),
    Premissa("tres_tempos", "Disciplinas de 3 tempos: juntas ou 2 + 1", OBRIGATORIA,
             "De preferência os 3 tempos seguidos no mesmo dia; se não for possível, 2 seguidos + 1 "
             "em outro dia. Nunca em 3 dias diferentes.",
             desativavel=False),
    Premissa("almoco_turma", "Almoço das turmas integrais (M5 ou T1)", OBRIGATORIA,
             "Cada turma integral fica sem aula em M5 ou em T1, distribuído para não lotar o refeitório."),
    Premissa("preferencia", "Preferências de turno dos docentes", OBRIGATORIA,
             "O docente só recebe aulas nos turnos que marcou como disponíveis."),
    Premissa("turnos_professor", "No máximo 2 turnos por dia por docente", OBRIGATORIA,
             "Evita que o docente trabalhe manhã, tarde e noite no mesmo dia."),
    Premissa("almoco_professor", "Almoço do docente (não dar M5 e T1 no mesmo dia)", OBRIGATORIA,
             "Garante intervalo de almoço ao docente."),
    Premissa("bloqueios", "Bloqueios gerais, de turma e de laboratório (regras de exceção)", OBRIGATORIA,
             "Inclui a reunião de quarta (16h10–17h50) e demais bloqueios cadastrados pela Direção."),
    Premissa("fixacoes", "Aulas fixadas por regra de exceção", OBRIGATORIA,
             "Aulas que a Direção fixou em dia e horário determinados."),
    Premissa("noturno_juntas", "Cursos noturnos: tempos da disciplina juntos no mesmo dia", OBRIGATORIA,
             "Nos cursos noturnos, todos os tempos semanais da disciplina ficam seguidos na mesma noite "
             "(ex.: 4 h/a → N1 a N4 no mesmo dia). Nunca divididos em dias diferentes, salvo exceção cadastrada "
             "por curso ou por curso e disciplina."),
    Premissa("janelas", "Turmas sem tempo vago (exceto 1 no almoço por semana)", OBRIGATORIA,
             "Nenhum tempo vago entre aulas da turma no dia. Admite-se só 1 por semana, "
             "no horário do almoço (M5 ou T1)."),
    Premissa("integrado_dia", "Integrados diurnos: aula todos os dias, mínimo de 4 tempos, começando às 07h30",
             OBRIGATORIA,
             "Toda turma de curso técnico integrado diurno tem aula nos 5 dias da semana, com no mínimo "
             "4 tempos por dia, e o dia sempre começa no 1º tempo da manhã (07h30)."),
    Premissa("atividades_lab", "Atividades extras em laboratórios", OBRIGATORIA,
             "O laboratório fica indisponível para aulas nos horários das atividades extras cadastradas."),
    # Por último no grupo: o cartão dela traz a tabela de regras cadastradas.
    Premissa("regras_docente", "Regras excepcionais por docente", OBRIGATORIA,
             "Ex.: docente que não pode dar aula às 07h30. Cadastradas nesta tela."),
    Premissa("distribuicao", "Aulas distribuídas na semana (até 2 por dia, seguidas)", DESEJAVEL,
             "Só em cursos diurnos não superiores: disciplina de 4 h/a fica 2 + 2 em dias diferentes, com as "
             "aulas do dia geminadas. Nos superiores diurnos os 4 tempos ficam de preferência juntos; nos noturnos vale a "
             "premissa obrigatória “tempos juntos no mesmo dia”."),
    Premissa("turnos_consecutivos", "Docente em turnos consecutivos", DESEJAVEL,
             "Evita docente de manhã e à noite no mesmo dia, sem aula à tarde."),
    Premissa("apos_17h", "Tarde preferencialmente até 17h", DESEJAVEL,
             "Evita aulas no 6º tempo da tarde (17h00–17h50)."),
    Premissa("intervalo", "Aulas geminadas sem atravessar o intervalo", DESEJAVEL,
             "Prefere que as 2 aulas seguidas de uma disciplina fiquem do mesmo lado do intervalo."),
]

POR_CODIGO = {p.codigo: p for p in PREMISSAS}
DESATIVAVEIS = [p for p in PREMISSAS if p.desativavel]


def normalizar_desativadas(codigos) -> frozenset[str]:
    return frozenset(c for c in (codigos or []) if c in POR_CODIGO and POR_CODIGO[c].desativavel)


def rotulos(codigos) -> list[str]:
    return [POR_CODIGO[c].rotulo for c in codigos if c in POR_CODIGO]
