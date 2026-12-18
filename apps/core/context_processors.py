from datetime import date

from apps.cadastros.models import SemestreLetivo


def _menu_ativo(request):
    """Qual item do menu do topo corresponde à tela atual (para destacá-lo)."""
    rota = getattr(request, "resolver_match", None)
    if rota is None:
        return ""
    if rota.view_name == "cadastros:minhas_preferencias":
        return "preferencias"
    if rota.app_name == "horarios" and rota.url_name in {"gerar", "regra_docente_nova", "regra_docente_excluir"}:
        return "gerar"
    if rota.app_name == "horarios" and rota.url_name.startswith("manual"):
        return "manual"
    return {"horarios": "grades", "relatorios": "relatorios", "importacao": "importar",
            "cadastros": "cadastros"}.get(rota.app_name, "")


def navegacao(request):
    """Disponibiliza o semestre ativo, o papel do usuário e o menu ativo em todos os templates."""
    if not request.user.is_authenticated:
        return {}
    return {
        "semestre_atual": SemestreLetivo.atual(),
        "eh_diretor": request.user.eh_diretor,
        "menu_ativo": _menu_ativo(request),
        "aviso_renovacao": aviso_renovacao(request.user),
        # Só quem pode alterar semestres vê a lista para trocar o ativo no cabeçalho.
        "semestres_para_trocar": (list(SemestreLetivo.objects.all())
                                  if request.user.has_perm("cadastros.change_semestreletivo") else []),
    }


DIAS_PARA_RENOVAR = 7  # antecedência do aviso de renovar a hospedagem


def aviso_renovacao(user, hoje=None):
    """Aviso de renovar o PythonAnywhere: só para o administrador, só no site hospedado (não no DEBUG),
    a partir de uma semana antes do vencimento anotado."""
    from django.conf import settings

    from .models import ConfiguracaoSistema

    if settings.DEBUG or not user.is_superuser:
        return None
    validade = ConfiguracaoSistema.atual().validade_site
    if validade is None:
        return None
    dias = (validade - (hoje or date.today())).days
    return {"validade": validade, "dias": dias} if dias <= DIAS_PARA_RENOVAR else None
