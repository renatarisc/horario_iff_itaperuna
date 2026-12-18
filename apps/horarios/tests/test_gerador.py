from collections import Counter

from django.test import TestCase

from apps.cadastros.choices import DiaSemana, Turno, TurnoCurso
from apps.horarios.models import HorarioAula, RegraExcecao
from apps.horarios.services.gerador import dividir_em_blocos, gerar_e_salvar
from apps.horarios.services.validador import ERRO, checar_movimento, validar_grade

from . import fabrica as f


def chaves(grade, **filtros):
    return [(a.dia, a.horario.chave) for a in grade.aulas.filter(**filtros).select_related("horario")]


class DivisaoEmBlocosTest(TestCase):
    def test_quatro_aulas_viram_dois_blocos_de_dois(self):
        from apps.horarios.services.contexto import Demanda

        d = Demanda(1, 1, 1, 1, 4, None, 0, "x")
        self.assertEqual([b.tamanho for b in dividir_em_blocos(d)], [2, 2])
        d3 = Demanda(1, 1, 1, 1, 3, None, 0, "x")
        self.assertEqual([b.tamanho for b in dividir_em_blocos(d3)], [3])


class GeradorTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.integral = f.curso(TurnoCurso.INTEGRAL)

    def gerar(self):
        return gerar_e_salvar(self.sem, "teste", tentativas=5, semente=7)

    def test_aloca_todas_as_aulas_sem_violar_regras_obrigatorias(self):
        t = f.turma(self.sem, self.integral)
        for _ in range(6):
            p = f.professor()
            f.preferencias(p, self.sem, f.TODOS_MANHA_TARDE)
            f.atribuir(t, p, 4)
        grade = self.gerar()
        self.assertEqual(grade.aulas.count(), 24)
        self.assertEqual([v for v in validar_grade(grade) if v.nivel == ERRO], [])

    def test_disciplina_de_4_aulas_fica_em_2_dias_distintos(self):
        t = f.turma(self.sem, self.integral)
        p = f.professor()
        a = f.atribuir(t, p, 4)
        grade = self.gerar()
        por_dia = Counter(dia for dia, _ in chaves(grade, atribuicao=a))
        self.assertEqual(sorted(por_dia.values()), [2, 2])

    def test_respeita_reuniao_de_quarta_e_preferencias(self):
        t = f.turma(self.sem, f.curso(TurnoCurso.VESPERTINO))
        p = f.professor()
        f.preferencias(p, self.sem, [(DiaSemana.QUARTA, Turno.TARDE)])
        f.atribuir(t, p, 4)
        grade = self.gerar()
        posicoes = chaves(grade)
        self.assertTrue(all(dia == DiaSemana.QUARTA for dia, _ in posicoes))
        self.assertFalse({"T5", "T6"} & {c for _, c in posicoes})
        self.assertEqual(len(posicoes), 4)  # T1..T4 na quarta

    def test_turma_integral_tem_almoco(self):
        t = f.turma(self.sem, self.integral, almoco="M5")
        f.atribuir(t, f.professor(), 4)
        grade = self.gerar()
        self.assertNotIn("M5", [c for _, c in chaves(grade)])

    def test_professor_nao_da_aula_em_M5_e_T1_no_mesmo_dia(self):
        p = f.professor()
        f.preferencias(p, self.sem, [(DiaSemana.SEGUNDA, Turno.MANHA), (DiaSemana.SEGUNDA, Turno.TARDE)])
        t1 = f.turma(self.sem, self.integral, almoco="T1")
        t2 = f.turma(self.sem, self.integral, almoco="M5")
        f.atribuir(t1, p, 4)
        f.atribuir(t2, p, 2)
        grade = self.gerar()
        usados = {c for _, c in chaves(grade, professor=p)}
        self.assertFalse({"M5", "T1"} <= usados)

    def test_laboratorio_sem_choque(self):
        lab = f.laboratorio()
        for _ in range(3):
            t = f.turma(self.sem, self.integral)
            f.atribuir(t, f.professor(), 10, lab=lab)
        grade = self.gerar()
        uso = Counter((a.dia, a.horario_id) for a in grade.aulas.filter(laboratorio=lab))
        self.assertEqual(sum(uso.values()), 30)
        self.assertEqual(max(uso.values()), 1)

    def test_regra_de_fixacao(self):
        t = f.turma(self.sem, self.integral)
        a = f.atribuir(t, f.professor(), 2)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.FIXAR_AULA, semestre=self.sem,
                                            dia=DiaSemana.SEXTA, atribuicao=a, descricao="fixa")
        regra.horarios.set(HorarioAula.objects.filter(turno="M", ordem__in=[1, 2]))
        grade = self.gerar()
        self.assertCountEqual(chaves(grade), [(DiaSemana.SEXTA, "M1"), (DiaSemana.SEXTA, "M2")])
        self.assertTrue(all(x.fixada for x in grade.aulas.all()))

    def test_bloqueio_por_curso(self):
        bloqueado = f.curso(TurnoCurso.VESPERTINO)
        livre = f.curso(TurnoCurso.VESPERTINO)
        t1, t2 = f.turma(self.sem, bloqueado), f.turma(self.sem, livre)
        f.atribuir(t1, f.professor(), 4)
        f.atribuir(t2, f.professor(), 4)
        tarde = HorarioAula.objects.filter(turno="T", ordem__lte=4)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.BLOQUEIO_CURSO, semestre=self.sem,
                                            dia=DiaSemana.SEGUNDA, descricao="Clube de Leitura")
        regra.cursos.set([bloqueado])
        regra.horarios.set(tarde)
        from apps.horarios.services.contexto import carregar_contexto
        ctx = carregar_contexto(self.sem)
        posicoes = {(DiaSemana.SEGUNDA, h.id) for h in tarde}
        self.assertTrue(posicoes <= ctx.bloqueio_turma[t1.id])
        self.assertFalse(posicoes & ctx.bloqueio_turma.get(t2.id, set()))
        grade = self.gerar()
        self.assertFalse({(DiaSemana.SEGUNDA, h.chave) for h in tarde} & set(chaves(grade, turma=t1)))

    def test_bloqueio_por_curso_so_em_turmas_escolhidas(self):
        c1, c2 = f.curso(TurnoCurso.VESPERTINO), f.curso(TurnoCurso.VESPERTINO)
        t1a, t1b, t2 = f.turma(self.sem, c1), f.turma(self.sem, c1), f.turma(self.sem, c2)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.BLOQUEIO_CURSO, semestre=self.sem,
                                            dia=DiaSemana.TERCA, descricao="Olimpíada")
        regra.cursos.set([c1, c2])
        regra.turmas.set([t1a])  # c1: só t1a; c2 sem turma marcada = todas
        regra.horarios.set(HorarioAula.objects.filter(turno="T", ordem=1))
        from apps.horarios.services.contexto import carregar_contexto
        ctx = carregar_contexto(self.sem)
        self.assertTrue(ctx.bloqueio_turma.get(t1a.id))
        self.assertFalse(ctx.bloqueio_turma.get(t1b.id))
        self.assertTrue(ctx.bloqueio_turma.get(t2.id))


class TresTemposETemposVagosTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.integral = f.curso(TurnoCurso.INTEGRAL)

    def test_disciplina_de_3_tempos_fica_junta(self):
        t = f.turma(self.sem, self.integral)
        a = f.atribuir(t, f.professor(), 3)
        grade = gerar_e_salvar(self.sem, "x", tentativas=3, semente=3)
        aulas = sorted(grade.aulas.filter(atribuicao=a).select_related("horario"),
                       key=lambda x: (x.dia, x.horario.inicio))
        self.assertEqual(len({x.dia for x in aulas}), 1)
        self.assertEqual([x.horario.ordem for x in aulas], [aulas[0].horario.ordem + i for i in range(3)])

    def test_3_tempos_nunca_em_3_dias(self):
        from apps.horarios.services.contexto import carregar_contexto
        from apps.horarios.services.restricoes import Codigo, Estado

        t = f.turma(self.sem, self.integral)
        a = f.atribuir(t, f.professor(), 3)
        ctx = carregar_contexto(self.sem)
        estado = Estado(ctx)
        d = ctx.demandas[a.pk]
        m1 = ctx.slot_por_chave("M1")
        estado.alocar(d, DiaSemana.SEGUNDA, [m1], False)
        estado.alocar(d, DiaSemana.TERCA, [m1], False)
        codigos = [i.codigo for i in estado.impedimentos(d, DiaSemana.QUARTA, [m1], False)]
        self.assertIn(Codigo.TRES_TEMPOS, codigos)
        self.assertNotIn(Codigo.TRES_TEMPOS,
                         [i.codigo for i in estado.impedimentos(d, DiaSemana.TERCA, [ctx.slot_por_chave("M2")], False)])

    def test_3_tempos_2_no_mesmo_dia_precisam_ser_seguidas(self):
        """Caso real: quarta 1º e 3º tempos + segunda 1 aula (2 + 1, mas as 2 separadas) é proibido."""
        from apps.horarios.services.contexto import carregar_contexto
        from apps.horarios.services.restricoes import Codigo, Estado
        from apps.horarios.services.validador import ERRO, validar_grade

        t = f.turma(self.sem, self.integral)
        a = f.atribuir(t, f.professor(), 3)
        ctx = carregar_contexto(self.sem)
        estado = Estado(ctx)
        d = ctx.demandas[a.pk]
        m1, m2, m3 = (ctx.slot_por_chave(c) for c in ("M1", "M2", "M3"))
        estado.alocar(d, DiaSemana.QUARTA, [m1], False)
        self.assertIn(Codigo.TRES_TEMPOS, [i.codigo for i in estado.impedimentos(d, DiaSemana.QUARTA, [m3], False)])
        self.assertNotIn(Codigo.TRES_TEMPOS, [i.codigo for i in estado.impedimentos(d, DiaSemana.QUARTA, [m2], False)])

        # Grade montada à mão desse jeito: a validação acusa erro (regra sempre aplicada).
        from apps.horarios.models import Aula, GradeHorario

        g = GradeHorario.objects.create(semestre=self.sem, nome="manual")
        for dia, s in ((DiaSemana.QUARTA, m1), (DiaSemana.QUARTA, m3), (DiaSemana.SEGUNDA, m1)):
            Aula.objects.create(grade=g, atribuicao=a, turma=t, professor=a.professor, dia=dia, horario_id=s.id)
        erros = [v for v in validar_grade(g) if v.nivel == ERRO and v.regra == Codigo.TRES_TEMPOS]
        self.assertEqual(len(erros), 1)

    def test_turma_sem_tempo_vago(self):
        t = f.turma(self.sem, self.integral)
        for aulas in (4, 4, 3, 3, 2, 2, 4):
            p = f.professor()
            f.preferencias(p, self.sem, f.TODOS_MANHA_TARDE)
            f.atribuir(t, p, aulas)
        grade = gerar_e_salvar(self.sem, "x", tentativas=5, semente=11)
        self.assertEqual(grade.aulas.count(), 22)
        self.assertEqual([v.mensagem for v in validar_grade(grade) if v.regra == "janelas"], [])

    def test_tempo_vago_fora_do_almoco_e_erro(self):
        from apps.horarios.models import Aula

        t = f.turma(self.sem, self.integral, almoco="M5")
        a = f.atribuir(t, f.professor(), 2)
        grade = gerar_e_salvar(self.sem, "x", tentativas=1, semente=1)
        grade.aulas.all().delete()
        h = {x.chave: x for x in HorarioAula.objects.all()}
        # Segunda: M1 e M3 (M2 vago) -> erro. Terça: M4 e T2 (T1 vago = almoço) -> permitido.
        for dia, chave in [(DiaSemana.SEGUNDA, "M1"), (DiaSemana.SEGUNDA, "M3")]:
            Aula.objects.create(grade=grade, atribuicao=a, turma=t, professor=a.professor, dia=dia, horario=h[chave])
        erros = [v for v in validar_grade(grade) if v.regra == "janelas"]
        self.assertEqual(len(erros), 1)
        self.assertEqual(erros[0].nivel, ERRO)
        grade.aulas.all().delete()
        for dia, chave in [(DiaSemana.TERCA, "M4"), (DiaSemana.TERCA, "T2")]:
            Aula.objects.create(grade=grade, atribuicao=a, turma=t, professor=a.professor, dia=dia, horario=h[chave])
        self.assertEqual([v for v in validar_grade(grade) if v.regra == "janelas"], [])


