from .cadastros_simples import CursosImportador, LaboratoriosImportador, PerfisImportador
from .disciplinas import DisciplinasImportador
from .docentes import AlocacaoImportador, PreferenciasImportador
from .laboratorios_turma import LaboratoriosTurmaImportador

IMPORTADORES = {
    cls.chave: cls
    for cls in sorted(
        [PerfisImportador, CursosImportador, LaboratoriosImportador, DisciplinasImportador,
         PreferenciasImportador, AlocacaoImportador, LaboratoriosTurmaImportador],
        key=lambda c: c.ordem,
    )
}
