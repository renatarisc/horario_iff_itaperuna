from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.cadastros.choices import DiaSemana, TurnoCurso
from apps.horarios.models import GradeHorario, GradeManual, HorarioAula
from apps.horarios.services.manual import colocar
from apps.horarios.services.manual_para_horario import NaoPodeAtualizar, atualizar, conferir, transformar

from . import fabrica as f


def h(chave):
    return HorarioAula.objects.get(turno=chave[0], ordem=int(chave[1:]))


class ManualParaHorarioTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.t = f.turma(self.sem, f.curso(TurnoCurso.INTEGRAL))
        self.p = f.professor()
        f.preferencias(self.p, self.sem, f.TODOS_MANHA_TARDE)
        self.a = f.atribuir(self.t, self.p, 2)
        self.gm = GradeManual.objects.create(semestre=self.sem, nome="Direção")

    def test_completo_vira_horario_travado_de_origem_manual(self):
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M1"))
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M2"))
        conf = conferir(self.gm)
        self.assertEqual(conf.faltando, [])
        self.assertEqual(conf.fora, [])
        grade, _ = transformar(self.gm, "Oficial", None)
        self.assertEqual(grade.origem, GradeHorario.Origem.MANUAL)
        self.assertEqual(grade.grade_manual, self.gm)
        self.assertIn("manual", str(grade))
        self.assertCountEqual(grade.aulas.values_list("dia", "horario__ordem", "fixada", "professor_id"),
                              [(DiaSemana.SEGUNDA, 1, True, self.p.pk), (DiaSemana.SEGUNDA, 2, True, self.p.pk)])

    def test_turma_incompleta_e_disciplina_sem_docente(self):
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M1"))
        sem_docente = f.atribuir(self.t, None, 2)
        colocar(self.gm, sem_docente, DiaSemana.TERCA, h("M1"))
        conf = conferir(self.gm)
        self.assertEqual(len(conf.aulas), 1)
        self.assertTrue(any("sem docente" in t for t in conf.fora))
        turma, colocadas, total, faltam = conf.faltando[0]
        self.assertEqual((turma, colocadas, total, faltam), (self.t, 1, 2, 1))  # sem docente não conta
        self.assertFalse(conf.completo)
        grade, _ = transformar(self.gm, "Parcial", None)
        self.assertIn("Turmas incompletas", grade.log_geracao)

    def test_atualizar_a_partir_do_manual_e_publicado_nao_muda(self):
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M1"))
        grade, _ = transformar(self.gm, "V1", None)
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M2"))
        atualizar(grade)
        self.assertEqual(grade.aulas.count(), 2)
        grade.status = GradeHorario.Status.PUBLICADO
        grade.save()
        with self.assertRaises(NaoPodeAtualizar):
            atualizar(grade)

    def test_telas(self):
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M1"))
        self.client.force_login(get_user_model().objects.create_superuser("adm", password="x"))
        url = reverse("horarios:manual_transformar", args=[self.gm.pk])
        self.assertContains(self.client.get(url), "Conferência")
        resp = self.client.post(url, {"nome": "Do manual"})
        grade = GradeHorario.objects.get(nome="Do manual")
        self.assertRedirects(resp, reverse("horarios:detalhe", args=[grade.pk]))
        self.assertContains(self.client.get(reverse("horarios:detalhe", args=[grade.pk])), "Atualizar a partir do manual")
        self.assertContains(self.client.get(reverse("horarios:lista")), "origem-manual")

    def test_conferencia_aponta_regra_obrigatoria_nas_aulas_ainda_nao_salvas(self):
        from apps.cadastros.choices import Turno

        so_manha = f.professor()
        f.preferencias(so_manha, self.sem, [(d, Turno.MANHA) for d in DiaSemana])
        colocar(self.gm, f.atribuir(self.t, so_manha, 2), DiaSemana.SEGUNDA, h("T2"))
        conf = conferir(self.gm)
        self.assertTrue(any("disponibilizou" in v.mensagem for v in conf.erros))
