"""Geração automática do horário de um semestre.

Estratégia (heurística gulosa com várias tentativas):
1. Aulas fixadas (regras de exceção e aulas travadas de uma grade base) entram primeiro.
2. As aulas restantes de cada atribuição são divididas em blocos de 2 aulas
   seguidas (aulas geminadas) e, se sobrar, um bloco de 1 aula. Disciplina de
   3 aulas vira um bloco de 3 seguidas (se não couber: 2 + 1). Com a exceção
   "aulas seguidas no mesmo dia", todas as aulas viram um bloco só (se não
   couber: blocos de 2).
3. Os blocos mais difíceis (laboratório, professor com poucos turnos
   disponíveis) são alocados primeiro, cada um na posição de menor penalidade
   que não viola nenhuma regra obrigatória. Se um bloco de 3 não couber, vira
   2 + 1; se um bloco de 2 não couber, vira 2 aulas avulsas.
4. Reparo: para cada aula que ainda não coube, tenta tirar do lugar a(s) aula(s)
   que ocupam uma posição e realocá-las em outro ponto válido.
5. Compactação: tenta eliminar tempos vagos das turmas (e, nos integrados diurnos,
   dias sem aula às 07h30 ou com menos de 4 tempos) movendo aulas da própria turma.
6. Repete com ordens diferentes e fica com a melhor tentativa
   (menos aulas pendentes; depois, menos tempos vagos; depois, menor penalidade).

O que não couber vira "pendência" para a Direção de Ensino ajustar à mão.
"""
from __future__ import annotations

import random
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from django.db import transaction

from apps.cadastros.choices import DiaSemana
from apps.cadastros.models import Atribuicao
from apps.horarios.models import Aula, GradeHorario

from .contexto import DIAS, Contexto, Demanda, Fixacao, carregar_contexto
from .premissas import OBRIGATORIA, POR_CODIGO, PREMISSAS, rotulos
from .restricoes import Estado, avaliar_integrados, avaliar_tempos_vagos, diagnosticar, listar_quebras


PASSADAS_REPARO = 3
PASSADAS_COMPACTACAO = 3
PROFUNDIDADE_REPARO_FINAL = 2  # cadeia de até 3 trocas ao reparar a melhor tentativa

MAX_SUGESTOES = 5
TENTATIVAS_SUGESTAO = 15  # por premissa afrouxada

# Recebe (feitas, total) e, opcionalmente, o texto da etapa.
Progresso = Callable[..., None]


@dataclass
class Bloco:
    demanda: Demanda
    tamanho: int
    usa_lab: bool


@dataclass
class ResultadoGeracao:
    estado: Estado
    pendencias: list[str] = field(default_factory=list)
    penalidade: int = 0
    tentativa: int = 0
    log: list[str] = field(default_factory=list)
    tempos_vagos: int = 0
    blocos_pendentes: list = field(default_factory=list)
    fixacoes_falhas: list[str] = field(default_factory=list)
    quebras: list = field(default_factory=list)  # só nas sugestões (premissas afrouxadas)
    relaxadas: tuple = ()
    tres_partidos: list = field(default_factory=list)  # disciplinas de 3 tempos com aulas do dia separadas
    integrados: list = field(default_factory=list)  # turmas integradas diurnas fora da premissa "integrado_dia"

    @property
    def pontuacao(self):
        return (len(self.pendencias) + len(self.fixacoes_falhas) + len(self.tres_partidos),
                self.tempos_vagos + len(self.integrados),
                len(self.quebras),
                self.penalidade)

    @property
    def viola_obrigatorias(self) -> bool:
        return bool(self.pendencias or self.tempos_vagos or self.fixacoes_falhas or self.tres_partidos
                    or self.integrados)


def dividir_em_blocos(d: Demanda, ja_alocadas: int = 0, ja_lab: int = 0, juntas: bool = False) -> list[Bloco]:
    restantes_lab = max(d.aulas_lab - ja_lab, 0)
    restantes = max(d.aulas - ja_alocadas, 0)
    restantes_lab = min(restantes_lab, restantes)
    blocos = []
    for qtd, usa_lab in ((restantes_lab, True), (restantes - restantes_lab, False)):
        if ((d.aulas == 3 and qtd == d.aulas) or juntas) and qtd > 1:
            # 3 aulas, ou exceção "aulas seguidas no mesmo dia": um bloco só.
            blocos.append(Bloco(d, qtd, usa_lab))
            continue
        while qtd >= 2:
            blocos.append(Bloco(d, 2, usa_lab))
            qtd -= 2
        if qtd:
            blocos.append(Bloco(d, 1, usa_lab))
    return blocos


