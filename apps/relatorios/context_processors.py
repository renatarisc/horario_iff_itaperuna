from django.utils.functional import SimpleLazyObject


def impressao(request):
    """Cabeçalho e rodapé de impressão nas telas de relatório (a configuração só é lida se usada)."""
    rota = getattr(request, "resolver_match", None)
    if rota is None or rota.app_name != "relatorios":
        return {}
    from .models import ConfiguracaoRelatorio

    return {"relatorio_impresso": True, "config_relatorio": SimpleLazyObject(ConfiguracaoRelatorio.atual)}
