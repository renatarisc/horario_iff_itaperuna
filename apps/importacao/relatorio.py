from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Mensagem:
    linha: int | None
    texto: str


@dataclass
class Relatorio:
    titulo: str
    aba: str = ""
    linhas_lidas: int = 0
    criados: Counter = field(default_factory=Counter)
    atualizados: Counter = field(default_factory=Counter)
    erros: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    aplicado: bool = False

    def criado(self, rotulo, n=1):
        self.criados[rotulo] += n

    def atualizado(self, rotulo, n=1):
        self.atualizados[rotulo] += n

    def erro(self, linha, texto):
        self.erros.append(Mensagem(linha, texto))

    def aviso(self, linha, texto):
        self.avisos.append(Mensagem(linha, texto))

    # Listas para os templates (um Counter no template responde 0 a "items").
    @property
    def lista_criados(self):
        return sorted(self.criados.items())

    @property
    def lista_atualizados(self):
        return sorted(self.atualizados.items())

    @property
    def linhas_com_erro(self):
        return len({m.linha for m in self.erros if m.linha})
