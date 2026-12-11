"""Cria dados FICTÍCIOS para experimentar o sistema (somente em desenvolvimento).

    python manage.py popular_exemplo
"""
import random

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.cadastros.choices import DiaSemana, Nivel, TipoEtapa, Turno, TurnoCurso
from apps.cadastros.models import (
    AreaConhecimento, Atribuicao, Curso, Disciplina, Laboratorio, PerfilRAD, PreferenciaTurno, Professor,
    SemestreLetivo, Turma,
)

AREAS = [
    "Matemática", "Física", "Química", "Língua Portuguesa", "Informática", "Ciências Humanas", "Biologia",
    "Educação Física", "Língua Estrangeira",
]

# sigla, nome, aulas, área, laboratório (sigla) ou None
NUCLEO_COMUM = [
    ("MAT", "Matemática", 4, "Matemática", None),
    ("FIS", "Física", 2, "Física", None),
    ("QUI", "Química", 2, "Química", None),
    ("POR", "Língua Portuguesa", 4, "Língua Portuguesa", None),
    ("HIS", "História", 2, "Ciências Humanas", None),
    ("GEO", "Geografia", 2, "Ciências Humanas", None),
    ("BIO", "Biologia", 2, "Biologia", None),
    ("EFI", "Educação Física", 2, "Educação Física", None),
    ("ING", "Inglês", 2, "Língua Estrangeira", None),
]
TECNICAS = {
    "TINF": [("PRG", "Programação", 4, "Informática", "LINF1"), ("RED", "Redes", 2, "Informática", "LINF2"),
             ("BD", "Banco de Dados", 2, "Informática", "LINF1")],
    "TQUI": [("QAN", "Química Analítica", 4, "Química", "LQUI"), ("SEG", "Segurança no Laboratório", 2,
             "Química", None), ("QOR", "Química Orgânica", 2, "Química", "LQUI")],
}
SUPERIOR = [
    ("ALG", "Algoritmos", 4, "Informática", "LINF1"), ("CAL", "Cálculo", 4, "Matemática", None),
    ("ESD", "Estruturas de Dados", 4, "Informática", "LINF2"), ("ENG", "Engenharia de Software", 4,
    "Informática", None), ("EST", "Estatística", 2, "Matemática", None),
]


class Command(BaseCommand):
    help = "Popula o banco com dados fictícios para testes (exige DEBUG=True)."

    def add_arguments(self, parser):
        parser.add_argument("--semestre", default="2027.1")

    @transaction.atomic
    def handle(self, *args, **opts):
        if not settings.DEBUG:
            raise CommandError("Use apenas em desenvolvimento (DEBUG=True).")
        ano, sem = (int(x) for x in opts["semestre"].split("."))
        rng = random.Random(42)

        if Turma.objects.filter(semestre__ano=ano, semestre__semestre=sem).exists():
            raise CommandError(f"O semestre {ano}.{sem} já tem turmas; use outro --semestre.")
        SemestreLetivo.objects.update(ativo=False)
        semestre, _ = SemestreLetivo.objects.update_or_create(ano=ano, semestre=sem, defaults={"ativo": True})
        areas = {n: AreaConhecimento.objects.get_or_create(nome=n)[0] for n in AREAS}
        labs = {s: Laboratorio.objects.get_or_create(sigla=s, defaults={"nome": n, "capacidade": 30})[0]
                for s, n in [("LINF1", "Laboratório de Informática 1"), ("LINF2", "Laboratório de Informática 2"),
                             ("LQUI", "Laboratório de Química")]}

        cursos = [
            ("TINF", "Técnico Integrado em Informática", Nivel.TECNICO_INTEGRADO, TurnoCurso.INTEGRAL, TipoEtapa.ANO, 3),
            ("TQUI", "Técnico Integrado em Química", Nivel.TECNICO_INTEGRADO, TurnoCurso.INTEGRAL, TipoEtapa.ANO, 3),
            ("BSI", "Bacharelado em Sistemas (exemplo)", Nivel.GRADUACAO, TurnoCurso.NOTURNO, TipoEtapa.PERIODO, 8),
        ]
        demandas = []  # (turma, disciplina)
        for sigla, nome, nivel, turno, tipo, qtd in cursos:
            curso, _ = Curso.objects.update_or_create(sigla=sigla, defaults=dict(
                nome=nome, nivel=nivel, turno=turno, tipo_etapa=tipo, quantidade_etapas=qtd))
            etapas = range(1, 4) if tipo == TipoEtapa.ANO else range(1, 5)
            for etapa in etapas:
                grade = (NUCLEO_COMUM + TECNICAS[sigla]) if sigla in TECNICAS else SUPERIOR
                turmas = [Turma.objects.get_or_create(semestre=semestre, curso=curso, etapa=etapa,
                                                      identificador=ident)[0]
                          for ident in (["A", "B"] if sigla == "TINF" and etapa == 1 else ["A"])]
                for dsig, dnome, aulas, area, lab in grade:
                    disc, _ = Disciplina.objects.update_or_create(
                        curso=curso, etapa=etapa, sigla=dsig,
                        defaults=dict(nome=dnome, aulas_semanais=aulas, area=areas[area],
                                      laboratorio=labs.get(lab) if lab else None))
                    demandas += [(t, disc) for t in turmas]

        ministrante = PerfilRAD.buscar("MINISTRANTE")
        # Professores por área, até 16 h/a cada (há folga para o limite de 20).
        carga, por_area, n = {}, {}, Professor.objects.count()
        for turma, disc in demandas:
            area = disc.area.nome
            prof = next((p for p in por_area.get(area, []) if carga[p.id] + disc.aulas_semanais <= 16
                         and p.noturno == (turma.curso.turno == TurnoCurso.NOTURNO)), None)
            if prof is None:
                n += 1
                prof = Professor.objects.create(nome=f"Professor(a) {n:02d} ({area})", siape=f"EX{n:05d}",
                                                perfil=ministrante)
                prof.areas.add(disc.area)
                prof.noturno = turma.curso.turno == TurnoCurso.NOTURNO
                carga[prof.id] = 0
                por_area.setdefault(area, []).append(prof)
            Atribuicao.objects.get_or_create(turma=turma, disciplina=disc, defaults={"professor": prof})
            carga[prof.id] += disc.aulas_semanais

        # Preferências: cada professor libera os turnos do seu público, menos 0 ou 1 aleatório.
        PreferenciaTurno.objects.filter(semestre=semestre).delete()
        for lista in por_area.values():
            for p in lista:
                turnos = [Turno.TARDE, Turno.NOITE] if p.noturno else [Turno.MANHA, Turno.TARDE]
                opcoes = [(d, t) for d in DiaSemana for t in turnos]
                for _ in range(rng.choice([0, 1])):  # 10 turnos, no mínimo 9
                    opcoes.remove(rng.choice(opcoes))
                PreferenciaTurno.objects.bulk_create(
                    PreferenciaTurno(professor=p, semestre=semestre, dia=d, turno=t) for d, t in opcoes)

        self.stdout.write(self.style.SUCCESS(
            f"Semestre {semestre}: {Turma.objects.filter(semestre=semestre).count()} turmas, "
            f"{len(demandas)} atribuições, {sum(len(v) for v in por_area.values())} professores."))
