"""Modelos de planilha para importação: só o cabeçalho que cada tipo espera (gerado das colunas do importador,
para nunca ficar desatualizado)."""
from __future__ import annotations

import re
import zipfile
from io import BytesIO

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill

from apps.core.texto import normalizar

from .importadores import IMPORTADORES

OBRIGATORIA = PatternFill("solid", fgColor="F2D16B")   # amarelo: coluna obrigatória
OPCIONAL = PatternFill("solid", fgColor="E5EFE9")      # verde claro: coluna opcional


def nome_arquivo(chave: str) -> str:
    titulo = re.sub(r"[^a-z0-9]+", "-", normalizar(IMPORTADORES[chave].titulo)).strip("-")
    return f"modelo-{IMPORTADORES[chave].ordem:02d}-{titulo}.xlsx"


def modelo(chave: str) -> bytes:
    """Planilha vazia com o cabeçalho do tipo (obrigatórias em amarelo, opcionais em verde claro)."""
    cls = IMPORTADORES[chave]
    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\[\]:*?/\\]", "-", cls.titulo)[:31]
    for i, col in enumerate(cls.colunas, start=1):
        cel = ws.cell(1, i, col.nomes[0])
        cel.font = Font(bold=True)
        cel.fill = OBRIGATORIA if col.obrigatoria else OPCIONAL
        cel.comment = Comment("Obrigatória" if col.obrigatoria else "Opcional", "Teacher Clock")
        ws.column_dimensions[cel.column_letter].width = max(14, len(col.nomes[0]) + 4)
    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def todos_os_modelos() -> bytes:
    """Arquivo .zip com um modelo .xlsx por tipo, numerados na ordem recomendada de importação."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for chave in IMPORTADORES:
            z.writestr(nome_arquivo(chave), modelo(chave))
    return buf.getvalue()
