from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.contas.grupos import DIRECAO, PROFESSOR
from apps.horarios.services.gerador import gerar_e_salvar
from apps.horarios.tests import fabrica as f


class AcessoTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        User = get_user_model()
        cls.diretor = User.objects.create_user("diretor", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.prof_user = User.objects.create_user("prof", password="x")
        cls.prof_user.groups.add(Group.objects.get(name=PROFESSOR))
        sem = f.semestre()
        t = f.turma(sem, f.curso())
        f.atribuir(t, f.professor(), 2)
        cls.grade = gerar_e_salvar(sem, "rascunho", tentativas=1, semente=1)
        cls.turma = t

    def test_paginas_exigem_login(self):
        for url in [reverse("core:inicio"), reverse("horarios:lista"), reverse("relatorios:indice")]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, url)
            self.assertIn(reverse("contas:login"), resp["Location"])

    def test_login_renderiza(self):
        self.assertEqual(self.client.get(reverse("contas:login")).status_code, 200)

    def test_professor_nao_gera_horario_nem_ve_rascunho(self):
        self.client.force_login(self.prof_user)
        self.assertEqual(self.client.get(reverse("horarios:gerar")).status_code, 403)
        url = reverse("relatorios:turma", args=[self.grade.pk, self.turma.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_diretor_acessa_telas(self):
        self.client.force_login(self.diretor)
        urls = [
            reverse("core:inicio"), reverse("horarios:lista"), reverse("horarios:gerar"),
            reverse("horarios:detalhe", args=[self.grade.pk]), reverse("relatorios:indice"),
            reverse("relatorios:turma", args=[self.grade.pk, self.turma.pk]),
            reverse("relatorios:todos_cursos", args=[self.grade.pk]),
            reverse("relatorios:todos_professores", args=[self.grade.pk]),
            reverse("horarios:mover_aula", args=[self.grade.aulas.first().pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_logout_exige_post(self):
        self.client.force_login(self.diretor)
        self.assertEqual(self.client.get(reverse("contas:logout")).status_code, 405)


class TrocarSemestreTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("configurar_grupos", stdout=StringIO())
        User = get_user_model()
        cls.diretor = User.objects.create_user("diretor", password="x")
        cls.diretor.groups.add(Group.objects.get(name=DIRECAO))
        cls.prof_user = User.objects.create_user("prof", password="x")
        cls.prof_user.groups.add(Group.objects.get(name=PROFESSOR))
        from apps.cadastros.models import SemestreLetivo
        cls.atual = SemestreLetivo.objects.create(ano=2027, semestre=1, ativo=True)
        cls.outro = SemestreLetivo.objects.create(ano=2027, semestre=2)

    def test_diretor_troca_o_semestre_ativo(self):
        self.client.force_login(self.diretor)
        inicio = self.client.get(reverse("core:inicio"))
        self.assertContains(inicio, reverse("core:trocar_semestre", args=[self.outro.pk]))
        resp = self.client.post(reverse("core:trocar_semestre", args=[self.outro.pk]),
                                {"proximo": reverse("cadastros:indice")})
        self.assertRedirects(resp, reverse("cadastros:indice"))
        self.outro.refresh_from_db(); self.atual.refresh_from_db()
        self.assertTrue(self.outro.ativo)
        self.assertFalse(self.atual.ativo)

    def test_destino_externo_volta_ao_inicio(self):
        self.client.force_login(self.diretor)
        resp = self.client.post(reverse("core:trocar_semestre", args=[self.outro.pk]),
                                {"proximo": "https://exemplo.invalido/"})
        self.assertRedirects(resp, reverse("core:inicio"))

    def test_professor_nao_troca_e_nao_ve_o_seletor(self):
        self.client.force_login(self.prof_user)
        self.assertNotContains(self.client.get(reverse("core:inicio")), reverse("core:trocar_semestre", args=[self.outro.pk]))
        resp = self.client.post(reverse("core:trocar_semestre", args=[self.outro.pk]))
        self.assertEqual(resp.status_code, 403)
        self.atual.refresh_from_db()
        self.assertTrue(self.atual.ativo)

    def test_troca_so_por_post(self):
        self.client.force_login(self.diretor)
        self.assertEqual(self.client.get(reverse("core:trocar_semestre", args=[self.outro.pk])).status_code, 405)