def _candidatos(ctx: Contexto, d: Demanda, tamanho: int):
    """Todas as posições (dia, [slots seguidos]) dentro dos turnos da turma."""
    for dia in DIAS:
        for turno in ctx.turnos_turma.get(d.turma_id, ()):
            seq = ctx.slots_por_turno.get(turno, [])
            for i in range(len(seq) - tamanho + 1):
                trecho = seq[i:i + tamanho]
                if trecho[-1].ordem - trecho[0].ordem == tamanho - 1:
                    yield dia, trecho


def _dificuldade(ctx: Contexto, b: Bloco) -> tuple:
    disp = ctx.disponibilidade.get(b.demanda.professor_id)
    turnos_disponiveis = len(disp) if disp is not None else 15
    return (not b.usa_lab, turnos_disponiveis, -b.tamanho, -b.demanda.aulas)


def _alocar_fixacoes(ctx: Contexto, estado: Estado, fixacoes: list[Fixacao], log: list[str]):
    """Coloca as aulas fixadas. Devolve quantas aulas (e de laboratório) cada atribuição já tem."""
    feitas, feitas_lab = Counter(), Counter()
    # Grade manual primeiro: é obedecida exatamente como foi montada.
    for f in sorted(fixacoes, key=lambda f: not f.forcada):
        d = ctx.demandas.get(f.atribuicao_id)
        if d is None:
            log.append(f"Fixação não aplicada ({f.origem}): disciplina sem docente ou de outro semestre.")
            continue
        slots = [ctx.slots[s] for s in f.slot_ids]
        if f.forcada:
            problemas = estado.impedimentos(d, f.dia, slots, f.usa_lab, checar_preferencia=False)
            choques = [p for p in problemas if not p.pode_forcar]
            if choques:
                log.append(f"Aula manual não aplicada ({f.origem}) – {d.descricao}: "
                           + "; ".join(p.mensagem for p in choques))
                continue
            if problemas:
                log.append(f"Aula manual mantida como foi colocada ({f.origem}) – {d.descricao}, apesar de: "
                           + "; ".join(p.mensagem for p in problemas) + ".")
            estado.alocar(d, f.dia, slots, f.usa_lab, fixada=True)
            feitas[d.atribuicao_id] += len(slots)
            if f.usa_lab:
                feitas_lab[d.atribuicao_id] += len(slots)
            continue
        # A Direção pode fixar fora das preferências do professor; as demais regras valem.
        problemas = estado.impedimentos(d, f.dia, slots, f.usa_lab, checar_preferencia=False)
        if problemas:
            log.append(f"Fixação não aplicada ({f.origem}) – {d.descricao}: "
                       + "; ".join(p.mensagem for p in problemas))
            continue
        estado.alocar(d, f.dia, slots, f.usa_lab, fixada=True)
        feitas[d.atribuicao_id] += len(slots)
        if f.usa_lab:
            feitas_lab[d.atribuicao_id] += len(slots)
    return feitas, feitas_lab


def _melhor_posicao(ctx, estado, bloco, rng):
    melhor, melhor_custo = None, None
    for dia, slots in _candidatos(ctx, bloco.demanda, bloco.tamanho):
        if not estado.pode_alocar(bloco.demanda, dia, slots, bloco.usa_lab):
            continue
        custo = estado.penalidade(bloco.demanda, dia, slots, bloco.usa_lab) + rng.random()  # desempate aleatório
        if melhor_custo is None or custo < melhor_custo:
            melhor, melhor_custo = (dia, slots), custo
    return melhor


def _restaurar(ctx: Contexto, estado: Estado, antes: set):
    """Volta o estado ao conjunto de aulas `antes` (desfaz as mudanças de um reparo que não deu certo)."""
    atuais = set(estado.alocacoes)
    for a in atuais - antes:
        estado.desalocar(a)
    for a in antes - atuais:
        estado.alocar(a.demanda, a.dia, [ctx.slots[a.slot_id]], a.laboratorio_id is not None, a.fixada)


