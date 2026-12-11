"""Leitura de planilhas .xlsx com cabeçalhos escritos de formas variadas."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from openpyxl import load_workbook

from apps.core.texto import limpar, normalizar

LINHAS_PARA_ACHAR_CABECALHO = 10


class ErroLeitura(Exception):
    pass


@dataclass
class Coluna:
    chave: str
    nomes: tuple[str, ...]  # formas aceitas no cabeçalho
    obrigatoria: bool = True

    def aceita(self, cabecalho: str) -> bool:
        return normalizar(cabecalho) in {normalizar(n) for n in self.nomes}


@dataclass
class Linha:
    numero: int           # número da linha no Excel
    valores: dict         # chave da coluna -> valor
    extras: dict          # cabeçalho original -> valor (colunas não mapeadas)

    def texto(self, chave) -> str:
        return limpar(self.valores.get(chave))


@dataclass
class Planilha:
    aba: str
    linhas: list[Linha]
    colunas_encontradas: dict


def _mapear(cabecalho, colunas):
    mapa = {}
    for idx, titulo in enumerate(cabecalho):
        if titulo is None:
            continue
        for col in colunas:
            if col.chave not in mapa.values() and col.aceita(str(titulo)):
                mapa[idx] = col.chave
                break
    return mapa


def ler(conteudo: bytes, colunas: list[Coluna]) -> Planilha:
    try:
        wb = load_workbook(BytesIO(conteudo), read_only=True, data_only=True)
    except Exception as exc:  # arquivo corrompido ou não-xlsx
        raise ErroLeitura("Não foi possível abrir o arquivo. Envie uma planilha .xlsx.") from exc

    obrigatorias = {c.chave for c in colunas if c.obrigatoria}
    melhor = None
    for ws in wb.worksheets:
        linhas = list(ws.iter_rows(values_only=True))
        for i, row in enumerate(linhas[:LINHAS_PARA_ACHAR_CABECALHO]):
            mapa = _mapear(row, colunas)
            achadas = obrigatorias & set(mapa.values())
            if melhor is None or len(achadas) > len(melhor[3]):
                melhor = (ws.title, linhas, i, achadas, mapa)
            if achadas == obrigatorias:
                break
        if melhor and melhor[3] == obrigatorias:
            break
    wb.close()

    if melhor is None or melhor[3] != obrigatorias:
        faltam = [c.nomes[0] for c in colunas if c.obrigatoria and (melhor is None or c.chave not in melhor[3])]
        raise ErroLeitura("Colunas obrigatórias não encontradas: " + ", ".join(faltam) + ".")

    aba, linhas, i_cab, _, mapa = melhor
    cabecalho = linhas[i_cab]
    resultado = []
    for n, row in enumerate(linhas[i_cab + 1:], start=i_cab + 2):
        if row is None or all(v is None or limpar(v) == "" for v in row):
            continue
        valores, extras = {}, {}
        for idx, v in enumerate(row):
            if idx in mapa:
                valores[mapa[idx]] = v
            elif idx < len(cabecalho) and cabecalho[idx] is not None:
                extras[limpar(cabecalho[idx])] = v
        resultado.append(Linha(n, valores, extras))
    return Planilha(aba, resultado, {c: limpar(cabecalho[i]) for i, c in mapa.items()})
