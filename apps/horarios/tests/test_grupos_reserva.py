"""Reserva de horário com grupos e docentes (ex.: Inglês Nível 1 – Grupo A e Grupo B no mesmo horário)."""
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.cadastros.choices import DiaSemana, TurnoCurso
from apps.horarios.models import GradeManual, GrupoReserva, HorarioAula, RegraExcecao, horas_reservas_por_professor
from apps.horarios.services.contexto import carregar_contexto
from apps.horarios.services.exportacao import exportar_grade
from apps.horarios.services.gerador import gerar_e_salvar
from apps.horarios.services.manual import colocar
from apps.horarios.services.validador import validar_cadastros
from apps.relatorios.services import grade_da_turma, grade_do_professor

from . import fabrica as f


def h(chave):
    return HorarioAula.objects.get(turno=chave[0], ordem=int(chave[1:]))


class GruposDaReservaTest(TestCase):
    def setUp(self):
        self.sem = f.semestre()
        self.curso = f.curso(TurnoCurso.INTEGRAL)
        self.t2a, self.t2b = f.turma(self.sem, self.curso), f.turma(self.sem, self.curso)
        self.ana, self.rui = f.professor(), f.professor()
        for p in (self.ana, self.rui):
            f.preferencias(p, self.sem, f.TODOS_MANHA_TARDE)
        self.disc_ana = f.atribuir(self.t2a, self.ana, 2)
        f.atribuir(self.t2b, f.professor(), 2)
        self.regra = RegraExcecao.objects.create(tipo=RegraExcecao.Tipo.BLOQUEIO_CURSO, semestre=self.sem,
                                                 dia=DiaSemana.SEGUNDA, descricao="Inglês Nível 1")
        self.regra.cursos.set([self.curso])
        self.regra.horarios.set([h("M1"), h("M2")])
        GrupoReserva.objects.create(regra=self.regra, nome="Grupo A", professor=self.ana, ordem=0)
        GrupoReserva.objects.create(regra=self.regra, nome="Grupo B", professor=self.rui, ordem=1)
        self.posicoes = {(DiaSemana.SEGUNDA, h("M1").id), (DiaSemana.SEGUNDA, h("M2").id)}

    def test_docentes_ocupados_e_turmas_travadas_no_gerador(self):
        ctx = carregar_contexto(self.sem)
        self.assertEqual(set(ctx.reserva_professor[self.ana.id]), self.posicoes)
        self.assertTrue(self.posicoes <= ctx.bloqueio_turma[self.t2a.id])
        grade = gerar_e_salvar(self.sem, "g", tentativas=1, semente=1)
        ocupadas = set(grade.aulas.filter(professor=self.ana).values_list("dia", "horario_id"))
        self.assertFalse(ocupadas & self.posicoes)

    def test_carga_horaria_conta_os_tempos_do_grupo(self):
        self.assertEqual(horas_reservas_por_professor(self.sem), {self.ana.id: 2, self.rui.id: 2})
        self.assertEqual(self.ana.carga_total(self.sem), 2 + 2)  # 2 aulas + 2 da reserva
        self.assertEqual(self.rui.carga_total(self.sem), 2)
        textos = [v.mensagem for v in validar_cadastros(carregar_contexto(self.sem))]
        self.assertTrue(any(self.rui.nome in t and "reservas de horário 2" in t for t in textos), textos)

    def test_horario_manual_impede_o_docente_do_grupo(self):
        gm = GradeManual.objects.create(semestre=self.sem, nome="m")
        outra_turma = f.turma(self.sem, f.curso(TurnoCurso.INTEGRAL))
        atr = f.atribuir(outra_turma, self.ana, 2)
        r = colocar(gm, atr, DiaSemana.SEGUNDA, h("M1"))
        self.assertIn("Inglês Nível 1 – Grupo A", r.erro)
        self.assertFalse(colocar(gm, atr, DiaSemana.TERCA, h("M1")).erro)

    def test_relatorios_e_planilha(self):
        grade = gerar_e_salvar(self.sem, "g", tentativas=1, semente=1)
        quadro = grade_da_turma(grade, self.t2a)
        motivos = {c["bloqueio"] for linha in quadro["linhas"] for c in linha["celulas"] if c["bloqueio"]}
        self.assertIn(f"Inglês Nível 1 (Grupo A: {self.ana.nome} · Grupo B: {self.rui.nome})", motivos)
        q = grade_do_professor(grade, self.rui)  # só tem a reserva
        extras = [e["descricao"] for linha in q["linhas"] for c in linha["celulas"] for e in c["extras"]]
        self.assertEqual(extras, ["Inglês Nível 1 – Grupo B"] * 2)
        self.assertEqual(q["total_atividades"], 2)
        wb = load_workbook(BytesIO(exportar_grade(grade)))
        textos = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value)
        self.assertIn("[Reserva] Inglês Nível 1 – Grupo B", textos)


class GruposDaReservaTelaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.contas.grupos import DIRECAO

        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir-grupos", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))

    def test_salvar_grupos_pela_tela(self):
        self.client.force_login(self.diretor)
        url = reverse("cadastros:novo", args=["regras-excecao"])
        self.assertContains(self.client.get(url), "Grupos e docentes")
        curso, ana, rui = f.curso(), f.professor(), f.professor()
        dados = {"tipo": RegraExcecao.Tipo.BLOQUEIO_CURSO, "descricao": "Inglês Nível 1", "cursos": [curso.pk],
                 "dia": DiaSemana.SEGUNDA, "ativa": "on",
                 "grupo_nome": ["Grupo A", "Grupo B"], "grupo_professor": [ana.pk, ana.pk]}
        resp = self.client.post(url, dados)
        self.assertContains(resp, "escolha os horários da reserva")
        self.assertContains(resp, "O mesmo docente está em dois grupos")
        dados.update(horarios=[h("M1").pk, h("M2").pk], grupo_professor=[ana.pk, rui.pk])
        self.assertEqual(self.client.post(url, dados).status_code, 302)
        regra = RegraExcecao.objects.get(descricao="Inglês Nível 1")
        self.assertEqual([(g.nome, g.professor) for g in regra.grupos.all()], [("Grupo A", ana), ("Grupo B", rui)])
        # Editar: as linhas voltam preenchidas; trocar o tipo apaga os grupos.
        editar = reverse("cadastros:editar", args=["regras-excecao", regra.pk])
        self.assertContains(self.client.get(editar), 'value="Grupo B"')
        resp = self.client.post(editar, {**dados, "tipo": RegraExcecao.Tipo.BLOQUEIO_GERAL})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(regra.grupos.exists())
