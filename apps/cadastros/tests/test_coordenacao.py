"""A Coordenação só vê e altera turmas, disciplinas, matrizes e atribuições dos cursos que coordena."""
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.cadastros.models import Atribuicao, MatrizCurricular, Turma
from apps.contas.grupos import COORDENACAO, DIRECAO
from apps.horarios.tests import fabrica as f


class CoordenacaoPorCursoTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.sem = f.semestre()
        cls.meu, cls.outro = f.curso(), f.curso()
        cls.minha_turma, cls.outra_turma = f.turma(cls.sem, cls.meu), f.turma(cls.sem, cls.outro)
        prof = f.professor()
        cls.minha_atrib = f.atribuir(cls.minha_turma, prof, 2)
        cls.outra_atrib = f.atribuir(cls.outra_turma, prof, 2)
        cls.outra_matriz = MatrizCurricular.objects.create(
            curso=cls.outro, ano=2024, forma_oferta="INT", regime="ANO", quantidade_series=3)
        User = get_user_model()
        cls.coord = User.objects.create_user("coord", password="x")
        cls.coord.groups.add(Group.objects.get(name=COORDENACAO))
        cls.coord.cursos_coordenados.add(cls.meu)
        cls.diretor = User.objects.create_user("dir", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))

    def _ids(self, slug):
        resp = self.client.get(reverse("cadastros:lista", args=[slug]))
        return {o.pk for o, _ in resp.context["linhas"]}

    def test_listas_mostram_so_os_cursos_do_coordenador(self):
        self.client.force_login(self.coord)
        self.assertEqual(self._ids("turmas"), {self.minha_turma.pk})
        self.assertEqual(self._ids("atribuicoes"), {self.minha_atrib.pk})
        self.assertEqual(self._ids("disciplinas"), {self.minha_atrib.disciplina_id})
        self.assertEqual(self._ids("matrizes"), set())
        # os cursos continuam todos visíveis (só consulta)
        self.assertEqual(len(self._ids("cursos")), 2)

    def test_nao_edita_nem_exclui_de_outro_curso(self):
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse("cadastros:editar", args=["turmas", self.outra_turma.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("cadastros:excluir", args=["atribuicoes", self.outra_atrib.pk])).status_code, 404)
        self.assertTrue(Atribuicao.objects.filter(pk=self.outra_atrib.pk).exists())
        self.assertEqual(self.client.get(reverse("cadastros:matriz_detalhe", args=[self.outra_matriz.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("cadastros:editar", args=["turmas", self.minha_turma.pk])).status_code, 200)

    def test_nao_cria_turma_em_outro_curso(self):
        self.client.force_login(self.coord)
        form = self.client.get(reverse("cadastros:novo", args=["turmas"])).context["form"]
        self.assertEqual(list(form.fields["curso"].queryset), [self.meu])
        resp = self.client.post(reverse("cadastros:novo", args=["turmas"]), {
            "semestre": self.sem.pk, "curso": self.outro.pk, "etapa": 2, "identificador": "Z"})
        self.assertEqual(resp.status_code, 200)  # formulário volta com erro
        self.assertFalse(Turma.objects.filter(curso=self.outro, etapa=2).exists())

    def test_direcao_nao_e_limitada(self):
        self.client.force_login(self.diretor)
        self.assertEqual(self._ids("turmas"), {self.minha_turma.pk, self.outra_turma.pk})

    def test_cadastro_de_usuario_exige_cursos_para_coordenacao(self):
        admin = get_user_model().objects.create_superuser("adm", password="x")
        self.client.force_login(admin)
        coordenacao = Group.objects.get(name=COORDENACAO)
        dados = {"username": "novo-coord", "senha": "Senha-longa-123", "groups": [coordenacao.pk], "is_active": "on"}
        resp = self.client.post(reverse("cadastros:novo", args=["usuarios"]), dados)
        self.assertContains(resp, "Escolha os cursos que este usuário coordena.")
        resp = self.client.post(reverse("cadastros:novo", args=["usuarios"]), {**dados, "cursos_coordenados": [self.meu.pk]})
        self.assertEqual(resp.status_code, 302)
        novo = get_user_model().objects.get(username="novo-coord")
        self.assertEqual(novo.cursos_limitados, {self.meu.pk})


class DirecaoIncluiUsuarioTest(TestCase):
    """A Direção inclui usuários, mas não edita nem exclui (nem o administrador)."""

    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        User = get_user_model()
        cls.diretor = User.objects.create_user("dir2", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.admin = User.objects.create_superuser("adm2", password="x")

    def test_inclui_mas_nao_edita_nem_exclui(self):
        self.client.force_login(self.diretor)
        lista = self.client.get(reverse("cadastros:lista", args=["usuarios"]))
        self.assertContains(lista, "Incluir usuário")
        self.assertNotContains(lista, reverse("cadastros:editar", args=["usuarios", self.admin.pk]))
        prof = Group.objects.get(name="Professor")
        resp = self.client.post(reverse("cadastros:novo", args=["usuarios"]), {
            "username": "novo-prof", "senha": "Senha-longa-123", "groups": [prof.pk], "is_active": "on"})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(get_user_model().objects.get(username="novo-prof").is_superuser)
        self.assertEqual(self.client.get(reverse("cadastros:editar", args=["usuarios", self.admin.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("cadastros:editar", args=["usuarios", self.admin.pk]),
                                          {"username": "x", "senha": "Outra-senha-123"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("cadastros:excluir", args=["usuarios", self.admin.pk])).status_code, 403)
        self.assertTrue(get_user_model().objects.filter(pk=self.admin.pk, username="adm2").exists())


class GrupoApoioTest(TestCase):
    """O grupo Apoio só vê e imprime relatórios."""

    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        f.semestre()
        cls.apoio = get_user_model().objects.create_user("apoio", password="x")
        cls.apoio.groups.add(Group.objects.get(name="Apoio"))

    def test_so_relatorios(self):
        self.client.force_login(self.apoio)
        inicio = self.client.get(reverse("relatorios:indice"))
        self.assertEqual(inicio.status_code, 200)
        for item in ("Horário manual", "Gerar horário", "Importar planilhas", "Cadastros", "Minhas preferências"):
            self.assertNotContains(inicio, f">{item}</a>")
        bloqueadas = [reverse("cadastros:indice"), reverse("cadastros:lista", args=["turmas"]),
                      reverse("horarios:gerar"), reverse("horarios:manual_lista"), reverse("horarios:lista"),
                      reverse("importacao:importar"), reverse("cadastros:novo", args=["usuarios"])]
        for url in bloqueadas:
            self.assertEqual(self.client.get(url).status_code, 403, url)


class RascunhoSoParaQuemMontaTest(TestCase):
    """Professor e Coordenação não abrem rascunhos de horário pelo endereço."""

    @classmethod
    def setUpTestData(cls):
        from apps.horarios.models import GradeHorario

        call_command("configurar_grupos", stdout=StringIO())
        sem = f.semestre()
        cls.rascunho = GradeHorario.objects.create(semestre=sem, nome="rascunho")
        cls.coord = get_user_model().objects.create_user("coord-r", password="x")
        cls.coord.groups.add(Group.objects.get(name=COORDENACAO))

    def test_coordenacao_nao_ve_rascunho(self):
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse("horarios:lista")).status_code, 403)
        self.assertEqual(self.client.get(reverse("horarios:detalhe", args=[self.rascunho.pk])).status_code, 404)
