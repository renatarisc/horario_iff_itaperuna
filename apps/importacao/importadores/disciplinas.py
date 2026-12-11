from apps.cadastros.choices import Nucleo
from apps.cadastros.models import AreaConhecimento, Disciplina, MatrizCurricular
from apps.core.texto import limpar, normalizar
from apps.importacao.leitura import Coluna
from apps.importacao.resolucao import curso_por_texto

from .base import Importador, inteiro


def area_por_nome(nome):
    """Área de conhecimento pelo nome (sem diferenciar maiúsculas/acentos); cria se não existir."""
    nome = limpar(nome)
    if not nome:
        return None, False
    existente = next((a for a in AreaConhecimento.objects.all() if normalizar(a.nome) == normalizar(nome)), None)
    if existente:
        return existente, False
    return AreaConhecimento.objects.create(nome=nome), True


def nucleo_por_texto(texto):
    alvo = normalizar(texto)
    for n in Nucleo:
        rotulo = normalizar(n.label)
        if alvo in {rotulo, n.value.lower(), f"nucleo {rotulo}"} or (len(alvo) >= 3 and rotulo.startswith(alvo)):
            return n.value
    return None


class DisciplinasImportador(Importador):
    chave = "disciplinas"
    titulo = "Disciplinas (matriz curricular)"
    descricao = ("Disciplina (componente curricular), carga semanal em h/a, curso (nome ou sigla) e ano da "
                 "matriz. Ano/período, sigla, área e núcleo (Básico, Politécnico ou Tecnológico) são opcionais; "
                 "o núcleo pode ficar vazio e ser preenchido depois na matriz curricular.")
    ordem = 4
    colunas = [
        Coluna("nome", ("Disciplina",)),
        Coluna("aulas", ("C/H Semanal", "CH Semanal", "Carga horária semanal", "Aulas semanais", "h/a")),
        Coluna("curso", ("Curso",)),
        Coluna("matriz", ("Matriz", "Matriz curricular"), obrigatoria=False),
        Coluna("etapa", ("Ano/Período", "Período", "Ano", "Série"), obrigatoria=False),
        Coluna("sigla", ("Sigla",), obrigatoria=False),
        Coluna("area", ("Área", "Área de conhecimento"), obrigatoria=False),
        Coluna("nucleo", ("Núcleo", "Nucleo"), obrigatoria=False),
    ]

    def importar_linha(self, linha):
        nome = linha.texto("nome")
        if not nome:
            raise ValueError("Nome da disciplina vazio.")
        curso = curso_por_texto(linha.texto("curso"))
        aulas = inteiro(linha.valores["aulas"], "C/H semanal", 1, 20)
        matriz = inteiro(linha.valores["matriz"], "Matriz", 1990, 2100) if linha.valores.get("matriz") else None
        etapa = (inteiro(linha.valores["etapa"], "Ano/período", 1, 10)
                 if linha.valores.get("etapa") else None)
        nucleo = None
        if linha.texto("nucleo"):
            nucleo = nucleo_por_texto(linha.texto("nucleo"))
            if nucleo is None:
                self.rel.aviso(linha.numero, f"Núcleo '{linha.texto('nucleo')}' não reconhecido "
                                             "(use Básico, Politécnico ou Tecnológico); deixado em branco.")
        area, area_criada = area_por_nome(linha.texto("area"))
        if area_criada:
            self.rel.criado("áreas")

        disc = next((d for d in Disciplina.objects.filter(curso=curso, matriz=matriz)
                     if normalizar(d.nome) == normalizar(nome)), None)
        criado = disc is None
        disc = disc or Disciplina(curso=curso, matriz=matriz, nome=nome)
        disc.aulas_semanais = aulas
        if etapa:
            disc.etapa = etapa
        if linha.texto("sigla"):
            disc.sigla = linha.texto("sigla").upper()
        if area:
            disc.area = area
        if nucleo:
            disc.nucleo = nucleo
        disc.save()
        if matriz and not MatrizCurricular.objects.filter(curso=curso, ano=matriz).exists():
            MatrizCurricular.padrao_para(curso, matriz).save()
            self.rel.criado("matrizes curriculares")
        self.rel.criado("disciplinas") if criado else self.rel.atualizado("disciplinas")
