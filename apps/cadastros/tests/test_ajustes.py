from decimal import Decimal
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.cadastros.choices import DiaSemana, Nucleo, TurnoCurso
from apps.cadastros.crud import CADASTROS
from apps.cadastros.models import AtividadeEnsino, Atribuicao, Disciplina, MatrizCurricular, SemestreLetivo
from apps.cadastros.services.alocacao_docentes import alocar_docentes
from apps.contas.grupos import DIRECAO
from apps.horarios.models import AtividadeLaboratorio, HorarioAula, RegraExcecao
from apps.horarios.services.exportacao import exportar_grade
from apps.horarios.services.gerador import gerar_e_salvar
from apps.horarios.tests import fabrica as f
from apps.importacao.servico import importar
from apps.importacao.tests.test_importacao import xlsx


class MatrizTest(TestCase):
    def test_totais_por_nucleo(self):
        c = f.curso()
        m = MatrizCurricular.padrao_para(c, 2025)
        m.save()
        for nome, nucleo, aulas in (("Português", Nucleo.BASICO, 3), ("Filosofia", Nucleo.POLITECNICO, 1),
                                    ("Redes", Nucleo.TECNOLOGICO, 2)):
            Disciplina.objects.create(curso=c, matriz=2025, etapa=1, nome=nome, nucleo=nucleo, aulas_semanais=aulas)
        m.horas_estagio = Decimal(100)
        m.save()
        totais = dict(m.quadro()["totais"])
        # 3 aulas × 40 semanas × 50 min / 60 = 100 h
        self.assertEqual(totais["Subtotal do Núcleo Básico"], Decimal("100.00"))
        self.assertEqual(totais["Carga Horária Total (obrigatória)"], Decimal("200.00"))
        self.assertIsNone(totais["Atividades Complementares"])
        self.assertEqual(totais["Carga Horária Total da parte profissionalizante (Politécnico + Tecnológico)"],
                         Decimal("100.00"))


class ImportacaoAjustesTest(TestCase):
    def test_nucleo_e_matriz_na_importacao_de_disciplinas(self):
        importar("cursos", xlsx([("Curso", "Modalidade", "Turno"), ("Informática", "Integrado", "Integral")]),
                 aplicar=True)
        importar("disciplinas", xlsx([("Disciplina", "C/H Semanal", "Curso", "Matriz", "Núcleo"),
                                      ("Redes", 2, "Informática", 2025, "tecnológico"),
                                      ("Artes", 2, "Informática", 2025, "")]), aplicar=True)
        self.assertEqual(Disciplina.objects.get(nome="Redes").nucleo, Nucleo.TECNOLOGICO)
        self.assertEqual(Disciplina.objects.get(nome="Artes").nucleo, "")
        self.assertTrue(MatrizCurricular.objects.filter(ano=2025).exists())

    def test_graduacao_com_8_periodos(self):
        importar("cursos", xlsx([("Curso", "Modalidade", "Turno"), ("Sistemas", "Graduação", "Noturno")]),
                 aplicar=True)
        from apps.cadastros.models import Curso
        self.assertEqual(Curso.objects.get().quantidade_etapas, 8)
        importar("cursos", xlsx([("Curso", "Modalidade", "Turno"), ("Química", "Graduação", "Noturno")]),
                 aplicar=True, opcoes={"periodos_graduacao": 10})
        self.assertEqual(Curso.objects.get(nome="Química").quantidade_etapas, 10)


class AlocacaoAutomaticaTest(TestCase):
    def test_escolhe_docente_da_area_com_menor_carga(self):
        sem = f.semestre()
        area = f.area()
        t = f.turma(sem, f.curso())
        p1, p2 = f.professor(), f.professor()
        p1.areas.add(area)
        p2.areas.add(area)
        f.atribuir(t, p1, 6, area_=area)
        d = Disciplina.objects.create(curso=t.curso, etapa=1, nome="Sem docente", aulas_semanais=4, area=area)
        a = Atribuicao.objects.create(turma=t, disciplina=d, professor=None)
        resultado = alocar_docentes(sem)
        a.refresh_from_db()
        self.assertEqual(a.professor, p2)
        self.assertEqual(len(resultado.alocadas), 1)

    def test_geracao_ignora_disciplina_sem_docente(self):
        sem = f.semestre()
        t = f.turma(sem, f.curso())
        d = Disciplina.objects.create(curso=t.curso, etapa=1, nome="Órfã", aulas_semanais=2)
        Atribuicao.objects.create(turma=t, disciplina=d, professor=None)
        grade = gerar_e_salvar(sem, "x", tentativas=1, semente=1, alocar_docentes=True)
        self.assertEqual(grade.aulas.count(), 0)
        self.assertIn("Sem docente", grade.log_geracao)