class DescarteTest(TestCase):
    def test_horario_que_viola_regra_obrigatoria_nao_e_salvo_nem_aloca_docente(self):
        from apps.cadastros.models import Atribuicao
        from apps.horarios.models import GradeHorario
        from apps.horarios.services.gerador import GeracaoInviavel

        sem = f.semestre()
        t = f.turma(sem, f.curso(TurnoCurso.VESPERTINO))
        area = f.area()
        p = f.professor()
        p.areas.add(area)
        f.preferencias(p, sem, [(DiaSemana.SEGUNDA, Turno.MANHA)])  # vespertino: nada cabe
        a = f.atribuir(t, None, 2, area_=area)
        with self.assertRaises(GeracaoInviavel) as erro:
            gerar_e_salvar(sem, "x", tentativas=2, semente=1, alocar_docentes=True)
        # Nenhum horário "oficial": só sugestões, que dizem qual premissa quebram e onde.
        self.assertTrue(erro.exception.lote)
        sugestoes = GradeHorario.objects.all()
        self.assertTrue(sugestoes.exists())
        self.assertTrue(all(g.sugestao_lote == erro.exception.lote for g in sugestoes))
        g = sugestoes.first()
        self.assertEqual(g.aulas.count(), 2)
        self.assertTrue(all(q["premissa"] == "preferencia" for q in g.quebras))
        self.assertIn("não disponibilizou este turno", g.quebras[0]["onde"])
        self.assertIsNotNone(Atribuicao.objects.get(pk=a.pk).professor)  # as sugestões usam o docente

        # Telas: lista das sugestões e aviso no horário.
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        u = get_user_model().objects.create_superuser("admin-sug", "a@x.com", "x")
        self.client.force_login(u)
        pagina = self.client.get(reverse("horarios:sugestoes", args=[erro.exception.lote])).content.decode()
        self.assertIn("Premissa quebrada: Preferências de turno dos docentes", pagina)
        self.assertIn("não disponibilizou este turno", pagina)
        detalhe = self.client.get(reverse("horarios:detalhe", args=[g.pk])).content.decode()
        self.assertIn("Sugestão de horário: quebra", detalhe)
        # Cada quebra abre o horário do docente com a posição destacada em vermelho.
        import html
        import re

        link = html.unescape(re.search(r'class="item-problema" href="([^"]+)"', detalhe).group(1))
        self.assertIn(reverse("relatorios:professor", args=[g.pk, p.pk]), link)
        relatorio = self.client.get(link).content.decode()
        self.assertEqual(relatorio.count(" problema\""), 1)
        self.assertIn("não disponibilizou este turno", relatorio)
        self.client.post(reverse("horarios:sugestoes_excluir", args=[erro.exception.lote]), {"manter": g.pk})
        self.assertEqual(list(GradeHorario.objects.values_list("pk", flat=True)), [g.pk])

    def test_sem_sugestao_possivel_nada_e_salvo_nem_aloca_docente(self):
        from apps.cadastros.models import Atribuicao
        from apps.horarios.models import GradeHorario
        from apps.horarios.services.gerador import GeracaoInviavel

        sem = f.semestre()
        t = f.turma(sem, f.curso(TurnoCurso.VESPERTINO))
        area = f.area()
        p = f.professor()
        p.areas.add(area)
        a = f.atribuir(t, None, 2, area_=area)
        f.atribuir(t, f.professor(), 40)  # mais aulas que tempos da turma: impossível mesmo afrouxando
        with self.assertRaises(GeracaoInviavel) as erro:
            gerar_e_salvar(sem, "x", tentativas=2, semente=1, alocar_docentes=True)
        self.assertIsNone(erro.exception.lote)
        self.assertFalse(GradeHorario.objects.exists())
        self.assertIsNone(Atribuicao.objects.get(pk=a.pk).professor)  # alocação automática desfeita


class ExcecaoAulasJuntasTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.t = f.turma(self.sem, f.curso(TurnoCurso.INTEGRAL))
        self.a = f.atribuir(self.t, f.professor(), 4)

    def _excecao(self):
        RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.AULAS_JUNTAS, semestre=self.sem,
                                    atribuicao=self.a, descricao="4 seguidas")

    def test_com_excecao_as_4_aulas_ficam_seguidas_no_mesmo_dia(self):
        self._excecao()
        grade = gerar_e_salvar(self.sem, "x", tentativas=3, semente=5)
        aulas = sorted(grade.aulas.filter(atribuicao=self.a).select_related("horario"),
                       key=lambda x: (x.dia, x.horario.inicio))
        self.assertEqual(len({x.dia for x in aulas}), 1)
        self.assertEqual(len({x.horario.turno for x in aulas}), 1)
        self.assertEqual([x.horario.ordem for x in aulas], [aulas[0].horario.ordem + i for i in range(4)])
        self.assertNotIn("distribuicao", [v.regra for v in validar_grade(grade)])

    def test_sem_excecao_continua_2_mais_2(self):
        grade = gerar_e_salvar(self.sem, "x", tentativas=3, semente=5)
        self.assertEqual(sorted(Counter(dia for dia, _ in chaves(grade, atribuicao=self.a)).values()), [2, 2])

    def test_premissa_desmarcada_ignora_a_excecao(self):
        from apps.horarios.services.contexto import carregar_contexto

        self._excecao()
        self.assertIn(self.a.pk, carregar_contexto(self.sem).aulas_juntas)
        self.assertNotIn(self.a.pk, carregar_contexto(self.sem, ["distribuicao"]).aulas_juntas)


class ValidacaoTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()

    def test_carga_acima_do_perfil_rad(self):
        t = f.turma(self.sem, f.curso(TurnoCurso.INTEGRAL))
        p = f.professor(perfil="COORDENAÇÃO DE CURSO", orientacao=4)  # máximo 12
        f.atribuir(t, p, 10)
        from apps.horarios.services.gerador import GeracaoInviavel

        with self.assertRaises(GeracaoInviavel) as erro:  # regra obrigatória: nem chega a gerar
            gerar_e_salvar(self.sem, "x", tentativas=1, semente=1)
        self.assertIn("excede o máximo de 12 h/a", str(erro.exception))

    def test_mover_para_horario_ocupado_nao_pode_ser_forcado(self):
        t = f.turma(self.sem, f.curso(TurnoCurso.VESPERTINO))
        f.atribuir(t, f.professor(), 2)
        f.atribuir(t, f.professor(), 2)
        grade = gerar_e_salvar(self.sem, "x", tentativas=1, semente=1)
        a, b = list(grade.aulas.all())[:2]
        problemas = checar_movimento(a, b.dia, b.horario_id)
        self.assertTrue(any(not p.pode_forcar for p in problemas))


class BuscaAmpliadaTest(TestCase):
    def test_horario_da_busca_ampliada_informa_premissa_afrouxada(self):
        from unittest import mock

        from django.contrib.auth import get_user_model

        from apps.horarios.services import gerador

        sem = f.semestre()
        t = f.turma(sem, f.curso(TurnoCurso.VESPERTINO))
        f.atribuir(t, f.professor(), 2)
        original = gerador.gerar
        chamadas = []

        def gerar_falhando_na_primeira(ctx, **k):
            r = original(ctx, **k)
            chamadas.append(ctx.relaxadas)
            if not ctx.relaxadas:  # simula a busca normal sem sucesso
                r.pendencias = ["Sem posição válida para 1 aula de X"]
            return r

        with mock.patch.object(gerador, "gerar", gerar_falhando_na_primeira):
            g = gerador.gerar_e_salvar(sem, "x", tentativas=2, semente=1)
        self.assertFalse(g.sugestao)
        self.assertEqual(len(g.premissas_afrouxadas), 1)
        self.assertIn("busca ampliada, com a premissa", g.log_geracao)
        self.client.force_login(get_user_model().objects.create_superuser("adm-ba", "a@x.com", "x"))
        pagina = self.client.get(f"/horarios/{g.pk}/").content.decode()
        self.assertIn("Premissa afrouxada: " + g.rotulos_afrouxadas[0], pagina)
        self.assertIn("0 pontos de quebra", pagina)


