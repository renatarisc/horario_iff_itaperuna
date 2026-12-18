"""Modelos de planilha (só o cabeçalho) para baixar na tela de importação."""
import zipfile
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.contas.grupos import DIRECAO
from apps.importacao.importadores import IMPORTADORES
from apps.importacao.leitura import ler
from apps.importacao.modelos import modelo, nome_arquivo


class ModelosDePlanilhaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        cls.diretor = get_user_model().objects.create_user("dir-modelos", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))

    def test_cada_modelo_e_aceito_pela_propria_importacao(self):
        for chave, cls in IMPORTADORES.items():
            with self.subTest(chave):
                conteudo = modelo(chave)
                planilha = ler(conteudo, cls.colunas)  # acha todas as colunas obrigatórias
                self.assertEqual(planilha.linhas, [])
                ws = load_workbook(BytesIO(conteudo)).active
                self.assertEqual([c.value for c in ws[1]], [c.nomes[0] for c in cls.colunas])

    def test_botoes_e_downloads(self):
        self.client.force_login(self.diretor)
        tela = self.client.get(reverse("importacao:importar"))
        self.assertContains(tela, "Baixar todos os modelos")
        self.assertContains(tela, "Baixar modelo (.xlsx)", count=len(IMPORTADORES))
        resp = self.client.get(reverse("importacao:modelo", args=["disciplinas"]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(nome_arquivo("disciplinas"), resp["Content-Disposition"])
        self.assertEqual(self.client.get(reverse("importacao:modelo", args=["xyz"])).status_code, 404)
        z = zipfile.ZipFile(BytesIO(self.client.get(reverse("importacao:modelos")).content))
        self.assertEqual(sorted(z.namelist()), sorted(nome_arquivo(c) for c in IMPORTADORES))

    def test_so_a_direcao_baixa(self):
        outro = get_user_model().objects.create_user("sem-grupo", password="x")
        self.client.force_login(outro)
        self.assertNotEqual(self.client.get(reverse("importacao:modelos")).status_code, 200)
