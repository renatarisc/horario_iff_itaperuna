"""Montagem dos quadros de horário (linhas = tempos de aula, colunas = dias)."""
from collections import defaultdict

from django.db.models import Q

from apps.cadastros.choices import DiaSemana
from apps.horarios.models import AtividadeLaboratorio, Aula, HorarioAula, RegraExcecao
from apps.horarios.services.contexto import definir_almocos

DIAS = list(DiaSemana)


def _bloqueios_gerais(semestre, turma=None):
    """Posições (dia, horario_id) -> motivo, para regras de bloqueio geral
    (e, com `turma`, também as reservas de horário que a atingem e os da própria turma)."""
    todos_ids = list(HorarioAula.objects.values_list("id", flat=True))
    T = RegraExcecao.Tipo
    filtro = Q(tipo=T.BLOQUEIO_GERAL)
    if turma is not None:
        filtro |= Q(tipo=T.BLOQUEIO_CURSO, cursos=turma.curso_id) | Q(tipo=T.TURMA_INDISPONIVEL, turma=turma)
    regras = RegraExcecao.objects.filter(
        Q(semestre__isnull=True) | Q(semestre=semestre), filtro, ativa=True
    ).distinct().prefetch_related("horarios", "cursos", "turmas", "grupos__professor")
    bloqueios = {}
    for r in regras:
        if r.tipo == T.BLOQUEIO_CURSO and not r.atinge_turma(turma.id, turma.curso_id):
            continue
        dias = [d.value for d in DIAS] if r.dia is None else [r.dia]
        ids = [h.id for h in r.horarios.all()] or todos_ids
        for d in dias:
            for h in ids:
                bloqueios[(d, h)] = r.texto_reserva
    return bloqueios


def reservas_do_professor(semestre, professor) -> dict:
    """Grupos de reservas de horário do docente, no formato de `extras` do quadro: (dia, horario_id) -> [..]."""
    from apps.horarios.models import grupos_do_semestre

    extras = {}
    for g in grupos_do_semestre(semestre, [professor.id]):
        r = g.regra
        turmas = [t for t in semestre.turmas.select_related("curso") if r.atinge_turma(t.id, t.curso_id)]
        texto = {"descricao": f"{r.descricao} – {g.nome}", "tipo": "Reserva de horário",
                 "responsavel": f"{len(turmas)} turma{'s' if len(turmas) != 1 else ''}",
                 "titulo": ", ".join(str(t) for t in turmas)}
        dias = [d.value for d in DIAS] if r.dia is None else [r.dia]
        for d in dias:
            for h in r.horarios.all():
                extras.setdefault((d, h.id), []).append(texto)
    return extras


def posicoes_do_pedido(request) -> set:
    """Posições (dia, horario_id) de um problema a destacar, vindas de ?problema=dia-horario,dia-horario."""
    marcar = set()
    for item in request.GET.get("problema", "").split(","):
        dia, _, horario = item.partition("-")
        if dia.isdigit() and horario.isdigit():
            marcar.add((int(dia), int(horario)))
    return marcar