class IntegradoDiurnoTest(TestCase):
    """Premissa "integrado_dia": aula nos 5 dias, no mínimo 4 tempos por dia, começando às 07h30."""

    def setUp(self):
        from apps.cadastros.choices import Nivel

        self.sem = f.semestre()
        self.curso = f.curso(TurnoCurso.INTEGRAL, nivel=Nivel.TECNICO_INTEGRADO)
        self.t = f.turma(self.sem, self.curso)

    def _atribuir(self, cargas):
        for aulas in cargas:
            p = f.professor()
            f.preferencias(p, self.sem, f.TODOS_MANHA_TARDE)
            f.atribuir(self.t, p, aulas)

    def test_todos_os_dias_com_4_tempos_comecando_as_0730(self):
        self._atribuir([4, 4, 4, 4, 2, 2, 2])  # 22 tempos
        grade = gerar_e_salvar(self.sem, "integrado", tentativas=10, semente=3)
        por_dia = Counter(dia for dia, _ in chaves(grade))
        self.assertEqual(sorted(por_dia), list(range(5)))
        self.assertTrue(all(n >= 4 for n in por_dia.values()), por_dia)
        for dia in range(5):
            self.assertIn((dia, "M1"), chaves(grade), f"dia {dia} não começa às 07h30")
        self.assertEqual([v for v in validar_grade(grade) if v.nivel == ERRO], [])

    def test_turma_com_menos_de_20_tempos_nem_gera(self):
        from apps.horarios.services.gerador import GeracaoInviavel

        self._atribuir([4, 4, 4])
        with self.assertRaises(GeracaoInviavel) as erro:
            gerar_e_salvar(self.sem, "integrado", tentativas=1, semente=1)
        self.assertIn("no mínimo 20", str(erro.exception))

    def test_grade_sem_aula_as_0730_e_erro(self):
        from apps.horarios.models import GradeHorario

        self._atribuir([4, 4, 4, 4, 4])
        grade = gerar_e_salvar(self.sem, "integrado", tentativas=10, semente=3)
        aula = grade.aulas.get(dia=0, horario__turno=Turno.MANHA, horario__ordem=1)
        aula.horario = HorarioAula.objects.get(turno=Turno.TARDE, ordem=6)
        aula.save()
        regras = {v.regra for v in validar_grade(GradeHorario.objects.get(pk=grade.pk)) if v.nivel == ERRO}
        self.assertIn("integrado_dia", regras)
