from django.urls import path

from . import views

app_name = "relatorios"

urlpatterns = [
    path("", views.IndiceRelatoriosView.as_view(), name="indice"),
    path("<int:grade_id>/turma/<int:turma_id>/", views.TurmaRelatorioView.as_view(), name="turma"),
    path("<int:grade_id>/curso/<int:curso_id>/", views.CursoRelatorioView.as_view(), name="curso"),
    path("<int:grade_id>/cursos/", views.TodosCursosView.as_view(), name="todos_cursos"),
    path("<int:grade_id>/professor/<int:professor_id>/", views.ProfessorRelatorioView.as_view(),
         name="professor"),
    path("<int:grade_id>/laboratorios/", views.LaboratoriosRelatorioView.as_view(), name="laboratorios"),
    path("<int:grade_id>/professores/", views.TodosProfessoresView.as_view(), name="todos_professores"),
    path("<int:grade_id>/professores/comparar/", views.CompararProfessoresView.as_view(),
         name="comparar_professores"),
    path("<int:grade_id>/professores/horarios/", views.HorariosProfessoresView.as_view(),
         name="horarios_professores"),
]
