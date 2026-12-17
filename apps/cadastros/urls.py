from django.urls import path

from . import views

app_name = "cadastros"

urlpatterns = [
    path("preferencias/", views.PreferenciasView.as_view(), name="minhas_preferencias"),
    path("preferencias/<int:professor_id>/", views.PreferenciasView.as_view(), name="preferencias"),
    path("professores/<int:pk>/atividades/", views.AtividadesProfessorView.as_view(), name="atividades_professor"),
    path("atribuicoes/alocar-docentes/", views.AlocarDocentesView.as_view(), name="alocar_docentes"),
    path("matrizes/<int:pk>/ver/", views.MatrizDetalheView.as_view(), name="matriz_detalhe"),
    path("matrizes/<int:pk>/componentes/", views.MatrizComponentesView.as_view(), name="matriz_componentes"),
    # Substitui a lista genérica de "preferências de turno" por um quadro dia × turno.
    path("preferencias-turno/", views.PreferenciasTurnoView.as_view(), name="preferencias_turno"),
    path("cabecalho-rodape/", views.ConfiguracaoRelatorioView.as_view(), name="cabecalho_rodape"),
    path("", views.IndiceCadastrosView.as_view(), name="indice"),
    path("<slug:slug>/", views.ListaView.as_view(), name="lista"),
    path("<slug:slug>/novo/", views.FormularioView.as_view(), name="novo"),
    path("<slug:slug>/<int:pk>/", views.FormularioView.as_view(), name="editar"),
    path("<slug:slug>/<int:pk>/excluir/", views.ExcluirView.as_view(), name="excluir"),
]
