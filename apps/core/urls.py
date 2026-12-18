from django.urls import path
from django.views.generic import TemplateView

from . import views

app_name = "core"

urlpatterns = [
    path("", views.InicioView.as_view(), name="inicio"),
    path("semestre/<int:pk>/ativar/", views.TrocarSemestreView.as_view(), name="trocar_semestre"),
    path("atualizar-sistema/", views.AtualizarSistemaView.as_view(), name="atualizar_sistema"),
    path("renovei-o-site/", views.RenoveiSiteView.as_view(), name="renovei_site"),
    path("copia-do-banco/", views.BaixarBancoView.as_view(), name="baixar_banco"),
    path("ajuda/", TemplateView.as_view(template_name="core/ajuda.html"), name="ajuda"),
]