def _quadro(grade, aulas, turnos, almoco=None, extras=None, marcar=frozenset(), turma=None):
    """`extras`: (dia, horario_id) -> textos de atividades que não são aulas (ex.: atividades de laboratório).
    `marcar`: posições (dia, horario_id) de um problema, destacadas em vermelho."""
    aulas = list(aulas)
    if marcar:
        # Mostra também o turno de uma posição marcada que não tenha aula (ex.: tempo vago).
        turno_de = dict(HorarioAula.objects.filter(id__in={h for _, h in marcar}).values_list("id", "turno"))
        turnos = [t for t in "MTN" if t in set(turnos) | set(turno_de.values())]
    extras = extras or {}
    celulas = defaultdict(list)
    for a in aulas:
        celulas[(a.horario_id, a.dia)].append(a)
    bloqueios = _bloqueios_gerais(grade.semestre, turma)
    linhas = []
    anterior = None
    usados = {h for h, _d in celulas} | {h for _d, h in extras} | {h for _d, h in marcar}
    for h in HorarioAula.objects.filter(turno__in=turnos).order_by("inicio"):
        if h.extra and h.id not in usados:  # tempo extra (excepcional) só aparece quando tem aula
            continue
        # Intervalo antes deste tempo: do fim do tempo anterior (mesmo turno) até o início deste.
        intervalo = (anterior.fim, h.inicio) if h.apos_intervalo and anterior and anterior.turno == h.turno \
            else None
        anterior = h
        linhas.append({
            "horario": h,
            "extra": h.extra,
            "intervalo_antes": h.apos_intervalo,
            "intervalo": intervalo,
            "almoco": h.chave == almoco,
            "celulas": [
                {"aulas": celulas.get((h.id, d.value), []), "bloqueio": bloqueios.get((d.value, h.id)),
                 "extras": extras.get((d.value, h.id), []), "problema": (d.value, h.id) in marcar,
                 "choque": len(celulas.get((h.id, d.value), [])) + len(extras.get((d.value, h.id), [])) > 1}
                for d in DIAS
            ],
        })
    return {"dias": DIAS, "linhas": linhas, "total_aulas": len(aulas),
            "total_disciplinas": len({a.atribuicao.disciplina_id for a in aulas})}


def _aulas(grade):
    return Aula.objects.filter(grade=grade).select_related(
        "atribuicao__disciplina", "turma__curso", "professor", "laboratorio", "horario"
    )


def grade_da_turma(grade, turma, marcar=frozenset()):
    almoco = None
    if len(turma.curso.turnos) > 1:
        turmas = list(grade.semestre.turmas.select_related("curso"))
        almoco = definir_almocos(turmas).get(turma.id)
    quadro = _quadro(grade, _aulas(grade).filter(turma=turma), turma.curso.turnos, almoco, marcar=marcar,
                     turma=turma)
    quadro["titulo"] = str(turma)
    quadro["sala"] = turma.sala
    return quadro


def grade_do_professor(grade, professor, marcar=frozenset()):
    aulas = list(_aulas(grade).filter(professor=professor))
    reservas = reservas_do_professor(grade.semestre, professor)
    turno_reserva = dict(HorarioAula.objects.filter(id__in={h for _d, h in reservas}).values_list("id", "turno"))
    turnos = sorted({a.horario.turno for a in aulas} | set(turno_reserva.values()), key="MTN".index) \
        or ["M", "T", "N"]
    quadro = _quadro(grade, aulas, turnos, extras=reservas, marcar=marcar)
    quadro["titulo"] = professor.nome
    quadro["total_atividades"] = sum(len(v) for v in reservas.values())
    quadro["rotulo_atividades"] = "tempo(s) de reserva de horário"
    return quadro


def grade_dos_laboratorios(grade, laboratorios):
    """Um quadro por laboratório: aulas da grade + atividades extras do semestre."""
    laboratorios = list(laboratorios)
    atividades = {}
    for at in AtividadeLaboratorio.objects.filter(semestre=grade.semestre, laboratorio__in=laboratorios)             .select_related("responsavel").prefetch_related("horarios"):
        for h in at.horarios.all():
            atividades.setdefault(at.laboratorio_id, {}).setdefault((at.dia, h.id), []).append(
                {"descricao": at.descricao, "responsavel": at.nome_responsavel})
    todas = list(_aulas(grade).filter(laboratorio__in=laboratorios))
    quadros = []
    for lab in laboratorios:
        aulas = [a for a in todas if a.laboratorio_id == lab.id]
        extras = atividades.get(lab.id, {})
        ids = {a.horario_id for a in aulas} | {h for (_d, h) in extras}
        turnos = sorted({h.turno for h in HorarioAula.objects.filter(id__in=ids)}, key="MTN".index) or ["M", "T", "N"]
        quadro = _quadro(grade, aulas, turnos, extras=extras)
        quadro["titulo"] = f"{lab.sigla} – {lab.nome}"
        quadro["subtitulo"] = lab.get_area_prioritaria_display() or "Sem área prioritária"
        quadro["total_atividades"] = sum(len(v) for v in extras.values())
        quadros.append(quadro)
    return quadros
