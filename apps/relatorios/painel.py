"""Dados do painel de docentes (relatório de todos os docentes)."""
from __future__ import annotations

from collections import defaultdict

from apps.cadastros.choices import MAX_HORAS_ORIENTACAO, CategoriaPerfil
from apps.cadastros.models import AreaConhecimento, AtividadeEnsino, Atribuicao, Professor, SemestreLetivo

# Paleta categórica (ordem fixa; validada para fundo claro). Cor acompanha o docente, não a posição.
CORES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
MAX_SERIES = len(CORES)


def comparacao_por_area(cargas, area_id=None):
    """Docentes de cada área com as aulas na grade, do maior para o menor."""
    areas = AreaConhecimento.objects.order_by("nome")
    if area_id:
        areas = areas.filter(pk=area_id)
    por_prof = {c["professor"].id: c for c in cargas}
    grupos = []
    for area in areas.prefetch_related("professores"):
        itens = [por_prof[p.id] for p in area.professores.all() if p.id in por_prof]
        if not itens:
            continue
        itens.sort(key=lambda c: (-c["aulas"], c["professor"].nome_ordem))
        maximo = max(max(c["aulas"] for c in itens), 1)
        media = sum(c["aulas"] for c in itens) / len(itens)
        grupos.append({
            "area": area,
            "media": media,
            "media_pct": media / maximo * 100,
            "itens": [{**c, "pct": c["aulas"] / maximo * 100} for c in itens],
        })
    return grupos


def cargas_por_semestre():
    """{professor_id: {semestre_id: carga}} com aulas atribuídas + atividades de ensino."""
    carga = defaultdict(lambda: defaultdict(int))
    for a in Atribuicao.objects.filter(professor__isnull=False).select_related("disciplina", "turma"):
        carga[a.professor_id][a.turma.semestre_id] += a.disciplina.aulas_semanais
    ensino = defaultdict(int)
    for at in AtividadeEnsino.objects.all():
        ensino[(at.professor_id, at.semestre_id)] += at.horas
    for (prof_id, sem_id), horas in ensino.items():
        carga[prof_id][sem_id] += min(horas, MAX_HORAS_ORIENTACAO)
    from apps.cadastros.models import SemestreLetivo
    from apps.horarios.models import horas_reservas_por_professor

    for sem in SemestreLetivo.objects.all():
        for prof_id, horas in horas_reservas_por_professor(sem).items():
            carga[prof_id][sem.id] += horas
    return carga


def evolucao(professor_ids, largura=760, altura=260):
    """Gráfico de linhas (SVG calculado no servidor) da carga por semestre dos docentes escolhidos."""
    carga = cargas_por_semestre()
    # Só semestres com algum dado (um semestre ainda vazio apareceria como queda para zero).
    com_dados = {s for por_sem in carga.values() for s, v in por_sem.items() if v}
    semestres = [s for s in SemestreLetivo.objects.order_by("ano", "semestre") if s.id in com_dados]
    todos = list(Professor.objects.filter(id__in=professor_ids).order_by("nome_ordem"))
    professores = todos[:MAX_SERIES]  # no gráfico; a tabela traz todos
    margem_e, margem_d, margem_t, margem_b = 44, 150, 16, 34
    w, h = largura - margem_e - margem_d, altura - margem_t - margem_b
    maximo = max([carga[p.id][s.id] for p in professores for s in semestres] + [4])
    maximo = int(-(-maximo // 4) * 4)  # arredonda para múltiplo de 4

    def x(i):
        return margem_e + (w / 2 if len(semestres) == 1 else i * w / (len(semestres) - 1))

    def y(v):
        return margem_t + h - v / maximo * h

    grade_y = [{"y": y(v), "valor": v} for v in range(0, maximo + 1, max(maximo // 4, 1))]
    eixo_x = [{"x": x(i), "rotulo": str(s)} for i, s in enumerate(semestres)]
    series = []
    for i, p in enumerate(professores):
        pontos = [{"x": x(j), "y": y(carga[p.id][s.id]), "valor": carga[p.id][s.id], "semestre": str(s)}
                  for j, s in enumerate(semestres)]
        series.append({
            "professor": p, "cor": CORES[i], "pontos": pontos,
            "caminho": " ".join(f"{pt['x']:.1f},{pt['y']:.1f}" for pt in pontos),
            "ultimo": pontos[-1] if pontos else None,
        })
    # Evita rótulos finais sobrepostos: espaça verticalmente em pelo menos 14px.
    ordenadas = sorted((s for s in series if s["ultimo"]), key=lambda s: s["ultimo"]["y"])
    anterior = None
    for s in ordenadas:
        s["rotulo_y"] = s["ultimo"]["y"] if anterior is None else max(s["ultimo"]["y"], anterior + 14)
        anterior = s["rotulo_y"]
    tabela = [{"professor": p, "valores": [carga[p.id][s.id] for s in semestres]} for p in todos]
    return {
        "largura": largura, "altura": altura, "semestres": semestres, "series": series, "grade_y": grade_y,
        "eixo_x": eixo_x, "x0": margem_e, "x1": margem_e + w, "y0": margem_t + h, "rotulo_x": margem_e + w + 10,
        "tabela": tabela,
    }


def ocupacoes():
    """Docentes ativos agrupados pela ocupação do perfil RAD (direção, coordenação, projetos...)."""
    profs = Professor.objects.filter(ativo=True).select_related("perfil").order_by("nome_ordem")
    grupos = {c.value: {"categoria": c.label, "codigo": c.value, "professores": [], "perfis": defaultdict(list)}
              for c in CategoriaPerfil}
    sem_perfil = []
    for p in profs:
        if p.perfil is None:
            sem_perfil.append(p)
            continue
        g = grupos[p.perfil.categoria]
        g["professores"].append(p)
        g["perfis"][p.perfil.nome].append(p)
    lista = [{**g, "perfis": sorted(g["perfis"].items())} for g in grupos.values() if g["professores"]]
    maximo = max([len(g["professores"]) for g in lista] + [len(sem_perfil), 1])
    for g in lista:
        g["pct"] = len(g["professores"]) / maximo * 100
    return {
        "grupos": lista, "sem_perfil": sem_perfil, "sem_perfil_pct": len(sem_perfil) / maximo * 100,
        "destaques": [
            ("Com projetos", len(grupos["PRJ"]["professores"])),
            ("Coordenadores", len(grupos["COO"]["professores"])),
            ("Diretores", len(grupos["DIR"]["professores"])),
            ("Stricto sensu", len(grupos["STR"]["professores"])),
        ],
        "total": len(profs),
    }
