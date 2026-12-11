"""Listas que dependem de semestre abrem no semestre ativo, com coluna e aviso de semestre."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.cadastros.models import SemestreLetivo
from apps.horarios.tests import fabrica as f


class ListaPorSemestreTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("adm", password="x")
        cls.antigo = SemestreLetivo.objects.create(ano=2027, semestre=1)
        cls.ativo = SemestreLetivo.objects.create(ano=2027, semestre=2, ativo=True)
        c = f.curso()
        cls.turma_antiga = f.turma(cls.antigo, c)
        cls.turma_ativa = f.turma(cls.ativo, c)
        prof = f.professor()
        f.atribuir(cls.turma_antiga, prof, 2)
        cls.url = reverse("cadastros:lista", args=["atribuicoes"])

    def setUp(self):
        self.client.force_login(self.admin)

    def test_abre_no_semestre_ativo(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["total"], 0)  # a única atribuição é do semestre antigo
        self.assertContains(resp, "Semestre 2027.2 · ativo")

    def test_filtro_mostra_outro_semestre_com_coluna(self):
        resp = self.client.get(self.url, {"turma__semestre": self.antigo.pk})
        self.assertEqual(resp.context["total"], 1)
        self.assertIn("Semestre", resp.context["colunas"])
        self.assertContains(resp, "Semestre 2027.1</span>")

    def test_todos_os_semestres(self):
        resp = self.client.get(self.url, {"turma__semestre": ""})
        self.assertEqual(resp.context["total"], 1)
        self.assertContains(resp, "Todos os semestres")

    def test_turmas_tambem_abrem_no_ativo(self):
        resp = self.client.get(reverse("cadastros:lista", args=["turmas"]))
        self.assertEqual([o.pk for o, _ in resp.context["linhas"]], [self.turma_ativa.pk])
