from django.contrib.auth import views as auth_views
from django.urls import reverse_lazy


class EntrarView(auth_views.LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True


class SairView(auth_views.LogoutView):
    """Logout só por POST (padrão do Django 5): evita logout via link forjado."""


class TrocarSenhaView(auth_views.PasswordChangeView):
    template_name = "registration/trocar_senha.html"
    success_url = reverse_lazy("contas:senha_trocada")


class TrocarSenhaFeitaView(auth_views.PasswordChangeDoneView):
    template_name = "registration/senha_trocada.html"
