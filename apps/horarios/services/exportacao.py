"""Exporta uma grade de horário para planilha .xlsx (turmas, docentes, laboratórios e lista de aulas)."""
from __future__ import annotations

import re
from collections import defaultdict
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from django.utils import timezone

from apps.cadastros.choices import DiaSemana
from apps.horarios.models import AtividadeLaboratorio, Aula, HorarioAula

DIAS = list(DiaSemana)
FINO = Side(style="thin", color="BBBBBB")
BORDA = Border(left=FINO, right=FINO, top=FINO, bottom=FINO)
CABECALHO = PatternFill("solid", fgColor="E5EFE9")
QUEBRA = Alignment(wrap_text=True, vertical="top")


def _nome_aba(nome, usados):
    base = re.sub(r"[\[\]:*?/\\]", "-", str(nome))[:28] or "Aba"
    nome, n = base, 2
    while nome.lower() in usados:
        nome, n = f"{base[:26]}~{n}", n + 1
    usados.add(nome.lower())
    return nome


def _bloco(ws, linha, titulo, horarios, celulas):
    """Escreve um quadro (horários × dias) a partir de `linha`. Devolve a próxima linha livre."""
    ws.cell(linha, 1, titulo).font = Font(bold=True, size=12)
    linha += 1
    ws.cell(linha, 1, "Horário")
    for i, d in enumerate(DIAS, start=2):
        ws.cell(linha, i, d.label)
    for c in range(1, len(DIAS) + 2):
        ws.cell(linha, c).fill = CABECALHO
        ws.cell(linha, c).font = Font(bold=True)
        ws.cell(linha, c).border = BORDA
    linha += 1
    for h in horarios:
        if h.extra and not any(hid == h.id for (_d, hid) in celulas):
            continue  # tempo extra só aparece no quadro que tem aula nele
        rotulo = f"{h.inicio:%H:%M}–{h.fim:%H:%M}" + (" (tempo extra)" if h.extra else "")
        ws.cell(linha, 1, rotulo).border = BORDA
        for i, d in enumerate(DIAS, start=2):
            cel = ws.cell(linha, i, "\n\n".join(celulas.get((d.value, h.id), [])))
            cel.alignment = QUEBRA
            cel.border = BORDA
        linha += 1
    return linha + 1


def _local(a) -> str:
    """Sala da turma e/ou laboratório da aula, para a aba Docentes."""
    partes = ([f"Sala {a.turma.sala}"] if a.turma.sala else []) + (
        [f"Lab. {a.laboratorio.sigla}"] if a.laboratorio else [])
    return "\n" + " · ".join(partes) if partes else ""


def _larguras(ws):
    ws.column_dimensions["A"].width = 14
    for i in range(2, len(DIAS) + 2):
        ws.column_dimensions[get_column_letter(i)].width = 30


def _cabecalho_rodape(wb):
    """Nome da instituição e data/hora de geração no cabeçalho/rodapé de impressão de cada aba
    (conforme Cadastros › Cabeçalho e rodapé). O endereço do sistema não entra."""
    from apps.relatorios.models import ConfiguracaoRelatorio, Local

    config = ConfiguracaoRelatorio.atual()
    gerado = f"Gerado em {timezone.localtime():%d/%m/%Y %H:%M}"
    for ws in wb.worksheets:
        for onde, faixa in ((Local.CABECALHO, ws.oddHeader), (Local.RODAPE, ws.oddFooter)):
            itens = config.itens(onde)
            if itens["nome"]:
                faixa.center.text = itens["nome"].replace("&", "&&")
                faixa.center.size = 10
            direita = [gerado] if itens["data_hora"] else []
            if itens["creditos"] == "DIR":
                direita.append("Teacher Clock")
            elif itens["creditos"] == "ESQ":
                faixa.left.text = "Teacher Clock"
                faixa.left.size = 8
            if direita:
                faixa.right.text = " · ".join(direita)
                faixa.right.size = 8


