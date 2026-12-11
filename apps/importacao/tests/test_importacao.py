from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from apps.cadastros.models import Atribuicao, Curso, Disciplina, Laboratorio, PreferenciaTurno, Professor, SemestreLetivo, Turma
from apps.contas.grupos import DIRECAO
from apps.importacao.models import ImportacaoRealizada
from apps.importacao.servico import importar

CHECK = "✓"


def xlsx(linhas, aba="Plan1"):
    wb = Workbook()
    ws = wb.active
    ws.title = aba
    for linha in linhas:
        ws.append(linha)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


CURSOS = xlsx([
    ("Curso", "Modalidade", "Turno"),
    ("Informática", "Integrado ", "Integral"),
    ("Eletrotécnica", "Integrado", "Integral"),
    ("Eletrotécnica", "Concomitante", "Noturno"),
])
DISCIPLINAS = xlsx([
    ("Disciplina", "C/H Semanal", "Curso", "Matriz"),
    ("Banco de Dados", 2, "Informática", 2025),
    ("Programação  para Dispositivos Móveis A", 3, "informatica", 2025),
    ("Programação para Dispositivos Móveis B", 3, "Informática", 2025),
])
ALOCACAO = xlsx([
    ("Turma", "Semestre", "Ano", "Disciplina", "Docente"),
    ("Info1A", "1º", 2027, "Banco de Dados", "Ana Lima"),
    ("info 1a", "1º", 2027, "Programação para Dispositivos Móveis A", "Bia Souza"),
    ("INFO1A", "1º", 2027, "Programação para Dispositivos Móveis B", "bia souza"),
    ("INFO1A", "1º", 2027, "Disciplina Inexistente", "Ana Lima"),
])


class ImportacaoTest(TestCase):
    def aplicar(self, chave, conteudo, semestre=None):
        return importar(chave, conteudo, semestre=semestre, aplicar=True)

    def test_previa_nao_grava(self):
        rel = importar("cursos", CURSOS, aplicar=False)
        self.assertEqual(rel.criados["cursos"], 3)
        self.assertFalse(Curso.objects.exists())

    def test_fluxo_cursos_disciplinas_alocacao(self):
        self.aplicar("cursos", CURSOS)
        rel = self.aplicar("disciplinas", DISCIPLINAS)
        self.assertEqual(rel.erros, [])
        self.assertEqual(Disciplina.objects.count(), 3)
        self.assertTrue(Disciplina.objects.filter(nome="Programação para Dispositivos Móveis A").exists())

        rel = self.aplicar("alocacao", ALOCACAO)
        self.assertEqual(Turma.objects.count(), 1)  # Info1A, info 1a e INFO1A são a mesma turma
        turma = Turma.objects.get()
        self.assertEqual((turma.codigo, turma.etapa, turma.identificador), ("INFO1A", 1, "A"))
        self.assertEqual(turma.semestre, SemestreLetivo.objects.get(ano=2027, semestre=1))
        self.assertEqual(Atribuicao.objects.count(), 3)
        self.assertEqual(Professor.objects.count(), 2)  # 'Bia Souza' e 'bia souza' são a mesma pessoa
        self.assertEqual([m.linha for m in rel.erros], [5])
        self.assertEqual(Curso.objects.get(prefixo_turma="INFO").nome, "Informática")
        self.assertEqual(Disciplina.objects.get(nome="Banco de Dados").etapa, 1)

        lab = Laboratorio.objects.create(sigla="B23", nome="Lab")
        planilha_lab = xlsx([
            ("Laboratório", "Curso", "Disciplina ", "Turma "),
            ("b23", "INFORMÁTICA", "PROGRAMAÇÃO DISPOSITIVOS MÓVEIS", "INFO1A"),
            ("B23", "INFORMÁTICA", "BANCO DE DADOS", "ELETRO1"),
        ])
        rel = self.aplicar("laboratorios_turma", planilha_lab, semestre=turma.semestre)
        self.assertEqual(Atribuicao.objects.filter(laboratorio=lab).count(), 2)  # Móveis A e B
        self.assertEqual(len(rel.avisos), 1)
        self.assertIn("mais de um curso", rel.erros[0].texto)  # ELETRO: integrado ou concomitante?

    def test_preferencias(self):
        sem = SemestreLetivo.objects.create(ano=2027, semestre=1)
        cab = ("Docente", "Área", "Perfil", "Total de turnos", "Seg Manhã", "Seg Tarde", "Ter Noite",
               "Servidor estudante?")
        planilha = xlsx([cab, ("Ana Lima", "Matemática", "COORDENAÇÃO DIVERSA", "=COUNTIF(E2:G2)",
                               CHECK, CHECK, None, "Sim")])
        rel = self.aplicar("preferencias", planilha, semestre=sem)
        prof = Professor.objects.get()
        self.assertEqual(PreferenciaTurno.objects.filter(professor=prof).count(), 2)
        self.assertEqual(prof.perfil.nome, "COORDENAÇÃO - OUTRAS")
        self.assertTrue(prof.servidor_estudante)
        self.assertTrue(any("mínimo 9" in m.texto for m in rel.avisos))

    def test_colunas_faltando(self):
        rel = importar("disciplinas", xlsx([("Nome", "Outra")]), aplicar=True)
        self.assertIn("Colunas obrigatórias não encontradas", rel.erros[0].texto)


class ImportacaoViewTest(TestCase):
    def setUp(self):
        from io import StringIO
        call_command("configurar_grupos", stdout=StringIO())
        User = get_user_model()
        self.diretor = User.objects.create_user("dir", password="x")
        self.diretor.groups.add(Group.objects.get(name=DIRECAO))
        self.outro = User.objects.create_user("outro", password="x")

    def test_somente_direcao(self):
        self.client.force_login(self.outro)
        self.assertEqual(self.client.get(reverse("importacao:importar")).status_code, 403)

    def test_previa_e_confirmacao(self):
        self.client.force_login(self.diretor)
        url = reverse("importacao:importar")
        arquivo = SimpleUploadedFile("cursos.xlsx", CURSOS)
        resp = self.client.post(url, {"tipo": "cursos", "arquivo": arquivo})
        self.assertContains(resp, "Prévia")
        self.assertFalse(Curso.objects.exists())
        resp = self.client.post(url, {"confirmar": "1"}, follow=True)
        self.assertRedirects(resp, url)
        self.assertContains(resp, "Importação concluída")
        self.assertNotContains(resp, "criados")
        # O card "Últimas importações" registra o arquivo confirmado.
        self.assertContains(resp, "Últimas importações")
        self.assertContains(resp, "cursos.xlsx")
        self.assertEqual(ImportacaoRealizada.objects.get().tipo, "cursos")
        self.assertEqual(Curso.objects.count(), 3)

    def test_rejeita_arquivo_que_nao_e_xlsx(self):
        self.client.force_login(self.diretor)
        arquivo = SimpleUploadedFile("dados.csv", b"a,b")
        resp = self.client.post(reverse("importacao:importar"), {"tipo": "cursos", "arquivo": arquivo})
        self.assertContains(resp, "Envie um arquivo .xlsx")
