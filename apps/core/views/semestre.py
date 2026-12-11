from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from apps.cadastros.models import SemestreLetivo


class TrocarSemestreView(PermissionRequiredMixin, View):
    """Troca o semestre ativo pelo seletor do cabeçalho (vale para todos os usuários)."""

    permission_required = "cadastros.change_semestreletivo"
    http_method_names = ["post"]

    def post(self, request, pk):
        semestre = get_object_or_404(SemestreLetivo, pk=pk)
        if not semestre.ativo:
            with transaction.atomic():
                SemestreLetivo.objects.filter(ativo=True).update(ativo=False)
                SemestreLetivo.objects.filter(pk=semestre.pk).update(ativo=True)
            messages.success(request, f"Semestre ativo alterado para {semestre}.")
        destino = request.POST.get("proximo", "")
        if not url_has_allowed_host_and_scheme(destino, {request.get_host()}, request.is_secure()):
            destino = "core:inicio"
        return redirect(destino)
