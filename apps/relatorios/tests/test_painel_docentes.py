from io import StringIO
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.contas.grupos import DIRECAO
from apps.horarios.services.gerador import gerar_e_salvar
from apps.horarios.tests import fabrica as f
from apps.relatorios import metricas


class JanelasTest(TestCase):
    def test_conta_tempos_vagos_entre_aulas_do_mesmo_turno(self):
        def aula(dia, turno, ordem):
            return SimpleNamespace(dia=dia, horario=SimpleNamespace(turno=turno, ordem=ordem))
        # Segunda de manhã: 1ª e 4ª aulas -> 2 janelas; tarde com uma aula só -> 0.
        aulas = [aula(1, "M", 1), aula(1, "M", 4), aula(1, "T", 2), aula(2, "M", 2), aula(2, "M", 3)]
        self.assertEqual(metricas._janelas(aulas), 2)


class PainelDocentesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("diretor", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        sem = f.semestre()
        t = f.turma(sem, f.curso())
        cls.p1, cls.p2 = f.professor(), f.professor()
        f.atribuir(t, cls.p1, 4)
        f.atribuir(t, cls.p2, 2)
        cls.grade = gerar_e_salvar(sem, "rascunho", tentativas=1, semente=1)

    def setUp(self):
        self.client.force_login(self.diretor)

    def test_metricas_e_situacao(self):
        m = {x["professor"].id: x for x in metricas.metricas_da_grade(self.grade)}
        self.assertEqual(m[self.p1.id]["aulas"], 4)
        self.assertEqual(m[self.p1.id]["turmas"], 1)
        self.assertIn(m[self.p1.id]["situacao"], metricas.SITUACOES)

    def test_painel_lista_e_filtra_por_situacao(self):
        url = reverse("relatorios:todos_professores", args=[self.grade.pk])
        resp = self.client.get(url)
        self.assertContains(resp, "Buscar professor pelo nome")
        self.assertContains(resp, self.p1.nome)
        situacao = metricas.metricas_da_grade(self.grade, [self.p1.id])[0]["situacao"]
        outra = next(s for s in metricas.SITUACOES if s != situacao)
        resp = self.client.get(url + "?situacao=" + outra)
        self.assertNotContains(resp, f">{self.p1.nome}</a>")

    def test_ficha_mostra_metricas(self):
        resp = self.client.get(reverse("relatorios:professor", args=[self.grade.pk, self.p1.pk]))
        for texto in ("Carga total", "Janelas", "Dias com aula", "Comparar com"):
            self.assertContains(resp, texto)

    def test_comparar_lado_a_lado(self):
        url = reverse("relatorios:comparar_professores", args=[self.grade.pk])
        resp = self.client.get(f"{url}?prof={self.p1.pk}&prof={self.p2.pk}&prof={self.p1.pk}")
        self.assertContains(resp, "Métricas lado a lado")
        self.assertEqual(len(resp.context["colunas"]), 2)
        self.assertContains(resp, f'href="?prof={self.p2.pk}"')  # remover p1 mantém p2

    def test_horarios_de_todos_para_imprimir(self):
        resp = self.client.get(reverse("relatorios:horarios_professores", args=[self.grade.pk]))
        self.assertContains(resp, self.p2.nome)

    def test_comparar_escolhe_por_area(self):
        a1, a2 = f.area(), f.area()
        self.p1.areas.add(a1)
        self.p2.areas.add(a2)
        url = reverse("relatorios:comparar_professores", args=[self.grade.pk])
        resp = self.client.get(f"{url}?area={a1.pk}")
        self.assertEqual([p.id for p in resp.context["opcoes"]], [self.p1.id])
        resp = self.client.get(f"{url}?prof={self.p1.pk}&prof={self.p2.pk}&area={a1.pk}")
        self.assertContains(resp, f'href="?prof={self.p2.pk}&amp;area={a1.pk}"')

    def test_adicionar_todos_da_area(self):
        a = f.area()
        self.p1.areas.add(a)
        self.p2.areas.add(a)
        url = reverse("relatorios:comparar_professores", args=[self.grade.pk])
        resp = self.client.get(f"{url}?area={a.pk}&todos_area=1&prof=")
        self.assertRedirects(resp, f"{url}?prof={self.p1.pk}&prof={self.p2.pk}&area={a.pk}",
                             fetch_redirect_response=False)
        resp = self.client.get(resp["Location"])
        self.assertEqual(len(resp.context["colunas"]), 2)
        self.assertContains(resp, "Tirar todos")