def exportar_grade(grade) -> bytes:
    aulas = list(Aula.objects.filter(grade=grade).select_related(
        "atribuicao__disciplina", "turma__curso", "professor", "laboratorio", "horario"))
    # O tempo extra (excepcional) só entra nos quadros se alguma aula da grade usa ele.
    em_uso = {a.horario_id for a in aulas}
    horarios = [h for h in HorarioAula.objects.order_by("inicio") if not h.extra or h.id in em_uso]
    wb = Workbook()
    usados = set()

    # Lista de aulas
    ws = wb.active
    ws.title = _nome_aba("Aulas", usados)
    ws.append([f"{grade.semestre} – {grade.nome} ({grade.get_status_display()})"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append(["Dia", "Tempo", "Início", "Fim", "Turma", "Curso", "Disciplina", "Docente", "Laboratório", "Travada"])
    for c in ws[2]:
        c.font, c.fill = Font(bold=True), CABECALHO
    for a in sorted(aulas, key=lambda a: (str(a.turma), a.dia, a.horario.inicio)):
        ws.append([a.get_dia_display(), a.horario.chave, a.horario.inicio.strftime("%H:%M"),
                   a.horario.fim.strftime("%H:%M"), str(a.turma), a.turma.curso.nome,
                   a.atribuicao.disciplina.nome, a.professor.nome, a.laboratorio.sigla if a.laboratorio else "",
                   "sim" if a.fixada else ""])
    for col, larg in zip("ABCDEFGHIJ", (10, 7, 8, 8, 12, 30, 40, 30, 12, 8)):
        ws.column_dimensions[col].width = larg
    ws.freeze_panes = "A3"

    # Grupos de reservas de horário com docente (ex.: Inglês Nível 1 – Grupo A): aparecem na turma e no docente.
    from apps.horarios.models import grupos_do_semestre

    reservas_grupos = grupos_do_semestre(grade.semestre)
    turmas_semestre = list(grade.semestre.turmas.select_related("curso"))
    reserva_turma = defaultdict(dict)    # turma -> {(dia, horario_id): texto}
    reserva_docente = defaultdict(list)  # professor -> [(dia, horario_id, texto)]
    for g in reservas_grupos:
        r = g.regra
        dias = [d.value for d in DIAS] if r.dia is None else [r.dia]
        posicoes = [(d, h.id) for d in dias for h in r.horarios.all()]
        for pos in posicoes:
            reserva_docente[g.professor].append((*pos, f"[Reserva] {r.descricao} – {g.nome}"))
        for t in turmas_semestre:
            if r.atinge_turma(t.id, t.curso_id):
                for pos in posicoes:
                    reserva_turma[t][pos] = f"[Reserva] {r.texto_reserva}"

    # Uma aba por turma
    por_turma = defaultdict(list)
    for a in aulas:
        por_turma[a.turma].append(a)
    for turma in sorted(por_turma, key=lambda t: (t.curso.sigla, t.etapa, t.identificador)):
        ws = wb.create_sheet(_nome_aba(turma, usados))
        turnos = set(turma.curso.turnos)
        celulas = defaultdict(list)
        for a in por_turma[turma]:
            lab = f"\n{a.laboratorio.sigla}" if a.laboratorio else ""
            celulas[(a.dia, a.horario_id)].append(f"{a.atribuicao.disciplina.nome}\n{a.professor.nome}{lab}")
        for pos, texto in reserva_turma.get(turma, {}).items():
            celulas[pos].append(texto)
        titulo = f"{turma} – {turma.curso.nome}" + (f" · Sala: {turma.sala}" if turma.sala else "")
        _bloco(ws, 1, titulo, [h for h in horarios if h.turno in turnos], celulas)
        _larguras(ws)

    # Docentes e laboratórios: quadros empilhados em uma aba cada
    for titulo, chave, rotulo in (
        ("Docentes", lambda a: a.professor, lambda a: f"{a.atribuicao.disciplina.nome}\n{a.turma}"
         + _local(a)),
        ("Laboratórios", lambda a: a.laboratorio, lambda a: f"{a.atribuicao.disciplina.nome}\n{a.turma}\n{a.professor.nome}"),
    ):
        grupos = defaultdict(list)
        for a in aulas:
            k = chave(a)
            if k is not None:
                grupos[k].append(a)
        if titulo == "Laboratórios":
            for at in AtividadeLaboratorio.objects.filter(semestre=grade.semestre).select_related(
                    "laboratorio", "responsavel").prefetch_related("horarios"):
                grupos.setdefault(at.laboratorio, [])
        else:
            for prof in reserva_docente:
                grupos.setdefault(prof, [])
        if not grupos:
            continue
        ws = wb.create_sheet(_nome_aba(titulo, usados))
        linha = 1
        for k in sorted(grupos, key=str):
            celulas = defaultdict(list)
            for a in grupos[k]:
                celulas[(a.dia, a.horario_id)].append(rotulo(a))
            if titulo == "Laboratórios":
                for at in k.atividades.filter(semestre=grade.semestre).prefetch_related("horarios"):
                    for h in at.horarios.all():
                        celulas[(at.dia, h.id)].append(f"[Atividade] {at.descricao}\n{at.nome_responsavel}")
            else:
                for dia, hid, texto in reserva_docente.get(k, []):
                    celulas[(dia, hid)].append(texto)
            usados_turnos = {h.turno for h in horarios if any((d.value, h.id) in celulas for d in DIAS)}
            linha = _bloco(ws, linha, str(k), [h for h in horarios if h.turno in usados_turnos], celulas)
        _larguras(ws)

    _cabecalho_rodape(wb)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
