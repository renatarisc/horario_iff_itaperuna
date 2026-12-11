"""Executa uma importação: simulação (desfaz tudo ao final) ou aplicação."""
from django.db import transaction

from .importadores import IMPORTADORES
from .leitura import ErroLeitura, ler
from .relatorio import Relatorio

TAMANHO_MAXIMO = 2 * 1024 * 1024  # 2 MB


class _Simulacao(Exception):
    pass


def importar(chave: str, conteudo: bytes, semestre=None, aplicar: bool = False, opcoes=None) -> Relatorio:
    cls = IMPORTADORES[chave]
    rel = Relatorio(titulo=cls.titulo)
    if len(conteudo) > TAMANHO_MAXIMO:
        rel.erro(None, "Arquivo maior que 2 MB.")
        return rel
    try:
        planilha = ler(conteudo, cls.colunas)
    except ErroLeitura as exc:
        rel.erro(None, str(exc))
        return rel
    try:
        with transaction.atomic():
            cls(rel, semestre=semestre, opcoes=opcoes).executar(planilha)
            if not aplicar:
                raise _Simulacao  # desfaz tudo: foi só uma prévia
    except _Simulacao:
        pass
    rel.aplicado = aplicar
    return rel