def _reparar(ctx: Contexto, estado: Estado, bloco: Bloco, rng: random.Random, profundidade: int = 0) -> bool:
    """Encaixa uma aula pendente tirando do lugar as aulas que ocupam a posição
    (turma, professor ou laboratório) e realocando-as em outro ponto válido.
    Com `profundidade` > 0, uma aula tirada do lugar que não tenha para onde ir é
    reparada do mesmo jeito (cadeia de trocas)."""
    d = bloco.demanda
    opcoes = list(_candidatos(ctx, d, 1))
    rng.shuffle(opcoes)
    for dia, slots in opcoes:
        bloqueadoras = estado.bloqueadores(d, dia, slots[0], bloco.usa_lab)
        if not bloqueadoras or any(a.fixada or estado.partiria_sequencia(a) for a in bloqueadoras):
            continue
        antes = set(estado.alocacoes)
        for a in bloqueadoras:
            estado.desalocar(a)
        if estado.pode_alocar(d, dia, slots, bloco.usa_lab):
            estado.alocar(d, dia, slots, bloco.usa_lab)
            if all(_recolocar(ctx, estado, a, rng, profundidade) for a in bloqueadoras):
                return True
        _restaurar(ctx, estado, antes)  # não deu: desfaz tudo e tenta a próxima posição
    return False


def _recolocar(ctx: Contexto, estado: Estado, a, rng: random.Random, profundidade: int) -> bool:
    usa_lab = a.laboratorio_id is not None
    bloco = Bloco(a.demanda, 1, usa_lab)
    pos = _melhor_posicao(ctx, estado, bloco, rng)
    if pos is not None:
        estado.alocar(a.demanda, pos[0], pos[1], usa_lab)
        return True
    return profundidade > 0 and _reparar(ctx, estado, bloco, rng, profundidade - 1)


