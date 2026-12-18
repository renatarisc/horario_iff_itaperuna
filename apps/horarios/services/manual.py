"""Grade manual: aulas colocadas à mão pela Direção, completadas depois pelo gerador.

As aulas da grade manual entram na geração como fixações *forçadas*: o gerador as coloca
primeiro, exatamente onde estão, e nunca as move (ficam travadas na grade gerada).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.db.models import Q

from apps.cadastros.choices import DiaSemana, TurnoCurso
from apps.cadastros.models import Atribuicao, PreferenciaTurno
from apps.horarios.models import AulaManual, GradeManual, HorarioAula, RegraExcecao

from .contexto import Fixacao, definir_almocos

DIAS = list(DiaSemana)
CHAVES_ALMOCO = ("M5", "T1")


@dataclass
class Resultado:
    erro: str = ""
    avisos: list[str] = field(default_factory=list)
    aula: AulaManual | None = None


def _bloqueios_gerais(semestre) -> dict[tuple[int, int], str]:
    todos = list(HorarioAula.objects.values_list("id", flat=True))
    bloqueios = {}
    regras = RegraExcecao.objects.filter(
        Q(semestre__isnull=True) | Q(semestre=semestre), ativa=True, tipo=RegraExcecao.Tipo.BLOQUEIO_GERAL,
    ).prefetch_related("horarios")
    for r in regras:
        dias = [d.value for d in DIAS] if r.dia is None else [r.dia]
        ids = [h.id for h in r.horarios.all()] or todos
        for d in dias:
            for h in ids:
                bloqueios[(d, h)] = r.descricao
    return bloqueios


def _bloqueios_turma(semestre, turma) -> dict[tuple[int, int], str]:
    """Bloqueios da turma: regras "turma sem aula" e "reserva de horário" que atinge a turma."""
    todos = list(HorarioAula.objects.values_list("id", flat=True))
    bloqueios = {}
    T = RegraExcecao.Tipo
    regras = RegraExcecao.objects.filter(
        Q(semestre__isnull=True) | Q(semestre=semestre), ativa=True,
    ).filter(
        Q(tipo=T.TURMA_INDISPONIVEL, turma_id=turma.id) | Q(tipo=T.BLOQUEIO_CURSO, cursos=turma.curso_id),
    ).distinct().prefetch_related("horarios", "cursos", "turmas", "grupos__professor")
    for r in regras:
        if r.tipo == T.BLOQUEIO_CURSO and not r.atinge_turma(turma.id, turma.curso_id):
            continue
        dias = [d.value for d in DIAS] if r.dia is None else [r.dia]
        for d in dias:
            for h in [h.id for h in r.horarios.all()] or todos:
                bloqueios[(d, h)] = r.texto_reserva
    return bloqueios


def colocar(grade: GradeManual, atribuicao: Atribuicao, dia: int, horario: HorarioAula) -> Resultado:
    """Coloca 1 tempo da atribuição na posição. Choques e excesso de aulas impedem; o resto vira aviso."""
    turma = atribuicao.turma
    disciplina = atribuicao.disciplina
    if turma.semestre_id != grade.semestre_id:
        return Resultado("A turma é de outro semestre.")
    if horario.turno not in turma.curso.turnos:
        return Resultado(f"{horario.chave} está fora do turno do curso.")
    if horario.extra and turma.curso.turno != TurnoCurso.NOTURNO:
        return Resultado("O tempo extra só pode ser usado em cursos noturnos.")
    pos = (dia, horario.id)
    motivo = _bloqueios_gerais(grade.semestre).get(pos) or _bloqueios_turma(grade.semestre, turma).get(pos)
    if motivo:
        return Resultado(f"Horário bloqueado: {motivo}.")
    aulas = AulaManual.objects.filter(grade=grade)
    if aulas.filter(turma=turma, dia=dia, horario=horario).exists():
        return Resultado("A turma já tem aula neste horário.")
    colocadas = aulas.filter(atribuicao=atribuicao)
    if colocadas.count() >= disciplina.aulas_semanais:
        return Resultado(f"{disciplina.nome} já tem todas as {disciplina.aulas_semanais} aulas colocadas.")

    prof = atribuicao.professor
    no_mesmo_horario = aulas.filter(dia=dia, horario=horario).select_related(
        "atribuicao__professor", "atribuicao__disciplina", "turma")
    if prof:
        choque = next((a for a in no_mesmo_horario if a.atribuicao.professor_id == prof.id), None)
        if choque:
            return Resultado(f"{prof.nome} já tem aula neste horário em {choque.turma} "
                             f"({choque.atribuicao.disciplina.nome}).")
        grupo = _reservas_docentes(grade.semestre, [prof.id]).get(prof.id, {}).get(f"{dia}-{horario.id}")
        if grupo:
            return Resultado(f"{prof.nome} está neste horário em {grupo} (reserva de horário).")

    lab = atribuicao.laboratorio_efetivo
    usa_lab = bool(lab) and colocadas.filter(usa_laboratorio=True).count() < atribuicao.total_aulas_laboratorio
    if usa_lab:
        outros = AulaManual.objects.filter(grade=grade, dia=dia, horario=horario, usa_laboratorio=True)
        ocupado = next((a for a in outros.select_related("atribuicao__disciplina__laboratorio", "atribuicao__laboratorio",
                                                         "turma")
                        if a.atribuicao.laboratorio_efetivo == lab), None)
        if ocupado:
            return Resultado(f"O laboratório {lab.sigla} já está ocupado neste horário por {ocupado.turma}.")

    avisos = []
    if prof:
        prefs = set(PreferenciaTurno.objects.filter(semestre=grade.semestre, professor=prof)
                    .values_list("dia", "turno"))
        if prefs and (dia, horario.turno) not in prefs:
            avisos.append(f"Fora da disponibilidade de {prof.nome}: o docente não marcou este turno.")
        regra = _indisponibilidades_docentes(grade.semestre, [prof.id]).get(prof.id, {}).get(f"{dia}-{horario.id}")
        if regra:
            avisos.append(f"{prof.nome} está indisponível neste horário pela regra: {regra}.")
        if horario.chave in CHAVES_ALMOCO:
            outra = "T1" if horario.chave == "M5" else "M5"
            if aulas.filter(atribuicao__professor=prof, dia=dia, horario__turno=outra[0],
                            horario__ordem=int(outra[1])).exists():
                avisos.append(f"{prof.nome} fica com M5 e T1 no mesmo dia (sem almoço).")
        turnos = set(aulas.filter(atribuicao__professor=prof, dia=dia).values_list("horario__turno", flat=True))
        turnos.add(horario.turno)
        if len(turnos) > 2:
            avisos.append(f"{prof.nome} fica com aulas em {len(turnos)} turnos no mesmo dia (máximo 2).")
    else:
        avisos.append("Disciplina ainda sem docente: o choque de docente será conferido na geração.")
    if usa_lab:
        avisos += _avisos_laboratorio(grade.semestre, lab, dia, horario)
    avisos += _avisos_almoco_turma(aulas, turma, horario)
    if disciplina.aulas_semanais == 3:
        avisos += _avisos_tres_tempos(colocadas, dia, horario)
    if horario.extra:
        avisos.append(f"Tempo extra ({horario.inicio:%Hh%M}–{horario.fim:%Hh%M}): aula excepcional, fora da grade "
                      "normal do noturno.")
    if turma.curso.turno == TurnoCurso.NOTURNO and colocadas.exists():
        ja = list(colocadas.select_related("horario"))
        ordens = sorted([a.horario.ordem for a in ja if a.dia == dia] + [horario.ordem])
        if any(a.dia != dia for a in ja) or ordens != list(range(ordens[0], ordens[0] + len(ordens))):
            avisos.append("Curso noturno: os tempos da disciplina deveriam ficar seguidos no mesmo dia. "
                          "Separados à mão, a geração mantém assim (a premissa não se aplica a esta disciplina).")
    aula = AulaManual.objects.create(grade=grade, atribuicao=atribuicao, dia=dia, horario=horario,
                                     usa_laboratorio=usa_lab)
    grade.save(update_fields=["atualizado_em"])
    return Resultado(avisos=avisos, aula=aula)


def _reservas_docentes(semestre, professor_ids) -> dict[int, dict[str, str]]:
    """Grupos de reservas de horário (ex.: Inglês Nível 1 – Grupo A): {professor_id: {"dia-horario_id": texto}}."""
    from apps.horarios.models import grupos_do_semestre

    resultado = defaultdict(dict)
    for g in grupos_do_semestre(semestre, professor_ids):
        dias = [d.value for d in DIAS] if g.regra.dia is None else [g.regra.dia]
        for d in dias:
            for h in g.regra.horarios.all():
                resultado[g.professor_id].setdefault(f"{d}-{h.id}", f"{g.regra.descricao} – {g.nome}")
    return resultado


def _indisponibilidades_docentes(semestre, professor_ids) -> dict[int, dict[str, str]]:
    """Regras "Professor indisponível": {professor_id: {"dia-horario_id": motivo}}."""
    todos = list(HorarioAula.objects.values_list("id", flat=True))
    resultado = defaultdict(dict)
    regras = RegraExcecao.objects.filter(
        Q(semestre__isnull=True) | Q(semestre=semestre), ativa=True, professor_id__in=professor_ids,
        tipo=RegraExcecao.Tipo.PROFESSOR_INDISPONIVEL).prefetch_related("horarios")
    for r in regras:
        dias = [d.value for d in DIAS] if r.dia is None else [r.dia]
        ids = [h.id for h in r.horarios.all()] or todos
        for d in dias:
            for h in ids:
                resultado[r.professor_id].setdefault(f"{d}-{h}", r.descricao)
    return resultado


def _avisos_laboratorio(semestre, lab, dia, horario) -> list[str]:
    from apps.horarios.models import AtividadeLaboratorio

    avisos = []
    regras = RegraExcecao.objects.filter(
        Q(semestre__isnull=True) | Q(semestre=semestre), ativa=True, laboratorio=lab,
        tipo=RegraExcecao.Tipo.LABORATORIO_INDISPONIVEL).filter(Q(dia__isnull=True) | Q(dia=dia))
    for r in regras.prefetch_related("horarios"):
        ids = {h.id for h in r.horarios.all()}
        if not ids or horario.id in ids:
            avisos.append(f"Laboratório {lab.sigla} indisponível neste horário: {r.descricao}.")
    for at in AtividadeLaboratorio.objects.filter(semestre=semestre, laboratorio=lab, dia=dia, horarios=horario):
        avisos.append(f"Laboratório {lab.sigla} tem atividade extra neste horário: {at.descricao}.")
    return avisos


def _avisos_almoco_turma(aulas, turma, horario) -> list[str]:
    """Turma integral almoça em M5 ou em T1 (o mesmo horário a semana toda)."""
    if turma.curso.turno != TurnoCurso.INTEGRAL or horario.chave not in CHAVES_ALMOCO:
        return []
    if turma.almoco == horario.chave:
        return [f"{horario.chave} é o horário de almoço cadastrado para {turma}."]
    outra = "T1" if horario.chave == "M5" else "M5"
    if aulas.filter(turma=turma, horario__turno=outra[0], horario__ordem=int(outra[1])).exists():
        return [f"{turma} fica com aulas em M5 e em T1 na semana: não sobra um horário de almoço fixo "
                "(M5 ou T1) para a turma."]
    return []


def _avisos_tres_tempos(colocadas, dia, horario) -> list[str]:
    """Disciplina de 3 tempos: os 3 seguidos no mesmo dia, ou 2 seguidos + 1 em outro dia."""
    ja = list(colocadas.select_related("horario"))
    if not ja:
        return []
    avisos = []
    dias = {a.dia for a in ja} | {dia}
    if len(dias) > 2:
        avisos.append("Disciplina de 3 tempos em 3 dias diferentes (o certo é os 3 juntos ou 2 seguidos + 1).")
    no_dia = sorted([(a.horario.turno, a.horario.ordem) for a in ja if a.dia == dia]
                    + [(horario.turno, horario.ordem)])
    if len(no_dia) > 1 and any(x[0] != y[0] or y[1] != x[1] + 1 for x, y in zip(no_dia, no_dia[1:])):
        avisos.append("Disciplina de 3 tempos com aulas no mesmo dia que não estão seguidas.")
    return avisos


def copiar_para_manual(grade_gerada, nome: str, usuario=None, turmas=None) -> GradeManual:
    """Cria um horário manual com as aulas do horário gerado (todas as turmas, ou só as informadas),
    nos mesmos dias, horários e laboratórios. O horário gerado não é alterado."""
    from django.db import transaction

    aulas = grade_gerada.aulas.all()
    if turmas is not None:
        aulas = aulas.filter(turma__in=turmas)
    with transaction.atomic():
        manual = GradeManual.objects.create(semestre=grade_gerada.semestre, nome=nome, criado_por=usuario)
        AulaManual.objects.bulk_create([
            AulaManual(grade=manual, atribuicao_id=a.atribuicao_id, turma_id=a.turma_id, dia=a.dia,
                       horario_id=a.horario_id, usa_laboratorio=a.laboratorio_id is not None)
            for a in aulas
        ])
    return manual


def fixacoes_da_grade_manual(grade: GradeManual) -> list[Fixacao]:
    return [
        Fixacao(a.atribuicao_id, a.dia, [a.horario_id], a.usa_laboratorio,
                origem=f"horário manual '{grade.nome}'", forcada=True)
        for a in grade.aulas.all()
    ]


def almocos_da_grade_manual(grade: GradeManual) -> dict[int, str]:
    """Turma integral com aula manual em M5 almoça em T1 (e vice-versa)."""
    usados = defaultdict(set)
    for turma_id, chave_turno, ordem in grade.aulas.filter(horario__turno__in="MT").values_list(
            "turma_id", "horario__turno", "horario__ordem"):
        chave = f"{chave_turno}{ordem}"
        if chave in CHAVES_ALMOCO:
            usados[turma_id].add(chave)
    return {t: ("T1" if c == {"M5"} else "M5") for t, c in usados.items() if len(c) == 1}


# ---------------------------------------------------------------------- tela
def montar_tela(grade: GradeManual, turma, mostrar_extra=False):
    """Quadro semanal da turma (linhas = tempos, colunas = dias) e as disciplinas para colocar.

    O tempo extra (excepcional, só no noturno) aparece quando pedido (+ Tempo extra) ou quando já tem aula."""
    turmas = list(grade.semestre.turmas.select_related("curso"))
    almoco = None
    if len(turma.curso.turnos) > 1:
        almoco = {**definir_almocos(turmas), **almocos_da_grade_manual(grade)}.get(turma.id)
    todas = list(AulaManual.objects.filter(grade=grade).select_related(
        "atribuicao__disciplina", "atribuicao__professor", "atribuicao__laboratorio",
        "atribuicao__disciplina__laboratorio", "horario", "turma"))
    da_turma = [a for a in todas if a.turma_id == turma.id]
    celulas = defaultdict(list)
    for a in da_turma:
        celulas[(a.dia, a.horario_id)].append(a)
    bloqueios = {**_bloqueios_gerais(grade.semestre), **_bloqueios_turma(grade.semestre, turma)}
    linhas = []
    anterior = None
    noturno = turma.curso.turno == TurnoCurso.NOTURNO
    horarios = list(HorarioAula.objects.filter(turno__in=turma.curso.turnos).order_by("inicio"))
    extras = [h for h in horarios if h.extra] if noturno else []
    extras_usados = {h.id for h in extras if any(hid == h.id for (_d, hid) in celulas)}
    horarios = [h for h in horarios if not h.extra or (noturno and (mostrar_extra or h.id in extras_usados))]
    for h in horarios:
        # Intervalo antes deste tempo: do fim do tempo anterior (mesmo turno) até o início deste.
        intervalo = (anterior.fim, h.inicio) if h.apos_intervalo and anterior and anterior.turno == h.turno \
            else None
        anterior = h
        linhas.append({
            "horario": h,
            "intervalo_antes": h.apos_intervalo,
            "intervalo": intervalo,
            "almoco": h.chave == almoco,
            "extra": h.extra,
            "celulas": [{"dia": d.value, "rotulo": d.label, "aulas": celulas.get((d.value, h.id), []),
                         "bloqueio": bloqueios.get((d.value, h.id))} for d in DIAS],
        })

    atribuicoes = list(Atribuicao.objects.filter(turma=turma).select_related(
        "disciplina__laboratorio", "laboratorio", "professor").order_by("disciplina__nome"))
    colocadas = Counter(a.atribuicao_id for a in da_turma)
    # Onde cada docente já está ocupado (em outras turmas desta grade manual), para a tela avisar.
    ocupado_prof = defaultdict(list)
    for a in todas:
        if a.turma_id != turma.id and a.atribuicao.professor_id:
            ocupado_prof[a.atribuicao.professor_id].append(
                {"pos": f"{a.dia}-{a.horario_id}", "texto": f"{a.turma} · {a.atribuicao.disciplina.nome}"})
    # Disponibilidade (preferências de turno) de cada docente: None = não preencheu (disponível em tudo).
    disponivel = {}
    for prof_id, d, t in PreferenciaTurno.objects.filter(
            semestre=grade.semestre, professor_id__in={at.professor_id for at in atribuicoes if at.professor_id}
    ).values_list("professor_id", "dia", "turno"):
        disponivel.setdefault(prof_id, []).append(f"{d}-{t}")
    regras_prof = _indisponibilidades_docentes(grade.semestre, {at.professor_id for at in atribuicoes})
    # Grupos de reservas (ex.: Inglês Nível 1 – Grupo A): o docente está ocupado, como numa aula.
    for prof_id, posicoes in _reservas_docentes(grade.semestre, {at.professor_id for at in atribuicoes}).items():
        ocupado_prof[prof_id] += [{"pos": pos, "texto": texto} for pos, texto in posicoes.items()]
    disciplinas = []
    for at in atribuicoes:
        lab = at.laboratorio_efetivo
        disciplinas.append({
            "atribuicao": at,
            "colocadas": colocadas[at.id],
            "total": at.disciplina.aulas_semanais,
            "completa": colocadas[at.id] >= at.disciplina.aulas_semanais,
            "laboratorio": lab,
            "ocupado": ocupado_prof.get(at.professor_id, []),
            "disponivel": disponivel.get(at.professor_id) if at.professor_id else None,
            "regras": regras_prof.get(at.professor_id, {}),
        })
    return {"dias": DIAS, "linhas": linhas, "disciplinas": disciplinas, "almoco": almoco,
            "extras_disponiveis": extras, "extra_visivel": any(h.extra for h in horarios),
            "extra_em_uso": bool(extras_usados),
            "ocupacoes": {str(d["atribuicao"].pk): {"ocupado": d["ocupado"], "disponivel": d["disponivel"],
                                                  "regras": d["regras"]}
                          for d in disciplinas},
            "total_colocadas": len(da_turma), "total_aulas": sum(d["total"] for d in disciplinas)}
