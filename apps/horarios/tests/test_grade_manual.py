from collections import Counter

from django.test import TestCase

from apps.cadastros.choices import DiaSemana, Nivel, Turno, TurnoCurso
from apps.horarios.models import GradeManual, HorarioAula
from apps.horarios.services.gerador import gerar_e_salvar
from apps.horarios.services.manual import colocar
from apps.horarios.services.validador import validar_grade

from . import fabrica as f


def h(chave):
    return HorarioAula.objects.get(turno=chave[0], ordem=int(chave[1:]))


class GradeManualTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.t = f.turma(self.sem, f.curso(TurnoCurso.INTEGRAL))
        self.p = f.professor()
        f.preferencias(self.p, self.sem, f.TODOS_MANHA_TARDE)
        self.a = f.atribuir(self.t, self.p, 4)
        self.outras = []
        for _ in range(3):
            p = f.professor()
            f.preferencias(p, self.sem, f.TODOS_MANHA_TARDE)
            self.outras.append(f.atribuir(self.t, p, 4))
        self.gm = GradeManual.objects.create(semestre=self.sem, nome="Direção")

    def test_choque_de_turma_e_excesso_de_aulas_sao_impedidos(self):
        self.assertFalse(colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M1")).erro)
        self.assertIn("já tem aula", colocar(self.gm, self.outras[0], DiaSemana.SEGUNDA, h("M1")).erro)
        for chave in ("M2", "M3", "M4"):
            self.assertFalse(colocar(self.gm, self.a, DiaSemana.TERCA, h(chave)).erro)
        self.assertIn("todas as 4 aulas", colocar(self.gm, self.a, DiaSemana.QUARTA, h("M1")).erro)

    def test_choque_de_docente_em_outra_turma(self):
        t2 = f.turma(self.sem, self.t.curso)
        b = f.atribuir(t2, self.p, 2)
        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("M1"))
        self.assertIn("já tem aula", colocar(self.gm, b, DiaSemana.SEGUNDA, h("M1")).erro)

    def test_fora_do_turno_do_curso(self):
        self.assertIn("fora do turno", colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("N1")).erro)

    def test_gerador_mantem_as_aulas_manuais_e_completa_o_resto(self):
        # 2 aulas seguidas na quinta + 1 na sexta: o gerador não pode mexer nelas.
        manuais = {(DiaSemana.QUINTA, "T2"), (DiaSemana.QUINTA, "T3"), (DiaSemana.SEXTA, "M1")}
        for dia, chave in manuais:
            self.assertFalse(colocar(self.gm, self.a, dia, h(chave)).erro)
        grade = gerar_e_salvar(self.sem, "com manual", tentativas=5, semente=3, grade_manual=self.gm)
        aulas = {(x.dia, x.horario.chave): x for x in grade.aulas.filter(atribuicao=self.a).select_related("horario")}
        self.assertTrue(manuais <= set(aulas))
        self.assertTrue(all(aulas[m].fixada for m in manuais))
        self.assertEqual(len(aulas), 4)  # completou só a que faltava
        self.assertEqual(grade.aulas.count(), 16)

    def test_almoco_segue_a_grade_manual(self):
        from apps.horarios.services.manual import almocos_da_grade_manual

        colocar(self.gm, self.a, DiaSemana.SEGUNDA, h("T1"))
        self.assertEqual(almocos_da_grade_manual(self.gm), {self.t.id: "M5"})


class QuatroTemposPorCursoTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()

    def _aulas_por_dia(self, curso):
        t = f.turma(self.sem, curso)
        p = f.professor()
        a = f.atribuir(t, p, 4)
        grade = gerar_e_salvar(self.sem, "x", tentativas=3, semente=5)
        aulas = sorted(grade.aulas.filter(atribuicao=a).select_related("horario"), key=lambda x: x.horario.inicio)
        return grade, aulas

    def test_noturno_4_tempos_juntos_no_mesmo_dia(self):
        grade, aulas = self._aulas_por_dia(f.curso(TurnoCurso.NOTURNO))
        self.assertEqual(len({x.dia for x in aulas}), 1)
        self.assertEqual([x.horario.chave for x in aulas], ["N1", "N2", "N3", "N4"])
        self.assertNotIn("distribuicao", [v.regra for v in validar_grade(grade)])

    def test_superior_diurno_4_tempos_juntos(self):
        c = f.curso(TurnoCurso.INTEGRAL)
        c.nivel = Nivel.GRADUACAO
        c.save()
        _grade, aulas = self._aulas_por_dia(c)
        self.assertEqual(len({x.dia for x in aulas}), 1)

    def test_tecnico_diurno_continua_2_mais_2(self):
        _grade, aulas = self._aulas_por_dia(f.curso(TurnoCurso.INTEGRAL))
        self.assertEqual(sorted(Counter(x.dia for x in aulas).values()), [2, 2])


class NoturnoJuntasObrigatoriaTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.t = f.turma(self.sem, f.curso(TurnoCurso.NOTURNO))

    def test_tempos_noturnos_sempre_juntos_no_mesmo_dia(self):
        atribs = [f.atribuir(self.t, f.professor(), n) for n in (4, 2, 3, 2, 4)]
        grade = gerar_e_salvar(self.sem, "x", tentativas=5, semente=11)
        for a in atribs:
            aulas = sorted(grade.aulas.filter(atribuicao=a).select_related("horario"), key=lambda x: x.horario.ordem)
            self.assertEqual(len({x.dia for x in aulas}), 1, a)
            ordens = [x.horario.ordem for x in aulas]
            self.assertEqual(ordens, list(range(ordens[0], ordens[0] + len(ordens))))
        self.assertNotIn("noturno_juntas", [v.regra for v in validar_grade(grade)])

    def test_impedimento_ao_separar(self):
        from apps.horarios.services.contexto import carregar_contexto
        from apps.horarios.services.restricoes import Estado

        a = f.atribuir(self.t, f.professor(), 4)
        ctx = carregar_contexto(self.sem)
        self.assertIn(a.pk, ctx.juntas_obrigatorias)
        estado = Estado(ctx)
        d = ctx.demandas[a.pk]
        n1, n2, n4 = (ctx.slot_por_chave(k) for k in ("N1", "N2", "N4"))
        estado.alocar(d, 0, [n1, n2], False)
        self.assertFalse(estado.pode_alocar(d, 1, [n1], False))  # outro dia
        self.assertFalse(estado.pode_alocar(d, 0, [n4], False))  # mesmo dia, mas não seguido
        self.assertNotIn(a.pk, carregar_contexto(self.sem, ["noturno_juntas"]).juntas_obrigatorias)

    def test_excecao_por_curso_ou_por_disciplina(self):
        from apps.horarios.models import RegraExcecao
        from apps.horarios.services.contexto import carregar_contexto

        a = f.atribuir(self.t, f.professor(), 4)
        b = f.atribuir(self.t, f.professor(), 4)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO, semestre=self.sem,
                                            curso=self.t.curso, disciplina=a.disciplina, descricao="Pedido do NDE")
        ctx = carregar_contexto(self.sem)
        self.assertNotIn(a.pk, ctx.juntas_obrigatorias)
        self.assertIn(b.pk, ctx.juntas_obrigatorias)
        self.assertTrue(any("Pedido do NDE" in x for x in ctx.avisos))
        regra.disciplina = None  # curso inteiro
        regra.save()
        ctx = carregar_contexto(self.sem)
        self.assertFalse({a.pk, b.pk} & ctx.juntas_obrigatorias)
        grade = gerar_e_salvar(self.sem, "x", tentativas=5, semente=3)
        self.assertNotIn("noturno_juntas", [v.regra for v in validar_grade(grade)])

    def test_grade_manual_separada_prevalece(self):
        a = f.atribuir(self.t, f.professor(), 4)
        gm = GradeManual.objects.create(semestre=self.sem, nome="m")
        r = colocar(gm, a, DiaSemana.SEGUNDA, h("N1"))
        self.assertFalse(r.erro)
        r = colocar(gm, a, DiaSemana.TERCA, h("N1"))
        self.assertTrue(any("noturno" in x for x in r.avisos))
        grade = gerar_e_salvar(self.sem, "x", tentativas=3, semente=2, grade_manual=gm)
        self.assertEqual(grade.aulas.filter(atribuicao=a).count(), 4)
        self.assertTrue(grade.aulas.filter(atribuicao=a, dia=DiaSemana.TERCA, horario=h("N1"), fixada=True).exists())


class AvisosGradeManualTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.t = f.turma(self.sem, f.curso(TurnoCurso.INTEGRAL))
        self.gm = GradeManual.objects.create(semestre=self.sem, nome="avisos")

    def test_laboratorio_indisponivel_e_atividade_extra(self):
        from apps.horarios.models import AtividadeLaboratorio, RegraExcecao

        lab = f.laboratorio()
        a = f.atribuir(self.t, f.professor(), 4, lab=lab)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.LABORATORIO_INDISPONIVEL, semestre=self.sem,
                                            laboratorio=lab, dia=DiaSemana.SEGUNDA, descricao="manutenção")
        regra.horarios.set([h("M1")])
        at = AtividadeLaboratorio.objects.create(semestre=self.sem, laboratorio=lab, descricao="monitoria",
                                                 dia=DiaSemana.TERCA)
        at.horarios.set([h("M2")])
        r1 = colocar(self.gm, a, DiaSemana.SEGUNDA, h("M1"))
        r2 = colocar(self.gm, a, DiaSemana.TERCA, h("M2"))
        self.assertFalse(r1.erro or r2.erro)
        self.assertTrue(any("manutenção" in x for x in r1.avisos))
        self.assertTrue(any("monitoria" in x for x in r2.avisos))

    def test_almoco_da_turma(self):
        a = f.atribuir(self.t, f.professor(), 4)
        b = f.atribuir(self.t, f.professor(), 4)
        self.assertFalse(colocar(self.gm, a, DiaSemana.SEGUNDA, h("M5")).avisos)
        r = colocar(self.gm, b, DiaSemana.QUARTA, h("T1"))
        self.assertFalse(r.erro)
        self.assertTrue(any("almoço" in x for x in r.avisos))

    def test_docente_em_3_turnos(self):
        noturno = f.turma(self.sem, f.curso(TurnoCurso.NOTURNO))
        p = f.professor()
        a, b = f.atribuir(self.t, p, 4), f.atribuir(noturno, p, 4)
        colocar(self.gm, a, DiaSemana.SEGUNDA, h("M1"))
        colocar(self.gm, a, DiaSemana.SEGUNDA, h("T3"))
        r = colocar(self.gm, b, DiaSemana.SEGUNDA, h("N1"))
        self.assertFalse(r.erro)
        self.assertTrue(any("3 turnos" in x for x in r.avisos))

    def test_tres_tempos(self):
        a = f.atribuir(self.t, f.professor(), 3)
        colocar(self.gm, a, DiaSemana.SEGUNDA, h("M1"))
        r = colocar(self.gm, a, DiaSemana.SEGUNDA, h("M3"))
        self.assertTrue(any("não estão seguidas" in x for x in r.avisos))
        r = colocar(self.gm, a, DiaSemana.TERCA, h("M1"))
        self.assertFalse(any("3 dias" in x for x in r.avisos))
        self.gm.aulas.filter(dia=DiaSemana.SEGUNDA, horario=h("M3")).delete()
        r = colocar(self.gm, a, DiaSemana.QUARTA, h("M1"))
        self.assertTrue(any("3 dias" in x for x in r.avisos))


class DisponibilidadeGradeManualTest(TestCase):
    def test_fora_da_disponibilidade_aceita_com_aviso(self):
        from apps.horarios.services.manual import montar_tela

        sem = f.semestre()
        t = f.turma(sem, f.curso(TurnoCurso.INTEGRAL))
        p = f.professor()
        f.preferencias(p, sem, [(DiaSemana.SEGUNDA, Turno.MANHA)])
        a = f.atribuir(t, p, 2)
        sem_pref = f.atribuir(t, f.professor(), 2)
        gm = GradeManual.objects.create(semestre=sem, nome="disp")
        r = colocar(gm, a, DiaSemana.TERCA, h("M1"))
        self.assertFalse(r.erro)
        self.assertTrue(any("Fora da disponibilidade" in x for x in r.avisos))
        r = colocar(gm, a, DiaSemana.SEGUNDA, h("M1"))
        self.assertFalse(r.erro or any("disponibilidade" in x for x in r.avisos))
        ocup = montar_tela(gm, t)["ocupacoes"]
        self.assertEqual(ocup[str(a.pk)]["disponivel"], [f"{DiaSemana.SEGUNDA}-M"])
        self.assertIsNone(ocup[str(sem_pref.pk)]["disponivel"])  # sem preferências = tudo liberado
        self.assertFalse(colocar(gm, sem_pref, DiaSemana.SEXTA, h("T2")).erro)

    def test_regra_de_indisponibilidade_do_docente_avisa(self):
        from apps.horarios.models import RegraExcecao
        from apps.horarios.services.manual import montar_tela

        sem = f.semestre()
        t = f.turma(sem, f.curso(TurnoCurso.INTEGRAL))
        p = f.professor()
        a = f.atribuir(t, p, 2)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.PROFESSOR_INDISPONIVEL, semestre=sem,
                                            professor=p, dia=DiaSemana.SEGUNDA, descricao="não pode 07h30")
        regra.horarios.set([h("M1")])
        gm = GradeManual.objects.create(semestre=sem, nome="regra")
        r = colocar(gm, a, DiaSemana.SEGUNDA, h("M1"))
        self.assertFalse(r.erro)
        self.assertTrue(any("não pode 07h30" in x for x in r.avisos))
        self.assertFalse(colocar(gm, a, DiaSemana.SEGUNDA, h("M2")).erro)
        regras = montar_tela(gm, t)["ocupacoes"][str(a.pk)]["regras"]
        self.assertEqual(regras, {f"{DiaSemana.SEGUNDA}-{h('M1').pk}": "não pode 07h30"})
