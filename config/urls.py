from django.conf import settings
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Teacher Clock"
admin.site.site_title = "Teacher Clock"
admin.site.index_title = "Cadastros e administração"

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("contas/", include("apps.contas.urls")),
    path("cadastros/", include("apps.cadastros.urls")),
    path("horarios/", include("apps.horarios.urls")),
    path("relatorios/", include("apps.relatorios.urls")),
    path("importacao/", include("apps.importacao.urls")),
    path("", include("apps.core.urls")),
]
