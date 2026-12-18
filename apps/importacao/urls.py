from django.urls import path

from . import views

app_name = "importacao"

urlpatterns = [
    path("", views.ImportarView.as_view(), name="importar"),
    path("modelos/", views.TodosModelosView.as_view(), name="modelos"),
    path("modelos/<slug:chave>/", views.ModeloPlanilhaView.as_view(), name="modelo"),
]