class PremissasTest(TestCase):
    def test_desmarcar_preferencia_permite_turno_nao_escolhido(self):
        sem = f.semestre()
        t = f.turma(sem, f.curso(TurnoCurso.VESPERTINO))
        p = f.professor()
        f.preferencias(p, sem, [(DiaSemana.SEGUNDA, "M")])  # só manhã: curso vespertino não cabe
        f.atribuir(t, p, 2)
        from apps.horarios.services.gerador import GeracaoInviavel

        with self.assertRaises(GeracaoInviavel) as erro:  # não cabe: horário descartado
            gerar_e_salvar(sem, "a", tentativas=1, semente=1)
        self.assertIn("não disponibilizou o turno", str(erro.exception))
        grade = gerar_e_salvar(sem, "b", tentativas=1, semente=1, desativadas=["preferencia"])
        self.assertEqual(grade.aulas.count(), 2)
        self.assertEqual(grade.premissas_desativadas, ["preferencia"])

    def test_atividade_de_laboratorio_bloqueia_o_laboratorio(self):
        sem = f.semestre()
        lab = f.laboratorio()
        t = f.turma(sem, f.curso(TurnoCurso.VESPERTINO))
        f.atribuir(t, f.professor(), 2, lab=lab)
        tarde = HorarioAula.objects.filter(turno="T")
        for dia in DiaSemana:
            at = AtividadeLaboratorio.objects.create(semestre=sem, laboratorio=lab, descricao="Projeto", dia=dia)
            at.horarios.set(tarde)
        from apps.horarios.models import GradeHorario
        from apps.horarios.services.gerador import GeracaoInviavel

        with self.assertRaises(GeracaoInviavel) as erro:  # laboratório indisponível a tarde toda
            gerar_e_salvar(sem, "x", tentativas=1, semente=1)
        self.assertIn("bloqueio", str(erro.exception))
        self.assertFalse(GradeHorario.objects.filter(nome="x").exists())

    def test_regra_por_docente(self):
        sem = f.semestre()
        p = f.professor()
        t = f.turma(sem, f.curso(TurnoCurso.VESPERTINO))
        f.atribuir(t, p, 2)
        regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.PROFESSOR_INDISPONIVEL, semestre=sem,
                                            professor=p, descricao="sem T1")
        regra.horarios.set(HorarioAula.objects.filter(turno="T", ordem=1))
        grade = gerar_e_salvar(sem, "x", tentativas=3, semente=1)
        self.assertFalse(grade.aulas.filter(horario__ordem=1).exists())


class TelasTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.user = get_user_model().objects.create_superuser("admin", password="x")
        diretor = get_user_model().objects.create_user("dir", password="x")
        diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.diretor = diretor
        cls.sem = f.semestre()
        t = f.turma(cls.sem, f.curso())
        lab = f.laboratorio()
        cls.prof = f.professor()
        f.atribuir(t, cls.prof, 2, lab=lab)
        cls.grade = gerar_e_salvar(cls.sem, "v1", tentativas=1, semente=1)
        m = MatrizCurricular.padrao_para(t.curso, 2025)
        m.save()
        cls.matriz = m

    def test_listas_e_formularios_de_todos_os_cadastros(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("cadastros:indice")).status_code, 200)
        for c in CADASTROS:
            self.assertEqual(self.client.get(reverse("cadastros:lista", args=[c.slug])).status_code, 200, c.slug)
            self.assertEqual(self.client.get(reverse("cadastros:novo", args=[c.slug])).status_code, 200, c.slug)
            obj = c.model.objects.first()
            if obj:
                self.assertEqual(self.client.get(reverse("cadastros:editar", args=[c.slug, obj.pk])).status_code,
                                 200, c.slug)

    def test_diretor_acessa_cadastros_e_telas_novas(self):
        self.client.force_login(self.diretor)
        urls = [
            reverse("cadastros:indice"), reverse("cadastros:lista", args=["cursos"]),
            reverse("cadastros:matriz_detalhe", args=[self.matriz.pk]),
            reverse("cadastros:matriz_componentes", args=[self.matriz.pk]),
            reverse("cadastros:atividades_professor", args=[self.prof.pk]),
            reverse("relatorios:laboratorios", args=[self.grade.pk]),
            reverse("relatorios:todos_professores", args=[self.grade.pk]) + "?area=&prof=" + str(self.prof.pk),
            reverse("core:ajuda"), reverse("horarios:gerar"),
            reverse("horarios:detalhe", args=[self.grade.pk]) + "?tipo_aviso=janelas",
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        # A Direção consulta e inclui usuários, mas não edita nem exclui (somente superusuário).
        self.assertEqual(self.client.get(reverse("cadastros:novo", args=["usuarios"])).status_code, 200)  # inclui; não edita

    def test_incluir_curso_pela_tela(self):
        self.client.force_login(self.diretor)
        resp = self.client.post(reverse("cadastros:novo", args=["cursos"]), {
            "nome": "Novo", "sigla": "NV", "nivel": "GR", "turno": "NOT", "tipo_etapa": "PER",
            "quantidade_etapas": 8, "ativo": "on"})
        self.assertEqual(resp.status_code, 302)

    def test_atividades_de_ensino_sem_limite_de_quantidade_e_teto_de_4h_na_carga(self):
        self.client.force_login(self.diretor)
        url = reverse("cadastros:atividades_professor", args=[self.prof.pk])
        dados = {"form-TOTAL_FORMS": 6, "form-INITIAL_FORMS": 0,
                 "form-0-tipo": "NDE", "form-0-detalhamento": ""}
        for i in range(1, 6):
            dados[f"form-{i}-tipo"] = "EST"
            dados[f"form-{i}-detalhamento"] = f"Aluno {i}"
        del dados["form-3-tipo"], dados["form-3-detalhamento"]  # linha removida na tela
        self.assertEqual(self.client.post(url, dados).status_code, 302)
        self.assertEqual(AtividadeEnsino.objects.count(), 5)
        self.assertTrue(all(a.horas == 1 for a in AtividadeEnsino.objects.all()))
        self.assertEqual(self.prof.horas_atividades_ensino(self.sem), 4)

    def test_download_da_grade(self):
        self.client.force_login(self.diretor)
        resp = self.client.get(reverse("horarios:baixar", args=[self.grade.pk]))
        self.assertEqual(resp.status_code, 200)
        wb = load_workbook(BytesIO(resp.content))
        self.assertIn("Aulas", wb.sheetnames)
        self.assertTrue(exportar_grade(self.grade))

    def test_regra_docente_pela_tela_de_geracao(self):
        self.client.force_login(self.diretor)
        m1 = HorarioAula.objects.get(turno="M", ordem=1)
        resp = self.client.post(reverse("horarios:regra_docente_nova"),
                                {"professor": self.prof.pk, "dia": "", "horarios": [m1.pk]})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(RegraExcecao.objects.filter(professor=self.prof, horarios=m1).exists())

    def test_gerar_com_premissas_pela_tela(self):
        self.client.force_login(self.diretor)
        resp = self.client.post(reverse("horarios:gerar"), {
            "nome": "v2", "tentativas": 1, "premissas": ["almoco_turma", "preferencia"]})
        self.assertEqual(resp.status_code, 302)
        from apps.horarios.models import GradeHorario
        g = GradeHorario.objects.get(nome="v2")
        self.assertIn("janelas", g.premissas_desativadas)
        self.assertNotIn("preferencia", g.premissas_desativadas)


class PreferenciasTurnoTelaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir2", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.sem = f.semestre()
        cls.prof = f.professor()

    def test_lanca_visualiza_e_exclui(self):
        from apps.cadastros.models import PreferenciaTurno

        self.client.force_login(self.diretor)
        url = reverse("cadastros:lista", args=["preferencias-turno"])
        turnos = [f"{d}-{t}" for d in range(5) for t in ("M", "T")]
        resp = self.client.post(url, {"semestre": self.sem.pk, "professor": self.prof.pk, "turnos": turnos})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(PreferenciaTurno.objects.filter(professor=self.prof, semestre=self.sem).count(), 10)
        pagina = self.client.get(url, {"semestre": self.sem.pk}).content.decode()
        self.assertIn(f'id="docente-{self.prof.pk}"', pagina)
        # Abaixo do mínimo: não salva e mostra o erro.
        resp = self.client.post(url, {"semestre": self.sem.pk, "professor": self.prof.pk, "turnos": turnos[:3]})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(PreferenciaTurno.objects.filter(professor=self.prof).count(), 10)
        self.client.post(url, {"semestre": self.sem.pk, "professor": self.prof.pk, "acao": "excluir"})
        self.assertFalse(PreferenciaTurno.objects.filter(professor=self.prof).exists())


class AtribuicaoFormTest(TestCase):
    def test_opcoes_levam_curso_etapa_e_turmas_ja_atribuidas(self):
        from apps.cadastros.crud import AtribuicaoForm

        sem = f.semestre()
        t = f.turma(sem, f.curso())
        a = f.atribuir(t, f.professor(), 2)
        html = str(AtribuicaoForm()["disciplina"])
        self.assertIn(f'data-chave="{t.curso_id}-{t.etapa}"', html)
        self.assertIn(f'data-turmas="{t.pk}"', html)
        self.assertIn(f'data-chave="{t.curso_id}-{t.etapa}"', str(AtribuicaoForm()["turma"]))
        # Ao editar, a própria atribuição não conta como "já atribuída".
        self.assertNotIn(f'data-turmas="{t.pk}"', str(AtribuicaoForm(instance=a)["disciplina"]))


class ExcecaoDistribuicaoTelaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir3", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.sem = f.semestre()
        t = f.turma(cls.sem, f.curso())
        cls.a4 = f.atribuir(t, f.professor(), 4)
        cls.a2 = f.atribuir(t, f.professor(), 2)

    def test_incluir_listar_e_excluir(self):
        from apps.horarios.models import RegraExcecao

        self.client.force_login(self.diretor)
        pagina = self.client.get(reverse("horarios:gerar")).content.decode()
        i = pagina.index('name="atribuicao"')
        combo = pagina[i:pagina.index("</select>", i)]
        self.assertIn(f'value="{self.a4.pk}"', combo)
        self.assertNotIn(f'value="{self.a2.pk}"', combo)  # só disciplinas de 4 tempos ou mais
        resp = self.client.post(reverse("horarios:excecao_distribuicao_nova"), {"atribuicao": self.a4.pk})
        self.assertEqual(resp.status_code, 302)
        regra = RegraExcecao.objects.get(tipo=RegraExcecao.Tipo.AULAS_JUNTAS)
        self.assertEqual(regra.atribuicao, self.a4)
        pagina = self.client.get(reverse("horarios:gerar")).content.decode()
        self.assertIn("Ver exceções cadastradas (1)", pagina)
        self.client.post(reverse("horarios:excecao_distribuicao_excluir", args=[regra.pk]))
        self.assertFalse(RegraExcecao.objects.filter(pk=regra.pk).exists())


class ExcecaoNoturnoTelaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.cadastros.choices import TurnoCurso

        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir4", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.sem = f.semestre()
        cls.t = f.turma(cls.sem, f.curso(TurnoCurso.NOTURNO))
        cls.a = f.atribuir(cls.t, f.professor(), 4)
        cls.outro = f.atribuir(f.turma(cls.sem, f.curso(TurnoCurso.NOTURNO)), f.professor(), 4)

    def test_incluir_com_motivo_listar_e_excluir(self):
        from apps.horarios.models import RegraExcecao

        self.client.force_login(self.diretor)
        url = reverse("horarios:excecao_noturno_nova")
        curso = self.t.curso
        self.client.post(url, {"curso": curso.pk, "disciplina": self.a.disciplina_id})  # sem motivo
        self.assertFalse(RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO).exists())
        self.client.post(url, {"curso": curso.pk, "disciplina": self.outro.disciplina_id, "descricao": "x"})
        self.assertFalse(RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO).exists())  # disciplina de outro curso
        self.client.post(url, {"curso": curso.pk, "disciplina": self.a.disciplina_id, "descricao": "Estágio"})
        self.client.post(url, {"curso": curso.pk, "disciplina": "", "descricao": "Curso modular"})
        regras = RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO)
        self.assertEqual(regras.count(), 2)
        pagina = self.client.get(reverse("horarios:gerar")).content.decode()
        self.assertIn('id="excecoes-noturno"', pagina)
        self.assertIn("Curso modular", pagina)
        self.assertIn("Ver exceções cadastradas (2)", pagina)
        for r in regras:
            self.client.post(reverse("horarios:excecao_noturno_excluir", args=[r.pk]))
        self.assertFalse(RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO).exists())


class ExcluirHorarioNaListaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.horarios.models import GradeHorario

        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir5", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        sem = f.semestre()
        cls.rascunho = GradeHorario.objects.create(semestre=sem, nome="rascunho")
        cls.publicada = GradeHorario.objects.create(semestre=sem, nome="oficial",
                                                    status=GradeHorario.Status.PUBLICADO)

    def test_botao_excluir_so_nos_rascunhos(self):
        from apps.horarios.models import GradeHorario

        self.client.force_login(self.diretor)
        pagina = self.client.get(reverse("horarios:lista")).content.decode()
        self.assertIn(reverse("horarios:excluir", args=[self.rascunho.pk]), pagina)
        self.assertNotIn(reverse("horarios:excluir", args=[self.publicada.pk]), pagina)
        resp = self.client.post(reverse("horarios:excluir", args=[self.rascunho.pk]))
        self.assertRedirects(resp, reverse("horarios:lista"))
        self.assertFalse(GradeHorario.objects.filter(pk=self.rascunho.pk).exists())


class CopiarParaManualTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir6", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.sem = f.semestre()
        c = f.curso()
        cls.t1, cls.t2 = f.turma(cls.sem, c), f.turma(cls.sem, c)
        lab = f.laboratorio()
        for t in (cls.t1, cls.t2):
            for aulas in (4, 2):
                p = f.professor()
                f.preferencias(p, cls.sem, f.TODOS_MANHA_TARDE)
                f.atribuir(t, p, aulas, lab=lab if aulas == 2 else None)
        cls.grade = gerar_e_salvar(cls.sem, "gerado", tentativas=3, semente=1)

    def test_copia_todas_as_turmas_e_abre_o_manual(self):
        from apps.horarios.models import GradeManual

        self.client.force_login(self.diretor)
        pagina = self.client.get(reverse("horarios:detalhe", args=[self.grade.pk])).content.decode()
        self.assertIn(reverse("horarios:copiar_manual", args=[self.grade.pk]), pagina)
        resp = self.client.post(reverse("horarios:copiar_manual", args=[self.grade.pk]),
                                {"nome": "Ajuste", "turmas": [self.t1.pk, self.t2.pk]})
        manual = GradeManual.objects.get(nome="Ajuste")
        self.assertRedirects(resp, reverse("horarios:manual_editar", args=[manual.pk]))
        origem = {(a.atribuicao_id, a.dia, a.horario_id, a.laboratorio_id is not None) for a in self.grade.aulas.all()}
        copia = {(a.atribuicao_id, a.dia, a.horario_id, a.usa_laboratorio) for a in manual.aulas.all()}
        self.assertEqual(origem, copia)
        self.assertEqual(self.grade.aulas.count(), 12)  # o original não muda

    def test_so_turmas_marcadas_e_nome_repetido(self):
        from apps.horarios.models import GradeManual

        self.client.force_login(self.diretor)
        url = reverse("horarios:copiar_manual", args=[self.grade.pk])
        self.client.post(url, {"nome": "Só T1", "turmas": [self.t1.pk]})
        manual = GradeManual.objects.get(nome="Só T1")
        self.assertEqual(set(manual.aulas.values_list("turma", flat=True)), {self.t1.pk})
        resp = self.client.post(url, {"nome": "Só T1", "turmas": [self.t2.pk]})
        self.assertContains(resp, "Já existe um horário manual com este nome")
        self.assertEqual(GradeManual.objects.filter(nome="Só T1").count(), 1)


class BloqueioPorCursoTelaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir4", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.c1, cls.c2 = f.curso(), f.curso()

    def test_incluir_bloqueio_por_curso(self):
        self.client.force_login(self.diretor)
        url = reverse("cadastros:novo", args=["regras-excecao"])
        self.assertContains(self.client.get(url), "Reserva de horário para cursos/turmas")
        tempos = list(HorarioAula.objects.filter(turno="T", ordem__in=[5, 6]).values_list("pk", flat=True))
        dados = {"tipo": RegraExcecao.Tipo.BLOQUEIO_CURSO, "descricao": "Clube de Leitura",
                 "dia": DiaSemana.QUINTA, "horarios": tempos, "ativa": "on"}
        resp = self.client.post(url, dados)
        self.assertContains(resp, "Escolha pelo menos um curso.")
        resp = self.client.post(url, {**dados, "cursos": [self.c1.pk, self.c2.pk], "professor": f.professor().pk})
        self.assertEqual(resp.status_code, 302)
        regra = RegraExcecao.objects.get(tipo=RegraExcecao.Tipo.BLOQUEIO_CURSO)
        self.assertCountEqual(regra.cursos.all(), [self.c1, self.c2])
        self.assertCountEqual(regra.horarios.values_list("pk", flat=True), tempos)
        self.assertEqual(regra.dia, DiaSemana.QUINTA)
        self.assertIsNone(regra.professor)  # campo de outro tipo é descartado

    def test_turmas_especificas_exigem_semestre_e_sao_do_curso(self):
        self.client.force_login(self.diretor)
        url = reverse("cadastros:novo", args=["regras-excecao"])
        sem = f.semestre()
        t1, t1b, t2 = f.turma(sem, self.c1), f.turma(sem, self.c1), f.turma(sem, self.c2)
        self.assertContains(self.client.get(url), f'data-curso="{self.c1.pk}" data-semestre="{sem.pk}"')
        dados = {"tipo": RegraExcecao.Tipo.BLOQUEIO_CURSO, "descricao": "Olimpíada", "cursos": [self.c1.pk],
                 "turmas": [t1.pk, t2.pk], "ativa": "on"}
        self.assertContains(self.client.post(url, dados), "informe o semestre")
        resp = self.client.post(url, {**dados, "semestre": sem.pk})
        self.assertEqual(resp.status_code, 302)
        regra = RegraExcecao.objects.get(descricao="Olimpíada")
        self.assertEqual(list(regra.turmas.all()), [t1])  # t2 é de curso não marcado
        self.assertTrue(regra.atinge_turma(t1.id, self.c1.id))
        self.assertFalse(regra.atinge_turma(t1b.id, self.c1.id))

    def test_todas_as_turmas_marcadas_vale_o_curso_inteiro_e_nenhuma_e_erro(self):
        self.client.force_login(self.diretor)
        url = reverse("cadastros:novo", args=["regras-excecao"])
        sem = f.semestre()
        t1, t2 = f.turma(sem, self.c1), f.turma(sem, self.c1)
        dados = {"tipo": RegraExcecao.Tipo.BLOQUEIO_CURSO, "descricao": "Clube", "cursos": [self.c1.pk],
                 "semestre": sem.pk, "ativa": "on"}
        self.assertContains(self.client.post(url, dados), f"Nenhuma turma de {self.c1.sigla} marcada")
        resp = self.client.post(url, {**dados, "turmas": [t1.pk, t2.pk]})
        self.assertEqual(resp.status_code, 302)
        regra = RegraExcecao.objects.get(descricao="Clube")
        self.assertFalse(regra.turmas.exists())  # todas marcadas = curso inteiro (vale p/ turmas futuras)
        self.assertTrue(regra.atinge_turma(t2.id, self.c1.id))
