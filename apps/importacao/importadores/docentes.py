"""Preferências de turno dos docentes (exportação do formulário) e alocação de disciplinas."""
import re

from apps.cadastros.choices import MIN_TURNOS_PREFERENCIA, DiaSemana, Turno
from apps.cadastros.models import Atribuicao, PerfilRAD, PreferenciaTurno, Professor
from apps.core.texto import limpar, normalizar
from apps.importacao.leitura import Coluna
from apps.importacao.resolucao import (
    NaoResolvido, disciplina_do_curso, semestre_da_linha, sim_nao, turma_por_codigo,
)

from .base import Importador
from .disciplinas import area_por_nome

DIAS = {"seg": DiaSemana.SEGUNDA, "ter": DiaSemana.TERCA, "qua": DiaSemana.QUARTA,
        "qui": DiaSemana.QUINTA, "sex": DiaSemana.SEXTA}
TURNOS = {"manha": Turno.MANHA, "tarde": Turno.TARDE, "noite": Turno.NOITE}
RE_COLUNA_TURNO = re.compile(r"^(seg|ter|qua|qui|sex)\w*[\s\-/]+(manha|tarde|noite)$")


def professor_por_nome(nome, rel, linha_numero) -> Professor:
    nome = limpar(nome)
    if not nome:
        raise ValueError("Nome do docente vazio.")
    prof = Professor.buscar(nome)
    if prof is None:
        prof = Professor.objects.create(nome=nome)
        rel.criado("professores")
    return prof


class PreferenciasImportador(Importador):
    chave = "preferencias"
    titulo = "Preferências dos docentes"
    descricao = ("Uma linha por docente e uma coluna por turno (ex.: 'Seg Manhã'), com ✓ nos turnos "
                 "disponíveis. Área, perfil e as perguntas do formulário são opcionais. "
                 "Substitui as preferências do semestre escolhido.")
    ordem = 5
    usa_semestre = True
    colunas = [
        Coluna("docente", ("Docente", "Professor", "Nome")),
        Coluna("area", ("Área",), obrigatoria=False),
        Coluna("perfil", ("Perfil", "Perfil RAD"), obrigatoria=False),
        Coluna("estudante", ("Servidor estudante?", "Servidor estudante"), obrigatoria=False),
        Coluna("reducao", ("Redução de carga horária?", "Redução de carga horária"), obrigatoria=False),
        Coluna("ter_qua_qui", ("Aceita adequar Ter/Qua/Qui seguidos?",), obrigatoria=False),
        Coluna("observacao", ("Observação", "Observações"), obrigatoria=False),
    ]

    def antes(self, planilha):
        exemplo = planilha.linhas[0].extras if planilha.linhas else {}
        self.colunas_turno = {}
        for titulo in exemplo:
            m = RE_COLUNA_TURNO.match(normalizar(titulo))
            if m:
                self.colunas_turno[titulo] = (DIAS[m.group(1)], TURNOS[m.group(2)])
        if len(self.colunas_turno) < 15:
            self.rel.aviso(None, f"Encontradas {len(self.colunas_turno)} colunas de turno (esperadas 15, "
                                 "de 'Seg Manhã' a 'Sex Noite').")
        self.vistos = {}

    def importar_linha(self, linha):
        if self.semestre is None:
            raise ValueError("Escolha o semestre letivo.")
        prof = professor_por_nome(linha.texto("docente"), self.rel, linha.numero)
        if prof.id in self.vistos:
            self.rel.aviso(linha.numero, f"{prof.nome} já apareceu na linha {self.vistos[prof.id]}; "
                                         "vale esta linha (a mais abaixo).")
        self.vistos[prof.id] = linha.numero

        area, criada = area_por_nome(linha.texto("area"))
        if criada:
            self.rel.criado("áreas")
        if area:
            prof.areas.add(area)
        if linha.texto("perfil"):
            perfil = PerfilRAD.buscar(linha.texto("perfil"))
            if perfil is None:
                self.rel.aviso(linha.numero, f"Perfil '{linha.texto('perfil')}' não cadastrado ({prof.nome}). "
                                             "Cadastre-o ou acrescente-o como apelido de um perfil existente.")
            else:
                prof.perfil = perfil
        for campo, chave in (("servidor_estudante", "estudante"), ("reducao_carga", "reducao")):
            valor = sim_nao(linha.valores.get(chave))
            if valor is not None:
                setattr(prof, campo, valor)
        prof.aceita_ter_qua_qui = sim_nao(linha.valores.get("ter_qua_qui"))
        if linha.texto("observacao"):
            prof.observacoes = linha.texto("observacao")
        prof.save()

        turnos = [
            par for titulo, par in self.colunas_turno.items()
            if limpar(linha.extras.get(titulo)) and sim_nao(linha.extras.get(titulo)) is not False
        ]
        PreferenciaTurno.objects.filter(professor=prof, semestre=self.semestre).delete()
        PreferenciaTurno.objects.bulk_create(
            PreferenciaTurno(professor=prof, semestre=self.semestre, dia=d, turno=t) for d, t in turnos)
        self.rel.criado("preferências de turno", len(turnos))
        self.rel.atualizado("professores")
        if len(turnos) < MIN_TURNOS_PREFERENCIA:
            self.rel.aviso(linha.numero, f"{prof.nome}: {len(turnos)} turnos marcados "
                                         f"(mínimo {MIN_TURNOS_PREFERENCIA}).")


