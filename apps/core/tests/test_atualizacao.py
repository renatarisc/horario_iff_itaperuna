"""Botão "Atualizar sistema" da página inicial (só no servidor, só administrador)."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core import atualizacao


@override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False)
class AtualizarSistemaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser("admin-atualiza", password="x")
        cls.comum = User.objects.create_user("comum-atualiza", password="x")

    def test_busca_aplica_e_recarrega(self):
        self.client.force_login(self.admin)
        with mock.patch.object(atualizacao, "versao", lambda: "aaa1111 · antiga"):
            self.assertContains(self.client.get(reverse("core:inicio")), "Atualizar sistema")
        endereco = reverse("core:atualizar_sistema")
        self.assertEqual(self.client.get(endereco).status_code, 405)

        versoes = iter(["aaa1111 · antiga", "bbb2222 · nova"])
        chamadas = []

        def rodar(*comando, prazo=180):
            chamadas.append(comando[-2:] if comando[0] != "git" else comando[:2])
            return next(versoes, "bbb2222 · nova") if comando[:2] == ("git", "log") else ""

        with mock.patch.object(atualizacao, "_rodar", rodar), mock.patch.object(atualizacao, "_arquivo_wsgi", lambda: None):
            resposta = self.client.post(endereco, follow=True)
        # a última consulta à versão é a da página inicial, que abre em seguida
        self.assertEqual(chamadas, [("git", "log"), ("git", "pull"), ("git", "log"), ("migrate", "--noinput"),
                                    ("collectstatic", "--noinput"), ("git", "log")])
        self.assertContains(resposta, "bbb2222")
        self.assertContains(resposta, "Falta recarregar o site")

        chamadas.clear()  # nada novo no GitHub: não aplica nada
        with mock.patch.object(atualizacao, "_rodar", lambda *comando, prazo=180: chamadas.append(comando) or "igual"):
            resposta = self.client.post(endereco, follow=True)
        self.assertEqual([c[1] for c in chamadas], ["log", "pull", "log", "log"])
        self.assertContains(resposta, "já está na versão mais recente")

        def falhar(*comando, prazo=180):
            raise atualizacao.ErroAtualizacao("Your local changes would be overwritten")

        with mock.patch.object(atualizacao, "versao", lambda: "x"), mock.patch.object(atualizacao, "_rodar", falhar):
            resposta = self.client.post(endereco, follow=True)
        self.assertContains(resposta, "Não foi possível atualizar: Your local changes would be overwritten")

    def test_so_administrador_e_so_no_servidor(self):
        self.client.force_login(self.comum)
        self.assertNotContains(self.client.get(reverse("core:inicio")), "Atualizar sistema")
        self.assertEqual(self.client.post(reverse("core:atualizar_sistema")).status_code, 403)
        self.client.force_login(self.admin)
        with override_settings(DEBUG=True):
            self.assertNotContains(self.client.get(reverse("core:inicio")), "Atualizar sistema")
            self.assertEqual(self.client.post(reverse("core:atualizar_sistema")).status_code, 404)


class BaixarBancoTest(TestCase):
    """Botão "Baixar cópia do banco" (só administrador)."""

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser("admin-copia", password="x")
        cls.comum = User.objects.create_user("comum-copia", password="x")

    def test_administrador_baixa_copia_sqlite(self):
        import sqlite3
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as pasta:
            origem = Path(pasta) / "banco.sqlite3"
            con = sqlite3.connect(origem)
            con.execute("create table t (x int)")
            con.execute("insert into t values (42)")
            con.commit()
            con.close()
            bancos = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(origem)}}
            self.client.force_login(self.admin)
            self.assertContains(self.client.get(reverse("core:inicio")), "Baixar cópia do banco")
            with mock.patch("apps.core.views.inicio.settings.DATABASES", bancos):
                resp = self.client.get(reverse("core:baixar_banco"))
            self.assertEqual(resp.status_code, 200)
            self.assertIn("teacher-clock-banco-", resp["Content-Disposition"])
            copia = Path(pasta) / "copia.sqlite3"
            copia.write_bytes(resp.content)
            con = sqlite3.connect(copia)
            self.assertEqual(con.execute("select x from t").fetchone(), (42,))
            con.close()

    def test_so_administrador(self):
        self.client.force_login(self.comum)
        self.assertNotContains(self.client.get(reverse("core:inicio")), "Baixar cópia do banco")
        self.assertEqual(self.client.get(reverse("core:baixar_banco")).status_code, 403)


@override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False)
class RenovacaoSiteTest(TestCase):
    """Aviso de renovar o PythonAnywhere e o botão "Renovei o site hoje" (só administrador)."""

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser("admin-renova", password="x")
        cls.comum = User.objects.create_user("comum-renova", password="x")

    def setUp(self):
        self.versao = mock.patch.object(atualizacao, "versao", lambda: "x")
        self.versao.start()
        self.addCleanup(self.versao.stop)

    def test_renovei_anota_um_mes_e_aviso_aparece_perto_do_vencimento(self):
        from datetime import date, timedelta

        from apps.core.models import ConfiguracaoSistema, um_mes_depois

        self.assertEqual(um_mes_depois(date(2027, 1, 31)), date(2027, 2, 28))
        self.assertEqual(um_mes_depois(date(2027, 12, 10)), date(2028, 1, 10))
        self.client.force_login(self.admin)
        inicio = self.client.get(reverse("core:inicio"))
        self.assertContains(inicio, "Validade do site ainda não anotada")
        self.assertNotContains(inicio, "se não for renovado")

        resp = self.client.post(reverse("core:renovei_site"), {"next": "https://outro.site/"}, follow=True)
        self.assertEqual(resp.redirect_chain[-1][0], reverse("core:inicio"))
        self.assertContains(resp, "O site vale até")
        self.assertNotContains(resp, "se não for renovado")  # longe do vencimento

        ConfiguracaoSistema.objects.filter(pk=1).update(validade_site=date.today() + timedelta(days=5))
        self.assertContains(self.client.get(reverse("cadastros:indice")), "se não for renovado")
        ConfiguracaoSistema.objects.filter(pk=1).update(validade_site=date.today() - timedelta(days=1))
        self.assertContains(self.client.get(reverse("core:inicio")), "A hospedagem do site venceu")

        self.client.force_login(self.comum)
        self.assertNotContains(self.client.get(reverse("core:inicio")), "hospedagem do site venceu")
        self.assertEqual(self.client.post(reverse("core:renovei_site")).status_code, 403)
