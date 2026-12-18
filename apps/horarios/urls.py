from django.urls import path

from . import views

app_name = "horarios"

urlpatterns = [
    path("", views.GradeListView.as_view(), name="lista"),
    path("gerar/", views.GerarGradeView.as_view(), name="gerar"),
    path("gerar/progresso/<uuid:pk>/", views.ProgressoGeracaoView.as_view(), name="progresso"),
    path("sugestoes/<uuid:lote>/", views.SugestoesView.as_view(), name="sugestoes"),
    path("sugestoes/<uuid:lote>/excluir/", views.ExcluirSugestoesView.as_view(), name="sugestoes_excluir"),
    path("gerar/excecao-distribuicao/", views.ExcecaoDistribuicaoCriarView.as_view(), name="excecao_distribuicao_nova"),
    path("gerar/excecao-distribuicao/<int:pk>/excluir/", views.ExcecaoDistribuicaoExcluirView.as_view(),
         name="excecao_distribuicao_excluir"),
    path("gerar/excecao-noturno/", views.ExcecaoNoturnoCriarView.as_view(), name="excecao_noturno_nova"),
    path("gerar/excecao-noturno/<int:pk>/excluir/", views.ExcecaoNoturnoExcluirView.as_view(),
         name="excecao_noturno_excluir"),
    path("gerar/regra-docente/", views.RegraDocenteCriarView.as_view(), name="regra_docente_nova"),
    path("gerar/regra-docente/<int:pk>/excluir/", views.RegraDocenteExcluirView.as_view(),
         name="regra_docente_excluir"),
    path("manual/", views.GradeManualListaView.as_view(), name="manual_lista"),
    path("manual/<int:pk>/", views.GradeManualEditarView.as_view(), name="manual_editar"),
    path("manual/<int:pk>/colocar/", views.GradeManualColocarView.as_view(), name="manual_colocar"),
    path("manual/<int:pk>/limpar-turma/", views.GradeManualLimparTurmaView.as_view(), name="manual_limpar_turma"),
    path("manual/<int:pk>/excluir/", views.GradeManualExcluirView.as_view(), name="manual_excluir"),
    path("manual/<int:pk>/transformar/", views.TransformarManualView.as_view(), name="manual_transformar"),
    path("manual/aula/<int:pk>/remover/", views.GradeManualRemoverView.as_view(), name="manual_remover"),
    path("<int:pk>/", views.GradeDetailView.as_view(), name="detalhe"),
    path("<int:pk>/baixar/", views.BaixarGradeView.as_view(), name="baixar"),
    path("<int:pk>/publicar/", views.PublicarGradeView.as_view(), name="publicar"),
    path("<int:pk>/excluir/", views.ExcluirGradeView.as_view(), name="excluir"),
    path("<int:pk>/copiar-manual/", views.CopiarParaManualView.as_view(), name="copiar_manual"),
    path("<int:pk>/atualizar-do-manual/", views.AtualizarDoManualView.as_view(), name="atualizar_do_manual"),
    path("aula/<int:pk>/mover/", views.MoverAulaView.as_view(), name="mover_aula"),
    path("aula/<int:pk>/fixar/", views.AlternarFixacaoView.as_view(), name="fixar_aula"),
]
