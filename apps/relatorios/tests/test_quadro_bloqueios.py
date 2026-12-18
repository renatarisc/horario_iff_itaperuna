from django.test import TestCase

from apps.cadastros.choices import DiaSemana, TurnoCurso
from apps.horarios.models import GradeHorario, HorarioAula, RegraExcecao
from apps.horarios.tests import fabrica as f
from apps.relatorios.services import grade_da_turma


def motivos(quadro):
    return {(linha["horario"].chave, d.value): c["bloqueio"]
            for linha in quadro["linhas"] for d, c in zip(quadro["dias"], linha["celulas"]) if c["bloqueio"]}


class MotivoDoBloqueioNoQuadroTest(TestCase):
    def test_quadro_da_turma_mostra_bloqueio_do_curso_e_da_turma(self):
        sem = f.semestre()
        curso = f.curso(TurnoCurso.VESPERTINO)
        t1, t2 = f.turma(sem, curso), f.turma(sem, curso)
        grade = GradeHorario.objects.create(semestre=sem, nome="g")
        t1h = HorarioAula.objects.get(turno="T", ordem=1)
        t2h = HorarioAula.objects.get(turno="T", ordem=2)
        clube = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.BLOQUEIO_CURSO, semestre=sem,
                                            dia=DiaSemana.SEGUNDA, descricao="Clube de Leitura")
        clube.cursos.set([curso])
        clube.turmas.set([t1])
        clube.horarios.set([t1h])
        visita = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.TURMA_INDISPONIVEL, semestre=sem,
                                             dia=DiaSemana.TERCA, turma=t2, descricao="Visita técnica")
        visita.horarios.set([t2h])

        self.assertEqual(motivos(grade_da_turma(grade, t1)).get(("T1", DiaSemana.SEGUNDA)), "Clube de Leitura")
        self.assertNotIn(("T2", DiaSemana.TERCA), motivos(grade_da_turma(grade, t1)))
        m2 = motivos(grade_da_turma(grade, t2))
        self.assertNotIn(("T1", DiaSemana.SEGUNDA), m2)  # bloqueio do curso só para t1
        self.assertEqual(m2.get(("T2", DiaSemana.TERCA)), "Visita técnica")
