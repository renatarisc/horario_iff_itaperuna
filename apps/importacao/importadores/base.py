from __future__ import annotations

from django.db import transaction

from apps.importacao.leitura import Coluna, Planilha
from apps.importacao.relatorio import Relatorio
from apps.importacao.resolucao import NaoResolvido


class Importador:
    """Base dos importadores. Cada subclasse trata um tipo de planilha.

    `importar_linha` grava uma linha; levantar NaoResolvido (ou ValueError)
    registra o erro e pula só aquela linha.
    """

    chave: str = ""
    titulo: str = ""
    descricao: str = ""
    colunas: list[Coluna] = []
    usa_semestre: bool = False  # pede o semestre letivo no formulário
    ordem: int = 0

    def __init__(self, relatorio: Relatorio, semestre=None, opcoes=None):
        self.rel = relatorio
        self.semestre = semestre
        self.opcoes = opcoes or {}

    def executar(self, planilha: Planilha):
        self.rel.aba = planilha.aba
        self.rel.linhas_lidas = len(planilha.linhas)
        self.antes(planilha)
        for linha in planilha.linhas:
            try:
                with transaction.atomic():  # linha com erro não deixa nada pela metade
                    self.importar_linha(linha)
            except (NaoResolvido, ValueError) as exc:
                self.rel.erro(linha.numero, str(exc))
        self.depois(planilha)

    def antes(self, planilha):
        pass

    def depois(self, planilha):
        pass

    def importar_linha(self, linha):
        raise NotImplementedError

    @classmethod
    def colunas_descritas(cls):
        return [(c.nomes[0], c.obrigatoria) for c in cls.colunas]


def inteiro(valor, nome, minimo=None, maximo=None) -> int:
    try:
        n = int(float(str(valor).replace(",", ".")))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{nome} inválido: '{valor}'.") from exc
    if (minimo is not None and n < minimo) or (maximo is not None and n > maximo):
        raise ValueError(f"{nome} fora do intervalo permitido: {n}.")
    return n
