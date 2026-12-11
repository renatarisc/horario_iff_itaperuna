from .indice import IndiceRelatoriosView
from .professores import (
    CompararProfessoresView, HorariosProfessoresView, LaboratoriosRelatorioView, ProfessorRelatorioView,
    TodosProfessoresView,
)
from .turmas import CursoRelatorioView, TodosCursosView, TurmaRelatorioView

__all__ = [
    "CompararProfessoresView", "CursoRelatorioView", "HorariosProfessoresView", "IndiceRelatoriosView", "LaboratoriosRelatorioView", "ProfessorRelatorioView", "TodosCursosView",
    "TodosProfessoresView", "TurmaRelatorioView",
]
