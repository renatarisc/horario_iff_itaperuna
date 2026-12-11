from django import forms

from apps.cadastros.models import SemestreLetivo

from .importadores import IMPORTADORES
from .importadores.cadastros_simples import PERIODOS_GRADUACAO_PADRAO
from .servico import TAMANHO_MAXIMO


class ImportacaoForm(forms.Form):
    tipo = forms.ChoiceField(label="Planilha", choices=[(k, c.titulo) for k, c in IMPORTADORES.items()])
    arquivo = forms.FileField(label="Arquivo .xlsx")
    semestre = forms.ModelChoiceField(
        queryset=SemestreLetivo.objects.all(), required=False, label="Semestre letivo",
        help_text="Quando a planilha a ser importada não contém o semestre e o ano letivo, este campo é utilizado.",
    )

    periodos_graduacao = forms.IntegerField(
        label="Períodos dos cursos de graduação", min_value=1, max_value=10, initial=PERIODOS_GRADUACAO_PADRAO,
        required=False,
        help_text="Somente na planilha de cursos: quantidade de períodos dada às graduações criadas sem essa "
                  "coluna (o mais comum é 8). Pode ser ajustada depois em Cadastros › Cursos.",
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["semestre"].initial = SemestreLetivo.atual()

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        if not arquivo.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Envie um arquivo .xlsx (Excel).")
        if arquivo.size > TAMANHO_MAXIMO:
            raise forms.ValidationError("Arquivo maior que 2 MB.")
        return arquivo

    def clean(self):
        dados = super().clean()
        cls = IMPORTADORES.get(dados.get("tipo"))
        if cls and cls.usa_semestre and not dados.get("semestre") and cls.chave != "alocacao":
            self.add_error("semestre", "Escolha o semestre para este tipo de planilha.")
        return dados
