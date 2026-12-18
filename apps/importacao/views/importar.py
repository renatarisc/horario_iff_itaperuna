import base64

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views import View

from apps.cadastros.models import SemestreLetivo
from apps.core.mixins import DirecaoRequiredMixin

from ..forms import ImportacaoForm
from django.http import Http404, HttpResponse

from ..importadores import IMPORTADORES
from ..modelos import modelo, nome_arquivo, todos_os_modelos
from ..models import ImportacaoRealizada
from ..servico import importar

CHAVE_SESSAO = "importacao_pendente"


class ImportarView(DirecaoRequiredMixin, View):
    """1) Envia a planilha e vê a prévia (nada é gravado). 2) Confirma para gravar."""

    template_name = "importacao/importar.html"

    @staticmethod
    def _ultimas_importacoes():
        """Uma linha por planilha, na ordem recomendada, com a importação confirmada mais recente."""
        ultimas = {}
        for reg in ImportacaoRealizada.objects.select_related("usuario"):  # mais recentes primeiro
            ultimas.setdefault(reg.tipo, reg)
        return [{"titulo": c.titulo, "registro": ultimas.get(chave)} for chave, c in IMPORTADORES.items()]

    def _render(self, request, form, relatorio=None, pendente=False):
        return render(request, self.template_name, {
            "ultimas_importacoes": self._ultimas_importacoes(),
            "form": form, "relatorio": relatorio, "pendente": pendente,
            # Dicionários, não as classes: o template "chamaria" uma classe ao acessá-la.
            "importadores": [
                {"chave": chave, "titulo": c.titulo, "descricao": c.descricao, "colunas": c.colunas_descritas()}
                for chave, c in IMPORTADORES.items()
            ],
        })

    def get(self, request):
        request.session.pop(CHAVE_SESSAO, None)
        return self._render(request, ImportacaoForm())

    def post(self, request):
        if "confirmar" in request.POST:
            return self._confirmar(request)
        form = ImportacaoForm(request.POST, request.FILES)
        if not form.is_valid():
            return self._render(request, form)
        conteudo = form.cleaned_data["arquivo"].read()
        tipo, semestre = form.cleaned_data["tipo"], form.cleaned_data["semestre"]
        opcoes = {"periodos_graduacao": form.cleaned_data.get("periodos_graduacao")}
        relatorio = importar(tipo, conteudo, semestre=semestre, aplicar=False, opcoes=opcoes)
        houve_mudanca = relatorio.criados or relatorio.atualizados
        if houve_mudanca:
            request.session[CHAVE_SESSAO] = {
                "tipo": tipo,
                "semestre": semestre.pk if semestre else None,
                "nome": form.cleaned_data["arquivo"].name,
                "conteudo": base64.b64encode(conteudo).decode(),
                "opcoes": opcoes,
            }
        return self._render(request, form, relatorio, pendente=bool(houve_mudanca))

    def _confirmar(self, request):
        dados = request.session.pop(CHAVE_SESSAO, None)
        if not dados:
            messages.error(request, "Nenhuma importação pendente. Envie a planilha novamente.")
            return redirect("importacao:importar")
        semestre = SemestreLetivo.objects.filter(pk=dados["semestre"]).first() if dados["semestre"] else None
        importar(dados["tipo"], base64.b64decode(dados["conteudo"]), semestre=semestre, aplicar=True,
                 opcoes=dados.get("opcoes"))
        # Só a faixa de confirmação: o resumo já foi visto na prévia e repeti-lo confundia.
        ImportacaoRealizada.objects.create(tipo=dados["tipo"], nome_arquivo=dados["nome"], semestre=semestre,
                                           usuario=request.user)
        titulo = IMPORTADORES[dados["tipo"]].titulo
        messages.success(request, f"Importação concluída: {titulo} (planilha “{dados['nome']}”).")
        return redirect("importacao:importar")


class ModeloPlanilhaView(DirecaoRequiredMixin, View):
    """Planilha vazia, só com o cabeçalho, de um tipo de importação."""

    def get(self, request, chave):
        if chave not in IMPORTADORES:
            raise Http404("Tipo de planilha desconhecido.")
        resp = HttpResponse(modelo(chave), content_type=XLSX)
        resp["Content-Disposition"] = f'attachment; filename="{nome_arquivo(chave)}"'
        return resp


class TodosModelosView(DirecaoRequiredMixin, View):
    """Todos os modelos de planilha num .zip (um .xlsx por tipo, na ordem recomendada)."""

    def get(self, request):
        resp = HttpResponse(todos_os_modelos(), content_type="application/zip")
        resp["Content-Disposition"] = 'attachment; filename="modelos-de-planilhas.zip"'
        return resp


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
