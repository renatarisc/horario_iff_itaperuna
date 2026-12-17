from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.contas.grupos import DIRECAO, PROFESSOR
from apps.horarios.services.exportacao import exportar_grade
from apps.horarios.services.gerador import gerar_e_salvar
from apps.horarios.tests import fabrica as f
from apps.relatorios.models import ConfiguracaoRelatorio

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


class CabecalhoRodapeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        U = get_user_model()
        cls.diretor = U.objects.create_user("dir-cab", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.professor = U.objects.create_user("prof-cab", password="x")
        cls.professor.groups.add(Group.objects.get(name=PROFESSOR))
        sem = f.semestre()
        cls.t = f.turma(sem, f.curso())
        p = f.professor()
        f.preferencias(p, sem, f.TODOS_MANHA_TARDE)
        f.atribuir(cls.t, p, 2)
        cls.grade = gerar_e_salvar(sem, "g", tentativas=1, semente=1)

    def _salvar(self, **dados):
        base = {"nome_instituicao": "IFF – Campus Itaperuna", "local_nome": "CAB", "local_logo": "CAB",
                "exibir_data_hora": "on", "local_data_hora": "ROD"}
        base.update(dados)
        return self.client.post(reverse("cadastros:cabecalho_rodape"), {k: v for k, v in base.items() if v is not None})

    def test_configura_e_aparece_no_relatorio_sem_endereco(self):
        self.client.force_login(self.diretor)
        indice = self.client.get(reverse("cadastros:indice")).content.decode()
        self.assertIn(reverse("cadastros:cabecalho_rodape"), indice)
        resp = self._salvar(arquivo_logo=SimpleUploadedFile("logo.png", PNG, "image/png"))
        self.assertRedirects(resp, reverse("cadastros:cabecalho_rodape"))
        config = ConfiguracaoRelatorio.atual()
        self.assertEqual(config.logo_tipo, "image/png")
        pagina = self.client.get(reverse("relatorios:turma", args=[self.grade.pk, self.t.pk])).content.decode()
        topo = pagina[pagina.index("impressao-fixa-topo"):pagina.index("impressao-fixa-base")]
        base = pagina[pagina.index("impressao-fixa-base"):]
        base = base[:base.index("</main>")]
        self.assertIn("IFF – Campus Itaperuna", topo)
        self.assertIn("data:image/png;base64,", topo)
        self.assertNotIn("Gerado em", topo)
        self.assertIn("Gerado em", base)
        self.assertNotIn("http", topo + base)  # nunca o endereço do sistema
        self.assertNotIn("impressao-fixa", self.client.get(reverse("horarios:lista")).content.decode())

    def test_sem_data_hora_e_remover_logo(self):
        self.client.force_login(self.diretor)
        self._salvar(arquivo_logo=SimpleUploadedFile("logo.png", PNG, "image/png"))
        self._salvar(exibir_data_hora=None, local_data_hora=None, remover_logo="on", local_nome="ROD")
        config = ConfiguracaoRelatorio.atual()
        self.assertFalse(config.logo)
        self.assertEqual(config.cabecalho, {"nome": "", "logo": "", "data_hora": False, "creditos": ""})
        self.assertEqual(config.rodape["nome"], "IFF – Campus Itaperuna")
        self.assertFalse(config.rodape["data_hora"])

    def test_logo_invalida_e_permissao(self):
        self.client.force_login(self.diretor)
        resp = self._salvar(arquivo_logo=SimpleUploadedFile("x.png", b"<script>alert(1)</script>", "image/png"))
        self.assertContains(resp, "Formato não reconhecido")
        self.client.force_login(self.professor)
        self.assertEqual(self.client.get(reverse("cadastros:cabecalho_rodape")).status_code, 403)

    def test_planilha_recebe_nome_e_data(self):
        config = ConfiguracaoRelatorio.atual()
        config.nome_instituicao, config.local_nome = "IFF & Cia", "AMB"
        config.save()
        wb = load_workbook(BytesIO(exportar_grade(self.grade)))
        ws = wb.worksheets[0]
        self.assertEqual(ws.oddHeader.center.text, "IFF && Cia")
        self.assertEqual(ws.oddFooter.center.text, "IFF && Cia")
        self.assertTrue(ws.oddFooter.right.text.startswith("Gerado em"))
        self.assertFalse(ws.oddHeader.right.text)

    def test_creditos_no_lado_escolhido_e_sem_cadeado_na_impressao(self):
        self.client.force_login(self.diretor)
        self._salvar(exibir_creditos="on", local_creditos="CAB", lado_creditos="ESQ")
        config = ConfiguracaoRelatorio.atual()
        self.assertEqual(config.cabecalho["creditos"], "ESQ")
        self.assertEqual(config.rodape["creditos"], "")
        pagina = self.client.get(reverse("relatorios:turma", args=[self.grade.pk, self.t.pk])).content.decode()
        topo = pagina[pagina.index("impressao-fixa-topo"):pagina.index("impressao-fixa-base")]
        self.assertLess(topo.index("Teacher Clock"), topo.index("IFF – Campus Itaperuna"))  # à esquerda
        wb = load_workbook(BytesIO(exportar_grade(self.grade)))
        self.assertEqual(wb.worksheets[0].oddHeader.left.text, "Teacher Clock")
        self._salvar(exibir_creditos="on", local_creditos="ROD", lado_creditos="DIR")
        rodape = load_workbook(BytesIO(exportar_grade(self.grade))).worksheets[0].oddFooter.right.text
        self.assertTrue(rodape.startswith("Gerado em") and rodape.endswith("· Teacher Clock"))
        css = open("static/css/app.css", encoding="utf-8").read()
        self.assertRegex(css, r"@media print \{[^}]*\.aula\.fixada strong::after \{ content: none")


class SalaDaTurmaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir-sala", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        sem = f.semestre()
        c = f.curso()
        cls.com_sala, cls.sem_sala = f.turma(sem, c), f.turma(sem, c)
        cls.com_sala.sala = "B10"
        cls.com_sala.save()
        for t in (cls.com_sala, cls.sem_sala):
            p = f.professor()
            f.preferencias(p, sem, f.TODOS_MANHA_TARDE)
            f.atribuir(t, p, 2)
        cls.grade = gerar_e_salvar(sem, "g", tentativas=1, semente=1)

    def test_sala_no_topo_do_horario_da_turma_e_na_planilha(self):
        self.client.force_login(self.diretor)
        url = reverse("relatorios:turma", args=[self.grade.pk, self.com_sala.pk])
        self.assertContains(self.client.get(url), 'Sala: <strong>B10</strong>', html=False)
        url = reverse("relatorios:turma", args=[self.grade.pk, self.sem_sala.pk])
        self.assertNotContains(self.client.get(url), "quadro-sala")
        curso = self.client.get(reverse("relatorios:curso", args=[self.grade.pk, self.com_sala.curso_id]))
        self.assertContains(curso, "Sala: <strong>B10</strong>", count=1)
        wb = load_workbook(BytesIO(exportar_grade(self.grade)))
        titulos = [ws["A1"].value for ws in wb.worksheets]
        self.assertTrue(any(t and t.endswith("· Sala: B10") for t in titulos))

    def test_campo_no_cadastro_de_turmas(self):
        self.client.force_login(self.diretor)
        form = self.client.get(reverse("cadastros:editar", args=["turmas", self.sem_sala.pk])).content.decode()
        self.assertIn('name="sala"', form)


class LocalNoHorarioDoDocenteTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir-local", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        sem = f.semestre()
        t = f.turma(sem, f.curso())
        t.sala = "B11"
        t.save()
        cls.prof = f.professor()
        f.preferencias(cls.prof, sem, f.TODOS_MANHA_TARDE)
        cls.lab = f.laboratorio()
        f.atribuir(t, cls.prof, 2, lab=cls.lab)  # no laboratório
        f.atribuir(t, cls.prof, 2)                # na sala da turma
        cls.grade = gerar_e_salvar(sem, "g", tentativas=1, semente=1)

    def test_mostra_laboratorio_ou_sala(self):
        self.client.force_login(self.diretor)
        pagina = self.client.get(reverse("relatorios:professor", args=[self.grade.pk, self.prof.pk])).content.decode()
        self.assertEqual(pagina.count(f"Lab. {self.lab.sigla}"), 2)
        self.assertEqual(pagina.count("Sala B11"), 4)  # nas aulas do laboratório aparecem os dois
        self.assertEqual(pagina.count("Sala B11 · <b"), 2)
        ws = load_workbook(BytesIO(exportar_grade(self.grade)))["Docentes"]
        textos = [c.value for linha in ws.iter_rows() for c in linha if isinstance(c.value, str)]
        self.assertTrue(any(t.endswith("Sala B11") for t in textos))
        self.assertTrue(any(t.endswith(f"Sala B11 · Lab. {self.lab.sigla}") for t in textos))