def _uma_tentativa(ctx: Contexto, fixacoes: list[Fixacao], rng: random.Random, numero: int) -> ResultadoGeracao:
    estado = Estado(ctx)
    log: list[str] = []
    feitas, feitas_lab = _alocar_fixacoes(ctx, estado, fixacoes, log)

    blocos = []
    for d in ctx.demandas.values():
        blocos.extend(dividir_em_blocos(d, feitas[d.atribuicao_id], feitas_lab[d.atribuicao_id],
                                        juntas=d.atribuicao_id in ctx.aulas_juntas))
    rng.shuffle(blocos)
    blocos.sort(key=lambda b: _dificuldade(ctx, b))

    pendentes = []
    fila = list(blocos)
    while fila:
        bloco = fila.pop(0)
        posicao = _melhor_posicao(ctx, estado, bloco, rng)
        if posicao:
            estado.alocar(bloco.demanda, posicao[0], posicao[1], bloco.usa_lab)
        elif bloco.tamanho >= 3:
            # Não coube inteiro: blocos de 2 (e 1 se sobrar). Ex.: 3 → 2 + 1; 4 → 2 + 2.
            partes = [2] * (bloco.tamanho // 2) + [1] * (bloco.tamanho % 2)
            fila[0:0] = [Bloco(bloco.demanda, n, bloco.usa_lab) for n in partes]
        elif bloco.tamanho > 1:
            fila[0:0] = [Bloco(bloco.demanda, 1, bloco.usa_lab) for _ in range(bloco.tamanho)]
        else:
            pendentes.append(bloco)

    for _ in range(PASSADAS_REPARO):
        if not pendentes:
            break
        pendentes = [b for b in pendentes if not _reparar(ctx, estado, b, rng)]
    return _finalizar(ctx, estado, pendentes, log, numero)


def _finalizar(ctx: Contexto, estado: Estado, pendentes: list, log: list[str], numero: int) -> ResultadoGeracao:
    pendencias = [f"Sem posição válida para 1 aula de {b.demanda.descricao}" for b in pendentes]
    falhas = [linha for linha in log if linha.startswith("Fixação não aplicada")]
    manuais = [linha for linha in log if linha.startswith("Aula manual não aplicada")]

    _compactar(ctx, estado)
    _reduzir_quebras(ctx, estado)
    vagos = sum(len(v) for v in estado.vagos_excedentes().values())
    quebras = []
    if ctx.relaxadas:
        # Sugestões: o que descumpre uma premissa afrouxada vira "quebra" e não impede o horário.
        quebras = listar_quebras(estado, ctx.relaxadas, falhas)
        if "fixacoes" in ctx.relaxadas:
            falhas = []
        if "janelas" in ctx.relaxadas:
            vagos = 0
    falhas += manuais  # a grade manual nunca é afrouxada
    nome_dia = dict(DiaSemana.choices)
    partidos = [f"{d.descricao}: aulas de {nome_dia[dia]} não ficaram seguidas (disciplina de 3 tempos)."
                for d, dia in estado.tres_tempos_partidos()]
    if "noturno_juntas" not in ctx.relaxadas:
        partidos += [f"{d.descricao}: os tempos não ficaram juntos no mesmo dia (curso noturno)."
                     for d, _pos in estado.noturnas_partidas()]
    integrados = [] if "integrado_dia" in ctx.relaxadas else [o.mensagem for o in avaliar_integrados(estado)]
    return ResultadoGeracao(estado, pendencias, estado.penalidade_total(), numero, log, vagos, pendentes, falhas,
                            quebras, tres_partidos=partidos, integrados=integrados)


def _preencher_vago(ctx: Contexto, estado: Estado, turma_id: int, dia: int, slot) -> bool:
    """Move para o tempo livre a aula da turma que mais reduz os problemas da turma
    (tempos vagos não permitidos e, nos integrados diurnos, dias fora da premissa "integrado_dia")."""
    antes = estado.problemas_turma(turma_id)
    melhor = None
    candidatas = [a for a in estado.alocacoes
                  if a.demanda.turma_id == turma_id and not a.fixada and not estado.partiria_sequencia(a)]
    for a in candidatas:
        usa_lab = a.laboratorio_id is not None
        origem = ctx.slots[a.slot_id]
        estado.desalocar(a)
        if estado.pode_alocar(a.demanda, dia, [slot], usa_lab):
            custo = estado.penalidade(a.demanda, dia, [slot], usa_lab)
            nova = estado.alocar(a.demanda, dia, [slot], usa_lab)[0]
            depois = estado.problemas_turma(turma_id)
            estado.desalocar(nova)
            if depois < antes and (melhor is None or (depois, custo) < melhor[0]):
                melhor = ((depois, custo), a)
        estado.alocar(a.demanda, a.dia, [origem], usa_lab, a.fixada)
    if melhor is None:
        return False
    a = melhor[1]
    atual = next(x for x in estado.alocacoes
                 if x.demanda is a.demanda and x.dia == a.dia and x.slot_id == a.slot_id)
    estado.desalocar(atual)
    estado.alocar(a.demanda, dia, [slot], a.laboratorio_id is not None)
    return True


def _reduzir_quebras(ctx: Contexto, estado: Estado):
    """Sugestões: tenta levar cada aula que quebra uma premissa afrouxada para uma posição que não
    quebre nada, sem criar tempo vago não permitido na turma."""
    if not ctx.relaxadas:
        return
    for a in list(estado.alocacoes):
        if a.fixada or a not in estado.alocacoes or estado.partiria_sequencia(a):
            continue
        usa_lab = a.laboratorio_id is not None
        origem = ctx.slots[a.slot_id]
        if not estado.quebras_na_posicao(a.demanda, a.dia, [origem], usa_lab):
            continue
        turma = a.demanda.turma_id
        vagos_antes = len(estado.vagos_excedentes_turma(turma))
        estado.desalocar(a)
        melhor = None
        for dia, slots in _candidatos(ctx, a.demanda, 1):
            if not estado.pode_alocar(a.demanda, dia, slots, usa_lab) \
                    or estado.quebras_na_posicao(a.demanda, dia, slots, usa_lab):
                continue
            custo = estado.penalidade(a.demanda, dia, slots, usa_lab)
            nova = estado.alocar(a.demanda, dia, slots, usa_lab)[0]
            vagos = len(estado.vagos_excedentes_turma(turma))
            estado.desalocar(nova)
            if vagos <= vagos_antes and (melhor is None or (vagos, custo) < melhor[0]):
                melhor = ((vagos, custo), dia, slots)
        if melhor:
            estado.alocar(a.demanda, melhor[1], melhor[2], usa_lab)
        else:
            estado.alocar(a.demanda, a.dia, [origem], usa_lab)


def _alvos_integrado(estado: Estado, turma_id: int, dias) -> list:
    """Tempos livres a preencher num dia irregular de integrado diurno: 07h30 primeiro, depois os demais em ordem."""
    m1 = estado.primeiro_tempo()
    alvos = []
    for dia, _n, comeca in dias:
        livres = [s for s in estado.dia_da_turma(turma_id, dia) if (turma_id, dia, s.id) not in estado.ocup_turma]
        if not comeca:
            alvos.append((dia, m1))
        alvos += [(dia, s) for s in livres if s.id != m1.id]
    return alvos


def _compactar(ctx: Contexto, estado: Estado):
    """Tenta eliminar os tempos vagos não permitidos das turmas e os dias fora da premissa dos integrados."""
    for _ in range(PASSADAS_COMPACTACAO):
        alvos = {t: list(v) for t, v in estado.vagos_excedentes().items()}
        for turma_id, dias in estado.integrados_irregulares().items():
            alvos.setdefault(turma_id, []).extend(_alvos_integrado(estado, turma_id, dias))
        if not alvos:
            return
        melhorou = False
        for turma_id, posicoes in alvos.items():
            for dia, slot in posicoes:
                if (turma_id, dia, slot.id) not in estado.ocup_turma:
                    melhorou |= _preencher_vago(ctx, estado, turma_id, dia, slot)
        if not melhorou:
            return


def gerar(ctx: Contexto, tentativas: int = 20, semente: int | None = None,
          fixacoes_extras: list[Fixacao] | None = None, progresso: Progresso | None = None) -> ResultadoGeracao:
    fixacoes = list(ctx.fixacoes) + list(fixacoes_extras or [])
    semente = random.randrange(1_000_000) if semente is None else semente
    melhor = None
    for n in range(1, tentativas + 1):
        resultado = _uma_tentativa(ctx, fixacoes, random.Random(semente + n), n)
        if melhor is None or resultado.pontuacao < melhor.pontuacao:
            melhor = resultado
        if progresso:
            progresso(n, tentativas)
        if not melhor.viola_obrigatorias and not melhor.quebras and melhor.penalidade == 0:
            break
    if melhor.blocos_pendentes:
        # Reparo mais profundo (cadeia de trocas) só na melhor tentativa, para não pesar no tempo.
        rng = random.Random(semente)
        pendentes = [b for b in melhor.blocos_pendentes
                     if not _reparar(ctx, melhor.estado, b, rng, PROFUNDIDADE_REPARO_FINAL)]
        melhor = _finalizar(ctx, melhor.estado, pendentes, melhor.log, melhor.tentativa)
    melhor.log = list(ctx.avisos) + melhor.log + [
        f"Semente {semente}; melhor tentativa: {melhor.tentativa} de {tentativas}.",
        f"Aulas alocadas: {len(melhor.estado.alocacoes)}; pendentes: {len(melhor.pendencias)}; "
        f"tempos vagos não permitidos: {melhor.tempos_vagos}; penalidade: {melhor.penalidade}.",
    ]
    melhor.log += [o.mensagem for o in avaliar_tempos_vagos(melhor.estado)]
    melhor.log += melhor.integrados
    return melhor


def _aplicar_grade_manual(ctx: Contexto, grade_manual) -> list[Fixacao]:
    """Fixações forçadas da grade manual; o almoço das turmas integrais segue o que foi montado à mão."""
    from .manual import almocos_da_grade_manual, fixacoes_da_grade_manual

    for turma_id, chave in almocos_da_grade_manual(grade_manual).items():
        if turma_id in ctx.almoco_turma:
            ctx.almoco_turma[turma_id] = chave
    fixacoes = fixacoes_da_grade_manual(grade_manual)
    # Disciplina noturna que a Direção separou à mão: vale o que foi montado (a premissa não se aplica a ela).
    posicoes = {}
    for f in fixacoes:
        posicoes.setdefault(f.atribuicao_id, []).extend((f.dia, s) for s in f.slot_ids)
    for atrib_id, pos in posicoes.items():
        if atrib_id not in ctx.juntas_obrigatorias:
            continue
        slots = sorted((ctx.slots[s] for _d, s in pos), key=lambda s: (s.turno, s.ordem))
        if len({d for d, _s in pos}) > 1 or not all(
                x.turno == y.turno and y.ordem == x.ordem + 1 for x, y in zip(slots, slots[1:])):
            ctx.juntas_obrigatorias.discard(atrib_id)
            ctx.avisos.append(f"{ctx.demandas[atrib_id].descricao}: o horário manual separou os tempos; vale o que "
                              "foi montado à mão (premissa “tempos juntos nos cursos noturnos” não aplicada a ela).")
    # Excedente (mais aulas manuais que as da disciplina) não entra.
    ctx.avisos.append(f"Horário manual '{grade_manual.nome}': {len(fixacoes)} aula(s) mantida(s) travada(s) "
                      "exatamente onde foram colocadas; o gerador completou o restante.")
    return fixacoes


def fixacoes_da_grade(grade: GradeHorario) -> list[Fixacao]:
    """Aulas marcadas como fixadas numa grade existente (para gerar de novo mantendo-as)."""
    return [
        Fixacao(a.atribuicao_id, a.dia, [a.horario_id], a.laboratorio_id is not None,
                origem=f"aula travada da grade '{grade.nome}'")
        for a in grade.aulas.filter(fixada=True)
    ]


class GeracaoInviavel(Exception):
    """Nenhuma tentativa conseguiu cumprir todas as regras obrigatórias: o horário é descartado."""

    def __init__(self, motivos: list[str], tentativas: int | None = None, lote=None, sugestoes: int = 0):
        self.motivos = motivos
        self.tentativas = tentativas
        self.lote = lote  # lote das sugestões salvas (None = nenhuma)
        self.sugestoes = sugestoes
        super().__init__("\n".join(motivos))


def _motivos(ctx: Contexto, r: ResultadoGeracao) -> list[str]:
    motivos = list(r.fixacoes_falhas)
    for b in r.blocos_pendentes:
        motivos.append(f"Sem posição para 1 aula de {b.demanda.descricao}. "
                       + diagnosticar(r.estado, b.demanda, b.usa_lab))
    motivos += [o.mensagem for o in avaliar_tempos_vagos(r.estado)]
    motivos += r.tres_partidos
    motivos += r.integrados
    return motivos


def gerar_e_salvar(semestre, nome: str, usuario=None, tentativas: int = 20, semente: int | None = None,
                   grade_base: GradeHorario | None = None, desativadas=(), grade_manual=None,
                   alocar_docentes: bool = False, progresso: Progresso | None = None) -> GradeHorario:
    # Sem transação única: o progresso precisa ser gravado (e lido por outra conexão) durante a geração.
    from .validador import ERRO, validar_cadastros

    log_inicial = []
    alocacao = None
    if alocar_docentes:
        from apps.cadastros.services.alocacao_docentes import alocar_docentes as alocar

        alocacao = alocar(semestre)
        log_inicial = alocacao.linhas()
    try:
        ctx = carregar_contexto(semestre, desativadas)
        # Regra obrigatória que não depende da grade (carga máxima do perfil RAD): nem tenta gerar.
        erros = [v.mensagem for v in validar_cadastros(ctx) if v.nivel == ERRO]
        if erros:
            raise GeracaoInviavel(erros)
        extras = _aplicar_grade_manual(ctx, grade_manual) if grade_manual else []
        extras += fixacoes_da_grade(grade_base) if grade_base else []
        resultado = gerar(ctx, tentativas=tentativas, semente=semente, fixacoes_extras=extras, progresso=progresso)
        motivos = []
        if resultado.viola_obrigatorias:
            motivos = _motivos(ctx, resultado)
            sugestoes = buscar_sugestoes(ctx, tentativas, extras, progresso)
            if sugestoes and not sugestoes[0].quebras:
                # A busca ampliada achou um horário que cumpre tudo: é um horário normal, não sugestão.
                resultado = sugestoes[0]
                afrouxadas = "; ".join(rotulos(resultado.relaxadas))
                resultado.log.append(
                    f"Horário encontrado na busca ampliada, com a premissa “{afrouxadas}” afrouxada durante a "
                    "montagem. Conferência final: ela é cumprida em todas as aulas (0 pontos de quebra).")
                sugestoes = []
        if resultado.viola_obrigatorias:
            lote = _salvar_sugestoes(semestre, nome, usuario, ctx, sugestoes,
                                     log_inicial + ["Por que não houve horário cumprindo tudo:"] + motivos
                                     ) if sugestoes else None
            raise GeracaoInviavel(motivos, tentativas, lote, len(sugestoes))
    except GeracaoInviavel as e:
        if alocacao and not e.lote:  # nada é salvo: desfaz também a alocação automática de docentes
            Atribuicao.objects.filter(pk__in=alocacao.ids).update(professor=None)
        raise
    if ctx.desativadas:
        log_inicial.append("Premissas desmarcadas: " + "; ".join(rotulos(sorted(ctx.desativadas))) + ".")

    with transaction.atomic():
        return _salvar(semestre, nome, usuario, ctx, resultado, log_inicial,
                       premissas_afrouxadas=list(resultado.relaxadas))


def buscar_sugestoes(ctx: Contexto, tentativas: int, extras=(), progresso: Progresso | None = None,
                     semente: int | None = None) -> list[ResultadoGeracao]:
    """Quando nenhum horário cumpre todas as premissas: afrouxa, uma por vez, as premissas do grupo
    "Obrigatórias, se marcadas" (viram penalidade alta, quebradas só onde não houver saída) e
    devolve até MAX_SUGESTOES horários completos, os com menos quebras primeiro."""
    base = random.randrange(1_000_000) if semente is None else semente
    candidatas = [p.codigo for p in PREMISSAS if p.desativavel and p.tipo == OBRIGATORIA and ctx.ativa(p.codigo)]
    n_tent = max(5, min(tentativas, TENTATIVAS_SUGESTAO))
    viaveis: list[ResultadoGeracao] = []
    vistos = set()

    def tentar(relaxadas, sem):
        r = gerar(replace(ctx, relaxadas=frozenset(relaxadas)), tentativas=n_tent, semente=sem,
                  fixacoes_extras=list(extras))
        assinatura = frozenset((a.demanda.atribuicao_id, a.dia, a.slot_id) for a in r.estado.alocacoes)
        if r.viola_obrigatorias or assinatura in vistos:
            return None
        vistos.add(assinatura)
        r.relaxadas = tuple(relaxadas)
        viaveis.append(r)
        return r

    for i, codigo in enumerate(candidatas):
        if progresso:
            progresso(i, len(candidatas), f"Buscando sugestões: afrouxando “{POR_CODIGO[codigo].rotulo}” "
                                          f"({i + 1} de {len(candidatas)})")
        r = tentar([codigo], base + 1000 * (i + 1))
        if r is not None and not r.quebras:
            return [r]  # cumpre todas as premissas: não precisa de sugestões
    if not viaveis and candidatas:
        if progresso:
            progresso(0, 1, "Buscando sugestões: afrouxando todas as premissas do grupo")
        tentar(candidatas, base + 99_000)
    # Menos de 5? Outras versões das melhores (sementes diferentes).
    melhores = sorted(viaveis, key=lambda r: (len(r.quebras), r.penalidade))[:3]
    limite = 3 * MAX_SUGESTOES
    extra = 0
    while melhores and len(viaveis) < MAX_SUGESTOES and extra < limite:
        r = melhores[extra % len(melhores)]
        extra += 1
        if progresso:
            progresso(extra, limite, "Buscando sugestões: outras versões das melhores opções")
        tentar(r.relaxadas, base + 50_000 + extra)
    viaveis.sort(key=lambda r: (len(r.quebras), r.penalidade))
    return viaveis[:MAX_SUGESTOES]


def _salvar_sugestoes(semestre, nome, usuario, ctx, sugestoes, log_inicial):
    lote = uuid.uuid4()
    with transaction.atomic():
        for i, r in enumerate(sugestoes, 1):
            quebradas = "; ".join(rotulos(sorted({q.premissa for q in r.quebras}))) or "nenhuma"
            _salvar(semestre, f"{nome} – sugestão {i}", usuario, ctx, r,
                    log_inicial + [f"Sugestão {i}: nenhuma tentativa cumpriu todas as premissas. "
                                   f"Premissa(s) quebrada(s): {quebradas} ({len(r.quebras)} ponto(s))."],
                    sugestao_lote=lote,
                    quebras=[q.como_dict(POR_CODIGO[q.premissa].rotulo) for q in r.quebras])
    return lote


def _salvar(semestre, nome, usuario, ctx, resultado, log_inicial, **extra) -> GradeHorario:
    grade = GradeHorario.objects.create(
        semestre=semestre, nome=nome, criado_por=usuario, penalidade=resultado.penalidade,
        log_geracao="\n".join(log_inicial + resultado.log + resultado.pendencias),
        premissas_desativadas=sorted(ctx.desativadas), **extra,
    )
    Aula.objects.bulk_create([
        Aula(
            grade=grade, atribuicao_id=a.demanda.atribuicao_id, turma_id=a.demanda.turma_id,
            professor_id=a.demanda.professor_id, laboratorio_id=a.laboratorio_id,
            dia=a.dia, horario_id=a.slot_id, fixada=a.fixada,
        )
        for a in resultado.estado.alocacoes
    ])
    return grade
