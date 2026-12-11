"""Perfis RAD, cursos e laboratórios."""
from apps.cadastros.choices import AreaPrioritaria, Nivel, TipoEtapa, TurnoCurso
from apps.cadastros.models import Curso, Laboratorio, PerfilRAD
from apps.core.texto import abreviar, limpar, normalizar
from apps.importacao.leitura import Coluna

from .base import Importador, inteiro


class PerfisImportador(Importador):
    chave = "perfis"
    titulo = "Perfis RAD"
    descricao = "Perfis e quantidade mínima/máxima de aulas."
    ordem = 1
    colunas = [
        Coluna("perfil", ("Perfil",)),
        Coluna("minimo", ("Quantidade mínima de aulas", "Mínimo", "Min")),
        Coluna("maximo", ("Quantidade máxima de aulas", "Máximo", "Max")),
    ]

    def importar_linha(self, linha):
        nome = linha.texto("perfil").upper()
        minimo = inteiro(linha.valores["minimo"], "Mínimo", 0, 40)
        maximo = inteiro(linha.valores["maximo"], "Máximo", 0, 40)
        if minimo > maximo:
            raise ValueError("Mínimo maior que o máximo.")
        perfil = PerfilRAD.buscar(nome)
        if perfil:
            perfil.min_aulas, perfil.max_aulas = minimo, maximo
            perfil.save()
            self.rel.atualizado("perfis")
        else:
            PerfilRAD.objects.create(nome=nome, min_aulas=minimo, max_aulas=maximo)
            self.rel.criado("perfis")


NIVEIS = {
    "integrado": Nivel.TECNICO_INTEGRADO,
    "concomitante": Nivel.TECNICO_CONCOMITANTE,
    "subsequente": Nivel.TECNICO_SUBSEQUENTE,
    "graduacao": Nivel.GRADUACAO,
    "pos-graduacao": Nivel.POS_GRADUACAO,
    "pos graduacao": Nivel.POS_GRADUACAO,
}
TURNOS = {"integral": TurnoCurso.INTEGRAL, "vespertino": TurnoCurso.VESPERTINO, "noturno": TurnoCurso.NOTURNO}
# Organização padrão ao criar um curso (ajustável no formulário de importação e depois no cadastro).
PERIODOS_GRADUACAO_PADRAO = 8
ETAPAS_PADRAO = {
    Nivel.TECNICO_INTEGRADO: (TipoEtapa.ANO, 3),
    Nivel.TECNICO_CONCOMITANTE: (TipoEtapa.PERIODO, 4),
    Nivel.TECNICO_SUBSEQUENTE: (TipoEtapa.PERIODO, 4),
    Nivel.GRADUACAO: (TipoEtapa.PERIODO, 8),
    Nivel.POS_GRADUACAO: (TipoEtapa.PERIODO, 4),
}


class CursosImportador(Importador):
    chave = "cursos"
    titulo = "Cursos"
    descricao = "Nome, modalidade (Integrado, Concomitante, Subsequente, Graduação, Pós-graduação) e turno."
    ordem = 2
    colunas = [
        Coluna("curso", ("Curso", "Nome")),
        Coluna("modalidade", ("Modalidade", "Nível")),
        Coluna("turno", ("Turno",)),
        Coluna("sigla", ("Sigla",), obrigatoria=False),
        Coluna("etapas", ("Quantidade de anos/períodos", "Anos/Períodos", "Etapas"), obrigatoria=False),
    ]

    def _sigla_livre(self, nome, nivel):
        base = f"{abreviar(nome, 6)}-{nivel}"
        sigla, n = base, 2
        while Curso.objects.filter(sigla=sigla).exists():
            sigla, n = f"{base}{n}", n + 1
        return sigla

    def importar_linha(self, linha):
        nome = linha.texto("curso")
        nivel = NIVEIS.get(normalizar(linha.texto("modalidade")))
        turno = TURNOS.get(normalizar(linha.texto("turno")))
        if not nome or nivel is None or turno is None:
            raise ValueError(f"Curso, modalidade ou turno inválidos: '{nome}' / "
                             f"'{linha.texto('modalidade')}' / '{linha.texto('turno')}'.")
        curso = next((c for c in Curso.objects.filter(nivel=nivel, turno=turno)
                      if normalizar(c.nome) == normalizar(nome)), None)
        tipo, qtd = ETAPAS_PADRAO[nivel]
        if nivel == Nivel.GRADUACAO and self.opcoes.get("periodos_graduacao"):
            qtd = int(self.opcoes["periodos_graduacao"])
        if linha.valores.get("etapas"):
            qtd = inteiro(linha.valores["etapas"], "Quantidade de anos/períodos", 1, 10)
        sigla = linha.texto("sigla").upper()
        if curso:
            if sigla and sigla != curso.sigla:
                curso.sigla = sigla
            if linha.valores.get("etapas"):
                curso.quantidade_etapas = qtd
            curso.save()
            self.rel.atualizado("cursos")
            return
        curso = Curso.objects.create(
            nome=nome, nivel=nivel, turno=turno, tipo_etapa=tipo, quantidade_etapas=qtd,
            sigla=sigla or self._sigla_livre(nome, nivel),
        )
        self.rel.criado("cursos")
        if not linha.valores.get("etapas"):
            unidade = "ano(s)" if tipo == TipoEtapa.ANO else "período(s)"
            self.rel.aviso(linha.numero, f"{curso}: criado com {qtd} {unidade} (regime "
                                         f"{curso.get_tipo_etapa_display().lower()}); confira em Cadastros › Cursos.")


AREAS_PRIORITARIAS = {normalizar(a.label): a.value for a in AreaPrioritaria}


class LaboratoriosImportador(Importador):
    chave = "laboratorios"
    titulo = "Laboratórios"
    descricao = "Código do laboratório, bloco, descrição, capacidade e área prioritária."
    ordem = 3
    colunas = [
        Coluna("sigla", ("Laboratório", "Laboratorio", "Código", "Sala")),
        Coluna("bloco", ("Bloco",), obrigatoria=False),
        Coluna("descricao", ("Descrição", "Nome"), obrigatoria=False),
        Coluna("capacidade", ("Capacidade",), obrigatoria=False),
        Coluna("area", ("Área prioritária", "Área"), obrigatoria=False),
    ]

    def importar_linha(self, linha):
        sigla = linha.texto("sigla").upper()
        if not sigla:
            raise ValueError("Código do laboratório vazio.")
        cap = linha.valores.get("capacidade")
        dados = {
            "nome": limpar(linha.texto("descricao")).capitalize() or sigla,
            "bloco": linha.texto("bloco"),
            "capacidade": inteiro(cap, "Capacidade", 0, 1000) if cap not in (None, "") else None,
        }
        if linha.texto("area"):
            area = AREAS_PRIORITARIAS.get(normalizar(linha.texto("area")))
            if area is None:
                self.rel.aviso(linha.numero, f"Área prioritária '{linha.texto('area')}' não reconhecida "
                                             "(use: " + ", ".join(AreaPrioritaria.labels) + ").")
            else:
                dados["area_prioritaria"] = area
        _, criado = Laboratorio.objects.update_or_create(sigla=sigla, defaults=dados)
        if criado:
            self.rel.criado("laboratórios")
        else:
            self.rel.atualizado("laboratórios")
