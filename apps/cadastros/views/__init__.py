from .cabecalho import ConfiguracaoRelatorioView
from .crud import ExcluirView, FormularioView, IndiceCadastrosView, ListaView
from .docentes import AlocarDocentesView, AtividadesProfessorView
from .matriz import MatrizComponentesView, MatrizDetalheView
from .preferencias import PreferenciasTurnoView, PreferenciasView

__all__ = [
    "AlocarDocentesView", "ConfiguracaoRelatorioView", "AtividadesProfessorView", "ExcluirView", "FormularioView", "IndiceCadastrosView",
    "ListaView", "MatrizComponentesView", "MatrizDetalheView", "PreferenciasTurnoView", "PreferenciasView",
]
