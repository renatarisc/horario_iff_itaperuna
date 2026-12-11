from apps.cadastros.models import Laboratorio
from apps.core.texto import limpar, normalizar, palavras
from apps.importacao.leitura import Coluna
from apps.importacao.resolucao import NaoResolvido, codigo_turma, turma_por_codigo

from .base import Importador, inteiro


def _correspondencias(nome, atribuicoes):
    """Atribuições da turma cuja disciplina corresponde ao nome da planilha.

    Aceita nome igual, ou nome abreviado ('Arquitetura e Manutenção' → 'Arquitetura e
    Manutenção de Computadores'; 'Programação Dispositivos Móveis' → '... Móveis A' e '... B').
    """
    alvo = normalizar(nome)
    exatas = [a for a in atribuicoes if normalizar(a.disciplina.nome) == alvo]
    if exatas:
        return exatas
    p = set(palavras(nome))
    return [a for a in atribuicoes if p and (p <= set(palavras(a.disciplina.nome))
                                             or set(palavras(a.disciplina.nome)) <= p)]


class LaboratoriosTurmaImportador(Importador):
    chave = "laboratorios_turma"
    titulo = "Laboratórios por turma e disciplina"
    descricao = ("Laboratório, turma e disciplina (o curso é só informativo). Importe depois da alocação: "
                 "a disciplina é procurada entre as atribuídas à turma.")
    ordem = 7
    usa_semestre = True
    colunas = [
        Coluna("laboratorio", ("Laboratório", "Laboratorio")),
        Coluna("disciplina", ("Disciplina",)),
        Coluna("turma", ("Turma",)),
        Coluna("curso", ("Curso",), obrigatoria=False),
        Coluna("aulas", ("Aulas no laboratório", "Aulas no laboratorio", "h/a laboratório"), obrigatoria=False),
    ]

    def importar_linha(self, linha):
        if self.semestre is None:
            raise ValueError("Escolha o semestre letivo.")
        sigla = codigo_turma(linha.texto("laboratorio"))
        lab = next((l for l in Laboratorio.objects.all() if codigo_turma(l.sigla) == sigla), None)
        if lab is None:
            raise NaoResolvido(f"Laboratório '{linha.texto('laboratorio')}' não cadastrado.")
        turma, _ = turma_por_codigo(linha.texto("turma"), self.semestre, criar=False)
        atribs = list(turma.atribuicoes.select_related("disciplina"))
        achadas = _correspondencias(linha.texto("disciplina"), atribs)
        if not achadas:
            raise NaoResolvido(f"A turma {turma} não tem disciplina atribuída que corresponda a "
                               f"'{limpar(linha.texto('disciplina'))}'.")
        if len(achadas) > 1:
            self.rel.aviso(linha.numero, f"'{linha.texto('disciplina')}' corresponde a "
                                         f"{len(achadas)} disciplinas da turma {turma}; o laboratório "
                                         f"{lab.sigla} foi aplicado a todas: "
                                         + ", ".join(a.disciplina.nome for a in achadas))
        aulas = linha.valores.get("aulas")
        for a in achadas:
            a.laboratorio = lab
            a.aulas_laboratorio = inteiro(aulas, "Aulas no laboratório", 0, 20) if aulas not in (None, "") else None
            a.save(update_fields=["laboratorio", "aulas_laboratorio"])
            self.rel.atualizado("atribuições")
        lab.cursos.add(turma.curso)
