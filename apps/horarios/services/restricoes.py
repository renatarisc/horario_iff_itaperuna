"""Regras do horário, aplicadas sobre um estado em memória.

* Regras OBRIGATÓRIAS (impedimentos): `Estado.impedimento()` diz por que uma
  aula não pode ir para uma posição.
* Regras DESEJÁVEIS (penalidades): `Estado.penalidade()` devolve um custo;
  o gerador procura a posição de menor custo.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from apps.cadastros.choices import ORDEM_TURNO, DiaSemana

from .contexto import DIAS, MIN_TEMPOS_INTEGRADO, Contexto, Demanda, Slot

# Aulas entre as quais não há tempo de almoço (12h10 → 12h20).
CHAVES_SEM_ALMOCO = frozenset({"M5", "T1"})
CHAVE_APOS_17H = "T6"
MAX_TURNOS_PROFESSOR_DIA = 2

# Pesos das regras desejáveis. Ajuste aqui para mudar as prioridades.
PESO_DISCIPLINA_REPETIDA_NO_DIA = 40  # 4 h/a → 2 + 2 em dias distintos
PESO_TURNOS_NAO_CONSECUTIVOS = 20     # professor de manhã e à noite
PESO_AULA_APOS_17H = 8                # tarde preferencialmente até 17h
PESO_AULAS_SEPARADAS = 15            # 2 aulas da disciplina no dia, mas não seguidas
PESO_BLOCO_CRUZA_INTERVALO = 3
PESO_JANELA_TURMA = 2                 # incentiva aulas compactas
PESO_TRES_TEMPOS_SEPARADOS = 25       # 3 h/a: preferir os 3 seguidos no mesmo dia (2 + 1 só se preciso)
PESO_JUNTAS_SEPARADAS = 40            # exceção "aulas seguidas no mesmo dia" não cumprida
PESO_QUEBRA = 1000                    # quebra de premissa afrouxada (só nas sugestões de horário)
PESO_TEMPO_VAGO = 60                  # tempo vago na turma (regra obrigatória, verificada no fim)
PESO_INTEGRADO_DIA = 50               # integrado diurno: dia com menos de 4 tempos ou sem aula às 07h30


class Codigo:
    """Códigos dos impedimentos. Os de OCUPACAO nunca podem ser forçados."""

    TURMA_OCUPADA = "turma_ocupada"
    PROFESSOR_OCUPADO = "professor_ocupado"
    LABORATORIO_OCUPADO = "laboratorio_ocupado"
    FORA_TURNO_CURSO = "fora_turno_curso"
    ALMOCO_TURMA = "almoco_turma"
    BLOQUEIO = "bloqueio"
    PREFERENCIA = "preferencia"
    TURNOS_PROFESSOR = "turnos_professor"
    ALMOCO_PROFESSOR = "almoco_professor"
    TRES_TEMPOS = "tres_tempos"
    NOTURNO_JUNTAS = "noturno_juntas"

    OCUPACAO = frozenset({TURMA_OCUPADA, PROFESSOR_OCUPADO, LABORATORIO_OCUPADO})


@dataclass(frozen=True)
class Impedimento:
    codigo: str
    mensagem: str
    premissa: str = ""  # código da premissa que gera o impedimento

    @property
    def pode_forcar(self) -> bool:
        return self.codigo not in Codigo.OCUPACAO


@dataclass(frozen=True)
class Alocacao:
    demanda: Demanda
    dia: int
    slot_id: int
    laboratorio_id: int | None
    fixada: bool


class Estado:
    def __init__(self, ctx: Contexto):
        self.ctx = ctx
        # posição -> Alocacao que a ocupa
        self.ocup_turma: dict[tuple, Alocacao] = {}
        self.ocup_prof: dict[tuple, Alocacao] = {}
        self.ocup_lab: dict[tuple, Alocacao] = {}
        self.aulas_atrib_dia: dict[int, Counter] = defaultdict(Counter)
        self.turnos_prof_dia: dict[tuple, Counter] = defaultdict(Counter)
        self.chaves_prof_dia: dict[tuple, set] = defaultdict(set)
        self.alocacoes: list[Alocacao] = []
        self._dia_turma: dict[tuple, list[Slot]] = {}

    # ------------------------------------------------------------------ regras obrigatórias
    def impedimentos(self, d: Demanda, dia: int, slots: list[Slot], usa_lab: bool,
                     checar_preferencia: bool = True) -> list[Impedimento]:
        """Regras obrigatórias violadas nesta posição (sem as premissas afrouxadas nas sugestões)."""
        todos = self._todos_impedimentos(d, dia, slots, usa_lab, checar_preferencia)
        relaxadas = self.ctx.relaxadas
        return [i for i in todos if i.premissa not in relaxadas] if relaxadas else todos

    def quebras_na_posicao(self, d: Demanda, dia: int, slots: list[Slot], usa_lab: bool) -> int:
        """Quantas premissas afrouxadas esta posição quebraria (0 fora do modo de sugestões)."""
        if not self.ctx.relaxadas:
            return 0
        return sum(1 for i in self._todos_impedimentos(d, dia, slots, usa_lab) if i.premissa in self.ctx.relaxadas)

    def _todos_impedimentos(self, d: Demanda, dia: int, slots: list[Slot], usa_lab: bool,
                            checar_preferencia: bool = True) -> list[Impedimento]:
        ctx = self.ctx
        problemas = []
        turnos_turma = ctx.turnos_turma.get(d.turma_id, ())
        almoco = ctx.almoco_turma.get(d.turma_id)
        disp = ctx.disponibilidade.get(d.professor_id)
        nome_prof = ctx.nome_professor.get(d.professor_id, "professor")

        if not ctx.ativa("almoco_turma"):
            almoco = None
        if not ctx.ativa("preferencia"):
            checar_preferencia = False
        for s in slots:
            pos = (dia, s.id)
            if s.turno not in turnos_turma:
                problemas.append(Impedimento(Codigo.FORA_TURNO_CURSO, f"{s.chave} fora do turno do curso",
                                             "turnos_curso"))
            if s.chave == almoco:
                problemas.append(Impedimento(Codigo.ALMOCO_TURMA, f"{s.chave} é o almoço da turma", "almoco_turma"))
            if pos in ctx.bloqueio_geral or pos in ctx.bloqueio_turma.get(d.turma_id, ()):
                problemas.append(Impedimento(Codigo.BLOQUEIO, f"{s.chave} bloqueado por regra de exceção",
                                             "bloqueios"))
            if pos in ctx.bloqueio_professor.get(d.professor_id, ()):
                problemas.append(Impedimento(Codigo.BLOQUEIO, f"{nome_prof} indisponível em {s.chave} (exceção)",
                                             "regras_docente"))
            if (d.turma_id, dia, s.id) in self.ocup_turma:
                problemas.append(Impedimento(Codigo.TURMA_OCUPADA, f"turma já tem aula em {s.chave}", "choques"))
            if (d.professor_id, dia, s.id) in self.ocup_prof:
                problemas.append(Impedimento(Codigo.PROFESSOR_OCUPADO, f"{nome_prof} já tem aula em {s.chave}",
                                             "choques"))
            if (grupo := ctx.reserva_professor.get(d.professor_id, {}).get(pos)):
                problemas.append(Impedimento(Codigo.PROFESSOR_OCUPADO, f"{nome_prof} está em {grupo} em {s.chave}",
                                             "choques"))
            if usa_lab and d.laboratorio_id:
                if (d.laboratorio_id, dia, s.id) in self.ocup_lab:
                    problemas.append(Impedimento(Codigo.LABORATORIO_OCUPADO, f"laboratório ocupado em {s.chave}",
                                                 "choques"))
                if pos in ctx.bloqueio_laboratorio.get(d.laboratorio_id, ()):
                    problemas.append(Impedimento(Codigo.BLOQUEIO, f"laboratório indisponível em {s.chave}",
                                                 "bloqueios"))
                if pos in ctx.bloqueio_atividade_lab.get(d.laboratorio_id, ()):
                    problemas.append(Impedimento(
                        Codigo.BLOQUEIO, f"laboratório com atividade extra em {s.chave}", "atividades_lab"))
            if checar_preferencia and disp is not None and (dia, s.turno) not in disp:
                problemas.append(Impedimento(
                    Codigo.PREFERENCIA, f"{nome_prof} não disponibilizou este turno ({s.chave})", "preferencia"))

        chave_prof = (d.professor_id, dia)
        turnos = {t for t, n in self.turnos_prof_dia[chave_prof].items() if n > 0} | {s.turno for s in slots}
        if len(turnos) > MAX_TURNOS_PROFESSOR_DIA and ctx.ativa("turnos_professor"):
            problemas.append(Impedimento(
                Codigo.TURNOS_PROFESSOR, f"{nome_prof} ficaria com mais de {MAX_TURNOS_PROFESSOR_DIA} turnos no dia",
                "turnos_professor"))
        if ctx.ativa("almoco_professor") and \
                CHAVES_SEM_ALMOCO <= (self.chaves_prof_dia[chave_prof] | {s.chave for s in slots}):
            problemas.append(Impedimento(Codigo.ALMOCO_PROFESSOR, f"{nome_prof} ficaria sem horário de almoço",
                                         "almoco_professor"))
        if d.aulas == 3 and ctx.ativa("tres_tempos"):
            dias_usados = {x for x, n in self.aulas_atrib_dia[d.atribuicao_id].items() if n}
            if dia in dias_usados and not self._encosta_na_mesma_disciplina(d, dia, slots):
                problemas.append(Impedimento(
                    Codigo.TRES_TEMPOS, "aulas da disciplina de 3 tempos no mesmo dia precisam ser seguidas",
                    "tres_tempos"))
            if dia not in dias_usados and len(dias_usados) >= 2:
                problemas.append(Impedimento(
                    Codigo.TRES_TEMPOS, "disciplina de 3 tempos ficaria em 3 dias diferentes (só 3 juntas ou 2 + 1)",
                    "tres_tempos"))
        if d.atribuicao_id in ctx.juntas_obrigatorias and ctx.ativa("noturno_juntas"):
            dias_usados = {x for x, n in self.aulas_atrib_dia[d.atribuicao_id].items() if n}
            if dias_usados and dia not in dias_usados:
                problemas.append(Impedimento(
                    Codigo.NOTURNO_JUNTAS, "curso noturno: os tempos da disciplina precisam ficar no mesmo dia",
                    "noturno_juntas"))
            elif dia in dias_usados and not self._encosta_na_mesma_disciplina(d, dia, slots):
                problemas.append(Impedimento(
                    Codigo.NOTURNO_JUNTAS, "curso noturno: os tempos da disciplina precisam ficar seguidos",
                    "noturno_juntas"))
        return problemas

    def pode_alocar(self, d: Demanda, dia: int, slots: list[Slot], usa_lab: bool) -> bool:
        return not self.impedimentos(d, dia, slots, usa_lab)

    # ------------------------------------------------------------------ regras desejáveis
    def penalidade(self, d: Demanda, dia: int, slots: list[Slot], usa_lab: bool = False) -> int:
        ativa = self.ctx.ativa
        custo = PESO_QUEBRA * self.quebras_na_posicao(d, dia, slots, usa_lab)
        por_dia = self.aulas_atrib_dia[d.atribuicao_id]
        if ativa("tres_tempos") and d.aulas == 3:
            # 3 h/a: os 3 tempos seguidos no mesmo dia; se não der, 2 seguidos + 1 em outro dia.
            dias_usados = [x for x, n in por_dia.items() if n]
            if dias_usados and dia not in dias_usados:
                custo += PESO_TRES_TEMPOS_SEPARADOS
            elif dia in dias_usados and not self._encosta_na_mesma_disciplina(d, dia, slots):
                custo += PESO_TRES_TEMPOS_SEPARADOS + PESO_AULAS_SEPARADAS
        elif d.atribuicao_id in self.ctx.aulas_juntas:
            # Exceção: todas as aulas seguidas no mesmo dia.
            dias_usados = [x for x, n in por_dia.items() if n]
            if dias_usados and dia not in dias_usados:
                custo += PESO_JUNTAS_SEPARADAS
            elif dia in dias_usados and not self._encosta_na_mesma_disciplina(d, dia, slots):
                custo += PESO_JUNTAS_SEPARADAS + PESO_AULAS_SEPARADAS
        elif d.aulas != 3 and ativa("distribuicao") and por_dia[dia]:
            custo += PESO_DISCIPLINA_REPETIDA_NO_DIA
        if ativa("turnos_consecutivos"):
            turnos = {t for t, n in self.turnos_prof_dia[(d.professor_id, dia)].items() if n > 0}
            turnos |= {s.turno for s in slots}
            if len(turnos) == 2:
                a, b = sorted(ORDEM_TURNO[t] for t in turnos)
                if b - a > 1:
                    custo += PESO_TURNOS_NAO_CONSECUTIVOS
        for i, s in enumerate(slots):
            if ativa("apos_17h") and s.chave == CHAVE_APOS_17H:
                custo += PESO_AULA_APOS_17H
            if ativa("intervalo") and i > 0 and s.apos_intervalo:
                custo += PESO_BLOCO_CRUZA_INTERVALO
        if ativa("integrado_dia") and d.turma_id in self.ctx.integrados_diurnos:
            # Negativo: favorece o 1º tempo da manhã e os dias que ainda não têm o mínimo de tempos.
            novos = {s.id for s in slots}
            custo += PESO_INTEGRADO_DIA * (self.deficit_integrado(d.turma_id, dia, novos)
                                           - self.deficit_integrado(d.turma_id, dia))
        if ativa("janelas"):
            custo += PESO_JANELA_TURMA * self._janelas_antes(d.turma_id, dia, slots[0])
            antes = len(self.tempos_vagos(d.turma_id, dia))
            depois = len(self.tempos_vagos(d.turma_id, dia, {s.id for s in slots}))
            custo += PESO_TEMPO_VAGO * (depois - antes)
        return custo

    def _encosta_na_mesma_disciplina(self, d: Demanda, dia: int, slots: list[Slot]) -> bool:
        """As aulas ficam coladas (antes ou depois, no mesmo turno) a uma aula já alocada da disciplina?"""
        seq = self.ctx.slots_por_turno.get(slots[0].turno, [])
        ordens = {s.ordem for s in slots}
        vizinhas = [s for s in seq if s.ordem in (min(ordens) - 1, max(ordens) + 1)]
        return any(
            (a := self.ocup_turma.get((d.turma_id, dia, s.id))) and a.demanda.atribuicao_id == d.atribuicao_id
            for s in vizinhas
        )

    # ------------------------------------------------------------------ disciplinas de 3 tempos
    def _slots_atrib_dia(self, d: Demanda, dia: int, sem=None) -> list[Slot]:
        ctx = self.ctx
        return sorted((ctx.slots[s] for (t, x, s), a in self.ocup_turma.items()
                       if t == d.turma_id and x == dia and a.demanda.atribuicao_id == d.atribuicao_id and a is not sem),
                      key=lambda s: (ORDEM_TURNO[s.turno], s.ordem))

    @staticmethod
    def _seguidas(seq: list[Slot]) -> bool:
        return all(x.turno == y.turno and y.ordem == x.ordem + 1 for x, y in zip(seq, seq[1:]))

    def partiria_sequencia(self, a: Alocacao) -> bool:
        """Tirar esta aula deixaria separadas as aulas do dia de uma disciplina de 3 tempos?"""
        juntas = a.demanda.atribuicao_id in self.ctx.juntas_obrigatorias and self.ctx.ativa("noturno_juntas")
        if not juntas and (a.demanda.aulas != 3 or not self.ctx.ativa("tres_tempos")):
            return False
        return not self._seguidas(self._slots_atrib_dia(a.demanda, a.dia, sem=a))

    def tres_tempos_partidos(self) -> list[tuple[Demanda, int]]:
        """(disciplina de 3 tempos, dia) com aulas no mesmo dia que não estão seguidas."""
        if not self.ctx.ativa("tres_tempos"):
            return []
        partidos = []
        for atrib_id, por_dia in self.aulas_atrib_dia.items():
            d = self.ctx.demandas[atrib_id]
            if d.aulas != 3:
                continue
            for dia, n in por_dia.items():
                if n >= 2 and not self._seguidas(self._slots_atrib_dia(d, dia)):
                    partidos.append((d, dia))
        return partidos

    def noturnas_partidas(self) -> list[tuple[Demanda, tuple]]:
        """Disciplinas de curso noturno com tempos em mais de um dia ou não seguidos: (disciplina, posições)."""
        if not self.ctx.ativa("noturno_juntas"):
            return []
        partidas = []
        for atrib_id in self.ctx.juntas_obrigatorias:
            dias = [x for x, n in self.aulas_atrib_dia.get(atrib_id, {}).items() if n]
            if not dias:
                continue
            d = self.ctx.demandas[atrib_id]
            if len(dias) > 1 or not self._seguidas(self._slots_atrib_dia(d, dias[0])):
                posicoes = tuple(sorted((x, s) for (t, x, s), a in self.ocup_turma.items()
                                        if a.demanda.atribuicao_id == atrib_id))
                partidas.append((d, posicoes))
        return partidas

    # ------------------------------------------------------------------ tempos vagos da turma
    def dia_da_turma(self, turma_id: int, dia: int) -> list[Slot]:
        """Tempos do dia em que a turma pode ter aula, em ordem (sem almoço e sem bloqueios)."""
        chave = (turma_id, dia)
        if chave not in self._dia_turma:
            ctx = self.ctx
            almoco = ctx.almoco_turma.get(turma_id) if ctx.ativa("almoco_turma") else None
            bloqueados = ctx.bloqueio_geral | ctx.bloqueio_turma.get(turma_id, set())
            self._dia_turma[chave] = [
                s for t in ctx.turnos_turma.get(turma_id, ()) for s in ctx.slots_por_turno.get(t, [])
                if s.chave != almoco and (dia, s.id) not in bloqueados
            ]
        return self._dia_turma[chave]

    def tempos_vagos(self, turma_id: int, dia: int, extras: set[int] = frozenset()) -> list[Slot]:
        """Tempos livres entre a primeira e a última aula da turma no dia (manhã + tarde juntas)."""
        lista = self.dia_da_turma(turma_id, dia)
        ocupado = [s.id in extras or (turma_id, dia, s.id) in self.ocup_turma for s in lista]
        if True not in ocupado:
            return []
        primeiro = ocupado.index(True)
        ultimo = len(ocupado) - 1 - ocupado[::-1].index(True)
        return [s for s, o in zip(lista[primeiro:ultimo + 1], ocupado[primeiro:ultimo + 1]) if not o]

    def vagos_excedentes_turma(self, turma_id: int) -> list[tuple[int, Slot]]:
        """Tempos vagos não permitidos: só se admite 1 por semana, e no horário do almoço (M5 ou T1)."""
        vagos = [(dia, s) for dia in DIAS for s in self.tempos_vagos(turma_id, dia)]
        almoco = [v for v in vagos if v[1].chave in CHAVES_SEM_ALMOCO]
        return [v for v in vagos if v not in almoco] + almoco[1:]

    def vagos_excedentes(self) -> dict[int, list[tuple[int, Slot]]]:
        if not self.ctx.ativa("janelas"):
            return {}
        turmas = {t for (t, _dia, _s) in self.ocup_turma}
        excedentes = {t: self.vagos_excedentes_turma(t) for t in turmas}
        return {t: v for t, v in excedentes.items() if v}

    # ------------------------------------------------------------------ integrados diurnos
    def primeiro_tempo(self) -> Slot | None:
        """1º tempo da manhã (07h30)."""
        seq = self.ctx.slots_por_turno.get("M") or []
        return seq[0] if seq else None

    def aulas_turma_dia(self, turma_id: int, dia: int, extras: set[int] = frozenset()) -> int:
        return sum(1 for t in self.ctx.turnos_turma.get(turma_id, ()) for s in self.ctx.slots_por_turno.get(t, [])
                   if s.id in extras or (turma_id, dia, s.id) in self.ocup_turma)

    def deficit_integrado(self, turma_id: int, dia: int, extras: set[int] = frozenset()) -> int:
        """Quanto falta no dia para a premissa "integrado_dia": tempos abaixo do mínimo + 1 se não há aula às 07h30."""
        if turma_id not in self.ctx.integrados_diurnos:
            return 0
        m1 = self.primeiro_tempo()
        sem_inicio = m1 is not None and m1.id not in extras and (turma_id, dia, m1.id) not in self.ocup_turma
        return max(MIN_TEMPOS_INTEGRADO - self.aulas_turma_dia(turma_id, dia, extras), 0) + sem_inicio

    def dias_integrado_irregulares(self, turma_id: int) -> list[tuple[int, int, bool]]:
        """(dia, tempos no dia, começa às 07h30?) dos dias que descumprem a premissa "integrado_dia"."""
        if turma_id not in self.ctx.integrados_diurnos or not self.ctx.ativa("integrado_dia"):
            return []
        m1 = self.primeiro_tempo()
        return [(dia, self.aulas_turma_dia(turma_id, dia), (turma_id, dia, m1.id) in self.ocup_turma)
                for dia in DIAS if self.deficit_integrado(turma_id, dia)]

    def integrados_irregulares(self) -> dict[int, list[tuple[int, int, bool]]]:
        if not self.ctx.ativa("integrado_dia"):
            return {}
        irregulares = {t: self.dias_integrado_irregulares(t) for t in self.ctx.integrados_diurnos}
        return {t: v for t, v in irregulares.items() if v}

    def problemas_turma(self, turma_id: int) -> int:
        """Tempos vagos não permitidos + o que falta para a premissa dos integrados diurnos (usado na compactação)."""
        total = len(self.vagos_excedentes_turma(turma_id)) if self.ctx.ativa("janelas") else 0
        if self.ctx.ativa("integrado_dia"):
            total += sum(self.deficit_integrado(turma_id, dia) for dia in DIAS)
        return total

    def _janelas_antes(self, turma_id: int, dia: int, slot: Slot) -> int:
        """Quantos tempos livres a turma teria antes desta aula no dia (incentiva aulas compactas)."""
        ctx = self.ctx
        almoco = ctx.almoco_turma.get(turma_id) if ctx.ativa("almoco_turma") else None
        livres = 0
        for t in ctx.turnos_turma.get(turma_id, ()):
            for s in ctx.slots_por_turno.get(t, []):
                if s.id == slot.id:
                    return livres
                if s.chave == almoco or (dia, s.id) in ctx.bloqueio_geral:
                    continue
                if (turma_id, dia, s.id) not in self.ocup_turma:
                    livres += 1
        return livres

    # ------------------------------------------------------------------ alteração do estado
    def alocar(self, d: Demanda, dia: int, slots: list[Slot], usa_lab: bool,
               fixada: bool = False) -> list[Alocacao]:
        lab = d.laboratorio_id if usa_lab else None
        novas = []
        for s in slots:
            a = Alocacao(d, dia, s.id, lab, fixada)
            self.ocup_turma[(d.turma_id, dia, s.id)] = a
            self.ocup_prof[(d.professor_id, dia, s.id)] = a
            if lab:
                self.ocup_lab[(lab, dia, s.id)] = a
            self.aulas_atrib_dia[d.atribuicao_id][dia] += 1
            self.turnos_prof_dia[(d.professor_id, dia)][s.turno] += 1
            self.chaves_prof_dia[(d.professor_id, dia)].add(s.chave)
            self.alocacoes.append(a)
            novas.append(a)
        return novas

    def desalocar(self, a: Alocacao):
        d, dia, s = a.demanda, a.dia, self.ctx.slots[a.slot_id]
        del self.ocup_turma[(d.turma_id, dia, s.id)]
        del self.ocup_prof[(d.professor_id, dia, s.id)]
        if a.laboratorio_id:
            del self.ocup_lab[(a.laboratorio_id, dia, s.id)]
        self.aulas_atrib_dia[d.atribuicao_id][dia] -= 1
        self.turnos_prof_dia[(d.professor_id, dia)][s.turno] -= 1
        self.chaves_prof_dia[(d.professor_id, dia)].discard(s.chave)
        self.alocacoes.remove(a)

    def bloqueadores(self, d: Demanda, dia: int, slot: Slot, usa_lab: bool) -> set[Alocacao]:
        """Aulas que ocupam a turma, o professor ou o laboratório nesta posição."""
        achadas = {
            self.ocup_turma.get((d.turma_id, dia, slot.id)),
            self.ocup_prof.get((d.professor_id, dia, slot.id)),
            self.ocup_lab.get((d.laboratorio_id, dia, slot.id)) if usa_lab and d.laboratorio_id else None,
        }
        achadas.discard(None)
        return achadas

    def penalidade_total(self) -> int:
        return sum(o.custo for o in avaliar_desejaveis(self))


_MOTIVO = {
    Codigo.TURMA_OCUPADA: "a turma já tem outra aula",
    Codigo.PROFESSOR_OCUPADO: "o docente já tem aula em outra turma",
    Codigo.LABORATORIO_OCUPADO: "o laboratório está ocupado",
    Codigo.ALMOCO_TURMA: "é o almoço da turma",
    Codigo.BLOQUEIO: "há bloqueio (reunião ou regra de exceção)",
    Codigo.PREFERENCIA: "o docente não disponibilizou o turno",
    Codigo.TURNOS_PROFESSOR: "o docente passaria de 2 turnos no dia",
    Codigo.ALMOCO_PROFESSOR: "o docente ficaria sem almoço",
    Codigo.TRES_TEMPOS: "a disciplina de 3 tempos ficaria em 3 dias",
    Codigo.NOTURNO_JUNTAS: "os tempos da disciplina (curso noturno) ficariam separados",
}


def diagnosticar(estado: "Estado", d: Demanda, usa_lab: bool) -> str:
    """Explica por que não há posição para mais 1 aula.

    Mostra os tempos em que a turma ainda está livre e o que impede cada um; depois, quantos
    dos tempos da turma na semana têm cada impedimento (um tempo pode ter mais de um).
    """
    nome_dia = dict(DiaSemana.choices)
    contagem = Counter()
    livres = []
    total = 0
    for dia in DIAS:
        for turno in estado.ctx.turnos_turma.get(d.turma_id, ()):
            for s in estado.ctx.slots_por_turno.get(turno, []):
                total += 1
                impedimentos = estado.impedimentos(d, dia, [s], usa_lab)
                codigos = list(dict.fromkeys(i.codigo for i in impedimentos))
                contagem.update(codigos)
                if Codigo.TURMA_OCUPADA not in codigos:
                    motivos = ", ".join(_MOTIVO.get(c, c) for c in codigos) or "sem impedimento"
                    livres.append(f"{nome_dia[dia]} {s.chave} ({motivos})")
    partes = []
    if livres:
        partes.append(f"Tempos livres da turma: {'; '.join(livres)}.")
    else:
        partes.append("A turma não tem nenhum tempo livre na semana.")
    if contagem:
        resumo = "; ".join(f"{_MOTIVO.get(c, c)}: {n}" for c, n in contagem.most_common())
        partes.append(f"Impedimentos nos {total} tempos da turma (quantos tempos têm cada um): {resumo}.")
    return " ".join(partes)


@dataclass(frozen=True)
class Ocorrencia:
    """Descumprimento de uma regra desejável no horário completo."""

    regra: str
    custo: int
    mensagem: str
    # Onde o problema aparece, para abrir o horário com ele destacado.
    turma_id: int | None = None
    professor_id: int | None = None
    posicoes: tuple = ()  # ((dia, horario_id), ...)


def avaliar_desejaveis(estado: Estado) -> list[Ocorrencia]:
    """Avalia o horário inteiro quanto às regras desejáveis."""
    ctx = estado.ctx
    nome_dia = dict(DiaSemana.choices)
    ocorrencias = []

    # Distribuição das aulas de cada disciplina na semana (ex.: 4 h/a → 2 + 2 em dias distintos),
    # com as aulas do mesmo dia seguidas (geminadas).
    slots_atrib_dia = defaultdict(list)
    for a in estado.alocacoes:
        slots_atrib_dia[(a.demanda.atribuicao_id, a.dia)].append(ctx.slots[a.slot_id])
    for atrib_id, por_dia in estado.aulas_atrib_dia.items():
        d = ctx.demandas[atrib_id]
        dias_usados = sum(1 for n in por_dia.values() if n)
        tres = d.aulas == 3
        juntas = atrib_id in ctx.aulas_juntas
        dias_ideais = 1 if (tres or juntas) else min(-(-d.aulas // 2), 5)
        por_dia_max = d.aulas if (tres or juntas) else 2
        excesso = sum(max(n - por_dia_max, 0) for n in por_dia.values())
        desvio = abs(dias_ideais - dias_usados)
        separadas = 0
        for dia, n in por_dia.items():
            if n >= 2:
                seq = sorted(slots_atrib_dia[(atrib_id, dia)], key=lambda s: (ORDEM_TURNO[s.turno], s.ordem))
                separadas += any(not (x.turno == y.turno and y.ordem == x.ordem + 1) for x, y in zip(seq, seq[1:]))
        # Disciplina de 3 tempos é regulada pela premissa própria ("tres_tempos").
        regra = "tres_tempos" if tres else "distribuicao"
        if ctx.ativa(regra) and (excesso or desvio or separadas):
            if juntas and not tres:
                custo = PESO_JUNTAS_SEPARADAS * desvio
                origem = ("curso noturno/superior pede" if atrib_id in ctx.juntas_por_curso
                          else "exceção cadastrada pede")
                texto = (f"{origem} as {d.aulas} aulas seguidas no mesmo dia, "
                         "mas não foi possível cumprir")
            elif tres:
                custo = PESO_TRES_TEMPOS_SEPARADOS * desvio
                texto = "3 tempos fora do ideal (o ideal é os 3 seguidos no mesmo dia; senão, 2 seguidos + 1)"
            else:
                custo = PESO_DISCIPLINA_REPETIDA_NO_DIA * (excesso + desvio)
                texto = "aulas mal distribuídas na semana (ideal: até 2 por dia, seguidas)"
            posicoes = tuple(sorted((dia, s.id) for (at, dia), lista in slots_atrib_dia.items()
                                    if at == atrib_id for s in lista))
            ocorrencias.append(Ocorrencia(regra, custo + PESO_AULAS_SEPARADAS * separadas,
                                          f"{d.descricao}: {texto}.", turma_id=d.turma_id, posicoes=posicoes))

    for (prof_id, dia), turnos in estado.turnos_prof_dia.items():
        ativos = sorted(ORDEM_TURNO[t] for t, n in turnos.items() if n)
        if len(ativos) == 2 and ativos[1] - ativos[0] > 1 and ctx.ativa("turnos_consecutivos"):
            ocorrencias.append(Ocorrencia(
                "turnos_consecutivos", PESO_TURNOS_NAO_CONSECUTIVOS,
                f"{ctx.nome_professor.get(prof_id)}: turnos não consecutivos na {nome_dia[dia]}.",
                professor_id=prof_id,
                posicoes=tuple(sorted((x, s) for (p, x, s) in estado.ocup_prof if p == prof_id and x == dia)),
            ))

    t6 = ctx.slot_por_chave(CHAVE_APOS_17H)
    if t6 and ctx.ativa("apos_17h"):
        apos_17 = Counter(t for (t, _dia, s) in estado.ocup_turma if s == t6.id)
        for turma_id, n in apos_17.items():
            ocorrencias.append(Ocorrencia(
                "apos_17h", PESO_AULA_APOS_17H * n,
                f"{ctx.nome_turma.get(turma_id)}: {n} aula(s) após as 17h.",
                turma_id=turma_id,
                posicoes=tuple(sorted((dia, s) for (t, dia, s) in estado.ocup_turma if t == turma_id and s == t6.id)),
            ))

    return ocorrencias


def avaliar_tempos_vagos(estado: Estado) -> list[Ocorrencia]:
    """Tempos vagos não permitidos nas turmas (regra obrigatória "janelas")."""
    nome_dia = dict(DiaSemana.choices)
    ocorrencias = []
    for turma_id, vagos in sorted(estado.vagos_excedentes().items(),
                                  key=lambda t: estado.ctx.nome_turma.get(t[0], "")):
        onde = ", ".join(f"{nome_dia[dia]} {s.chave}" for dia, s in vagos)
        ocorrencias.append(Ocorrencia(
            "janelas", PESO_TEMPO_VAGO * len(vagos),
            f"{estado.ctx.nome_turma.get(turma_id)}: {len(vagos)} tempo(s) vago(s) não permitido(s) ({onde}). "
            "Só é admitido 1 tempo vago por semana, no horário do almoço.",
            turma_id=turma_id, posicoes=tuple((dia, s.id) for dia, s in vagos),
        ))
    return ocorrencias


def avaliar_integrados(estado: Estado) -> list[Ocorrencia]:
    """Turmas integradas diurnas sem aula todos os dias, com menos de 4 tempos ou sem começar às 07h30."""
    nome_dia = dict(DiaSemana.choices)
    m1 = estado.primeiro_tempo()
    ocorrencias = []
    for turma_id, dias in sorted(estado.integrados_irregulares().items(),
                                 key=lambda t: estado.ctx.nome_turma.get(t[0], "")):
        partes = []
        for dia, n, comeca in dias:
            falta = []
            if n < MIN_TEMPOS_INTEGRADO:
                falta.append(f"{n} tempo(s)" if n else "sem aula")
            if n and not comeca:
                falta.append("não começa às 07h30")
            partes.append(f"{nome_dia[dia]} ({', '.join(falta)})")
        posicoes = tuple((dia, m1.id) for dia, _n, comeca in dias if not comeca)
        ocorrencias.append(Ocorrencia(
            "integrado_dia", PESO_INTEGRADO_DIA * len(dias),
            f"{estado.ctx.nome_turma.get(turma_id)}: integrado diurno fora da regra em {'; '.join(partes)}. "
            f"Exige-se aula nos 5 dias, no mínimo {MIN_TEMPOS_INTEGRADO} tempos por dia, começando às 07h30.",
            turma_id=turma_id, posicoes=posicoes,
        ))
    return ocorrencias


@dataclass(frozen=True)
class Quebra:
    """Ponto em que uma sugestão de horário descumpre uma premissa afrouxada."""

    premissa: str
    onde: str
    turma_id: int | None = None
    professor_id: int | None = None
    posicoes: tuple = ()

    def como_dict(self, rotulo: str) -> dict:
        return {"premissa": self.premissa, "rotulo": rotulo, "onde": self.onde, "turma_id": self.turma_id,
                "professor_id": self.professor_id, "posicoes": [list(p) for p in self.posicoes]}


def listar_quebras(estado: Estado, premissas, fixacoes_falhas=()) -> list[Quebra]:
    """Onde o horário descumpre as premissas informadas (usadas nas sugestões)."""
    ctx = estado.ctx
    premissas = set(premissas)
    nome_dia = dict(DiaSemana.choices)
    quebras = []
    ordem = sorted(estado.alocacoes, key=lambda a: (a.dia, ORDEM_TURNO[ctx.slots[a.slot_id].turno],
                                                    ctx.slots[a.slot_id].ordem, a.demanda.descricao))
    for a in ordem:
        d, s = a.demanda, ctx.slots[a.slot_id]
        pos = (a.dia, s.id)
        onde = f"{nome_dia[a.dia]} {s.chave} · {d.descricao}"
        prof = ctx.nome_professor.get(d.professor_id, "docente")
        disp = ctx.disponibilidade.get(d.professor_id)
        na_turma = {"turma_id": d.turma_id, "posicoes": (pos,)}
        if "preferencia" in premissas and disp is not None and (a.dia, s.turno) not in disp:
            quebras.append(Quebra("preferencia", f"{onde}: {prof} não disponibilizou este turno",
                                  professor_id=d.professor_id, posicoes=(pos,)))
        if "almoco_turma" in premissas and s.chave == ctx.almoco_turma.get(d.turma_id):
            quebras.append(Quebra("almoco_turma", f"{onde}: aula no horário de almoço da turma", **na_turma))
        if "bloqueios" in premissas and (
                pos in ctx.bloqueio_geral or pos in ctx.bloqueio_turma.get(d.turma_id, ())
                or (a.laboratorio_id and pos in ctx.bloqueio_laboratorio.get(a.laboratorio_id, ()))):
            quebras.append(Quebra("bloqueios", f"{onde}: horário bloqueado por regra de exceção", **na_turma))
        if "regras_docente" in premissas and pos in ctx.bloqueio_professor.get(d.professor_id, ()):
            quebras.append(Quebra("regras_docente", f"{onde}: {prof} tem regra que impede este horário",
                                  professor_id=d.professor_id, posicoes=(pos,)))
        if "atividades_lab" in premissas and a.laboratorio_id \
                and pos in ctx.bloqueio_atividade_lab.get(a.laboratorio_id, ()):
            quebras.append(Quebra("atividades_lab", f"{onde}: laboratório com atividade extra neste horário",
                                  **na_turma))
    for (prof_id, dia), turnos in sorted(estado.turnos_prof_dia.items()):
        prof = ctx.nome_professor.get(prof_id, "docente")
        ativos = [t for t, n in turnos.items() if n]
        do_dia = tuple(sorted((x, s) for (p, x, s) in estado.ocup_prof if p == prof_id and x == dia))
        if "turnos_professor" in premissas and len(ativos) > MAX_TURNOS_PROFESSOR_DIA:
            quebras.append(Quebra("turnos_professor",
                                  f"{nome_dia[dia]} · {prof}: aulas em {len(ativos)} turnos no mesmo dia",
                                  professor_id=prof_id, posicoes=do_dia))
        if "almoco_professor" in premissas and CHAVES_SEM_ALMOCO <= estado.chaves_prof_dia[(prof_id, dia)]:
            almoco = tuple(p for p in do_dia if ctx.slots[p[1]].chave in CHAVES_SEM_ALMOCO)
            quebras.append(Quebra("almoco_professor", f"{nome_dia[dia]} · {prof}: aulas em M5 e T1 (sem almoço)",
                                  professor_id=prof_id, posicoes=almoco))
    if "noturno_juntas" in premissas:
        quebras += [Quebra("noturno_juntas", f"{d.descricao}: tempos separados (curso noturno)",
                           turma_id=d.turma_id, posicoes=pos) for d, pos in estado.noturnas_partidas()]
    if "janelas" in premissas:
        quebras += [Quebra("janelas", o.mensagem.split(" Só é admitido")[0], turma_id=o.turma_id,
                           posicoes=o.posicoes) for o in avaliar_tempos_vagos(estado)]
    if "integrado_dia" in premissas:
        quebras += [Quebra("integrado_dia", o.mensagem.split(" Exige-se")[0], turma_id=o.turma_id,
                           posicoes=o.posicoes) for o in avaliar_integrados(estado)]
    if "fixacoes" in premissas:
        quebras += [Quebra("fixacoes", f) for f in fixacoes_falhas]
    return quebras
