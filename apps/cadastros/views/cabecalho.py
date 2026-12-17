"""Configuração do cabeçalho e rodapé dos relatórios (registro único)."""
from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.shortcuts import redirect, render
from django.views import View

from apps.relatorios.models import ConfiguracaoRelatorio

MAX_LOGO = 1024 * 1024  # 1 MB


def _tipo_imagem(dados: bytes) -> str | None:
    if dados.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if dados.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    inicio = dados[:1000].lstrip().lower()
    if (inicio.startswith(b"<svg") or inicio.startswith(b"<?xml")) and b"<svg" in inicio:
        return "image/svg+xml"
    return None


class ConfiguracaoRelatorioForm(forms.ModelForm):
    arquivo_logo = forms.FileField(
        label="Logo da instituição", required=False,
        help_text="PNG, JPG, WebP ou SVG, até 1 MB. Impressa com até 1,6 cm de altura.")
    remover_logo = forms.BooleanField(label="Remover a logo atual", required=False)

    class Meta:
        model = ConfiguracaoRelatorio
        fields = ["nome_instituicao", "local_nome", "local_logo", "exibir_data_hora", "local_data_hora",
                  "exibir_creditos", "local_creditos", "lado_creditos"]
        help_texts = {
            "nome_instituicao": "Ex.: Instituto Federal Fluminense – Campus Itaperuna.",
            "exibir_data_hora": "Data e hora em que o relatório foi gerado (impresso ou baixado).",
            "exibir_creditos": "Ícone e nome do Teacher Clock, discretos, na faixa escolhida.",
        }

    # Ficam desativados na tela quando a opção correspondente está desmarcada (e o navegador não os envia).
    OPCIONAIS = ("local_data_hora", "local_creditos", "lado_creditos")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome in self.OPCIONAIS:
            self.fields[nome].required = False

    def clean(self):
        dados = super().clean()
        for nome in self.OPCIONAIS:
            if not dados.get(nome):
                dados[nome] = getattr(self.instance, nome) or self.fields[nome].initial \
                    or self._meta.model._meta.get_field(nome).default
        return dados

    def clean_arquivo_logo(self):
        arquivo = self.cleaned_data.get("arquivo_logo")
        if not arquivo:
            return None
        if arquivo.size > MAX_LOGO:
            raise forms.ValidationError("A logo deve ter no máximo 1 MB.")
        dados = arquivo.read()
        tipo = _tipo_imagem(dados)
        if tipo is None:
            raise forms.ValidationError("Formato não reconhecido. Envie PNG, JPG, WebP ou SVG.")
        return dados, tipo

    def save(self, commit=True):
        obj = super().save(commit=False)
        logo = self.cleaned_data.get("arquivo_logo")
        if logo:
            obj.logo, obj.logo_tipo = logo
        elif self.cleaned_data.get("remover_logo"):
            obj.logo, obj.logo_tipo = None, ""
        if commit:
            obj.save()
        return obj


class ConfiguracaoRelatorioView(PermissionRequiredMixin, View):
    permission_required = "relatorios.change_configuracaorelatorio"

    def _tela(self, request, form, config):
        return render(request, "cadastros/cabecalho_rodape.html", {"form": form, "config": config})

    def get(self, request):
        config = ConfiguracaoRelatorio.atual()
        return self._tela(request, ConfiguracaoRelatorioForm(instance=config), config)

    def post(self, request):
        config = ConfiguracaoRelatorio.atual()
        form = ConfiguracaoRelatorioForm(request.POST, request.FILES, instance=config)
        if not form.is_valid():
            return self._tela(request, form, config)
        form.save()
        messages.success(request, "Cabeçalho e rodapé dos relatórios salvos.")
        return redirect("cadastros:cabecalho_rodape")