class AlocacaoImportador(Importador):
    chave = "alocacao"
    titulo = "Alocação de disciplinas (turma × docente)"
    descricao = ("Turma (código, ex.: INFO1A), semestre, ano, disciplina e docente. Cria as turmas que "
                 "não existirem. Se a planilha não tiver ano/semestre, usa o semestre escolhido. "
                 "O docente é opcional: sem docente, o sistema escolhe um da área da disciplina, "
                 "equilibrando a carga horária.")
    ordem = 6
    usa_semestre = True
    colunas = [
        Coluna("turma", ("Turma",)),
        Coluna("disciplina", ("Disciplina",)),
        Coluna("docente", ("Docente", "Professor"), obrigatoria=False),
        Coluna("semestre", ("Semestre",), obrigatoria=False),
        Coluna("ano", ("Ano",), obrigatoria=False),
    ]

    def antes(self, planilha):
        self.semestres = set()

    def depois(self, planilha):
        from apps.cadastros.services.alocacao_docentes import alocar_docentes

        for semestre in self.semestres:
            resultado = alocar_docentes(semestre)
            for texto in resultado.alocadas:
                self.rel.aviso(None, f"Docente escolhido automaticamente: {texto}")
            for texto in resultado.nao_alocadas:
                self.rel.aviso(None, f"Sem docente: {texto}")
            if resultado.alocadas:
                self.rel.atualizado("atribuições com docente automático", len(resultado.alocadas))

    def importar_linha(self, linha):
        avisos = []
        if linha.texto("ano") and linha.texto("semestre"):
            semestre = semestre_da_linha(linha.valores["ano"], linha.valores["semestre"])
        elif self.semestre:
            semestre = self.semestre
        else:
            raise ValueError("Linha sem ano/semestre e nenhum semestre escolhido no formulário.")
        turma, avisos_turma = turma_por_codigo(linha.texto("turma"), semestre, criar=True)
        avisos += avisos_turma
        disciplina, avisos_disc = disciplina_do_curso(linha.texto("disciplina"), turma.curso)
        avisos += avisos_disc
        if disciplina.etapa is None:
            disciplina.etapa = turma.etapa
            disciplina.save(update_fields=["etapa"])
            avisos.append(f"'{disciplina.nome}' definida como {turma.etapa}º ano/período (pela turma {turma}).")
        elif disciplina.etapa != turma.etapa:
            avisos.append(f"'{disciplina.nome}' é do {disciplina.etapa}º ano/período, "
                          f"mas a turma {turma} é do {turma.etapa}º.")
        self.semestres.add(semestre)
        prof = None
        if linha.texto("docente"):
            prof = professor_por_nome(linha.texto("docente"), self.rel, linha.numero)
            if not prof.preferencias.filter(semestre=semestre).exists():
                avisos.append(f"{prof.nome} não tem preferências de turno em {semestre}.")

        atrib, criada = Atribuicao.objects.get_or_create(
            turma=turma, disciplina=disciplina, defaults={"professor": prof})
        if prof is None:
            pass  # sem docente na planilha: mantém o atual ou fica para a alocação automática
        elif not criada and atrib.professor_id != prof.id:
            avisos.append(f"{turma} · {disciplina.nome}: docente trocado de {atrib.professor or 'sem docente'} para {prof}.")
            atrib.professor = prof
            atrib.save(update_fields=["professor"])
        self.rel.criado("atribuições") if criada else self.rel.atualizado("atribuições")
        for texto in avisos:
            self.rel.aviso(linha.numero, texto)
