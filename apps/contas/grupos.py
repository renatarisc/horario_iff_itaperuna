"""Grupos de acesso e suas permissões.

Aplicados pelo comando `python manage.py configurar_grupos` (idempotente).
"""

DIRECAO = "Direção de Ensino"
COORDENACAO = "Coordenação"
PROFESSOR = "Professor"
APOIO = "Apoio"

_CADASTROS = [
    "semestreletivo", "areaconhecimento", "perfilrad", "curso", "turma", "disciplina",
    "laboratorio", "professor", "atribuicao", "preferenciaturno", "matrizcurricular", "atividadeensino",
]
_HORARIOS = ["horarioaula", "regraexcecao", "gradehorario", "aula", "atividadelaboratorio"]


def _todas(app, modelos, acoes=("view", "add", "change", "delete")):
    return [f"{app}.{acao}_{m}" for m in modelos for acao in acoes]


PERMISSOES = {
    # Monta e ajusta o horário, cadastra exceções e publica.
    DIRECAO: _todas("cadastros", _CADASTROS) + _todas("horarios", _HORARIOS) + [
        "contas.view_usuario", "contas.add_usuario",  # inclui usuários; editar e excluir só o administrador
        "relatorios.view_configuracaorelatorio", "relatorios.change_configuracaorelatorio",
    ],
    # Mantém os dados do seu curso e consulta horários.
    COORDENACAO: (
        _todas("cadastros", ["turma", "disciplina", "atribuicao", "preferenciaturno", "matrizcurricular",
                             "atividadeensino"])
        + _todas("cadastros", _CADASTROS, acoes=("view",))
        + _todas("horarios", _HORARIOS, acoes=("view",))
    ),
    # Consulta horários; preferências são preenchidas pela tela própria.
    PROFESSOR: _todas("horarios", ["gradehorario", "aula", "horarioaula"], acoes=("view",)),
    # Só vê e imprime os relatórios do horário publicado: os relatórios pedem apenas login, então o
    # grupo não precisa de permissão nenhuma (e assim não abre cadastros nem as telas de montar horário).
    APOIO: [],
}
