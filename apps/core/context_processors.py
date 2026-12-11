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
        # Só quem pode alterar semestres vê a lista para trocar o ativo no cabeçalho.
        "semestres_para_trocar": (list(SemestreLetivo.objects.all())
                                  if request.user.has_perm("cadastros.change_semestreletivo") else []),
    }
