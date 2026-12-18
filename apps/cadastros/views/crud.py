"""Views genéricas dos cadastros (listar, incluir, editar, excluir) usando `crud.CADASTROS`."""
from django.contrib import messages
from django.core.exceptions import FieldDoesNotExist, PermissionDenied
from django.core.paginator import Paginator
from django.db.models import ProtectedError, Q, RestrictedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from ..crud import CADASTROS, POR_SLUG, limitar_formulario
from ..models import Curso, SemestreLetivo


def _valor(obj, acessor):
    if callable(acessor):
        return acessor(obj)
    if acessor == "__str__":
        return str(obj)
    try:
        campo = obj._meta.get_field(acessor)
    except FieldDoesNotExist:
        campo = None
    if campo is not None and getattr(campo, "choices", None):
        return getattr(obj, f"get_{acessor}_display")()
    valor = getattr(obj, acessor)
    if callable(valor):
        valor = valor()
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    return "" if valor is None else valor


class _Base(View):
    acao = "view"

    def dispatch(self, request, *args, **kwargs):
        self.cad = POR_SLUG.get(kwargs["slug"])
        if self.cad is None:
            raise Http404
        if not request.user.has_perm(self.cad.perm(self.acao)):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def ctx(self, **extra):
        u = self.request.user
        return {
            "cad": self.cad,
            "pode_incluir": u.has_perm(self.cad.perm("add")),
            "pode_editar": u.has_perm(self.cad.perm("change")),
            "pode_excluir": u.has_perm(self.cad.perm("delete")),
            **extra,
        }

    def url_lista(self):
        return reverse("cadastros:lista", args=[self.cad.slug])

    def consulta(self):
        """Registros que o usuário pode ver/alterar (a Coordenação só os dos seus cursos)."""
        return self.cad.limitar(self.cad.model.objects.all(), self.request.user)


class IndiceCadastrosView(View):
    def get(self, request):
        grupos = {}
        for c in CADASTROS:
            if request.user.has_perm(c.perm("view")):
                grupos.setdefault(c.grupo, []).append(c)
        if request.user.has_perm("relatorios.change_configuracaorelatorio"):
            grupos.setdefault("Relatórios", []).append({
                "titulo": "Cabeçalho e rodapé", "url": reverse("cadastros:cabecalho_rodape"),
                "descricao": "Nome da instituição, logo e data/hora nos relatórios impressos e planilhas"})
        if not grupos:
            raise PermissionDenied
        return render(request, "cadastros/indice.html", {"grupos": grupos.items()})


class ListaView(_Base):
    def _valor_filtro(self, nome):
        """Valor escolhido no filtro. O filtro de semestre, se não foi mexido, abre no semestre ativo;
        "Todos" chega como valor vazio e mostra todos os semestres."""
        if nome in self.request.GET:
            return self.request.GET.get(nome, "")
        if nome == self.cad.por_semestre and self.semestre_ativo:
            return str(self.semestre_ativo.pk)
        return ""

    def _filtros(self, qs):
        ativos, opcoes = {}, []
        for nome in self.cad.filtros:
            caminho = nome.split("__")
            model = self.cad.model
            campo = None
            for parte in caminho:
                campo = model._meta.get_field(parte)
                model = campo.related_model or model
            rotulo = " › ".join(str(n) for n in ([campo.verbose_name] if len(caminho) == 1 else
                                [self.cad.model._meta.get_field(caminho[0]).verbose_name, campo.verbose_name]))
            if campo.is_relation:
                relacionados = campo.related_model.objects.all()
                cursos = self.request.user.cursos_limitados if self.cad.por_curso else None
                if campo.related_model is Curso and cursos is not None:
                    relacionados = relacionados.filter(pk__in=cursos)
                escolhas = [(str(o.pk), str(o)) for o in relacionados[:300]]
            elif campo.choices:
                escolhas = [(str(k), v) for k, v in campo.flatchoices]
            elif campo.get_internal_type() == "BooleanField":
                escolhas = [("1", "Sim"), ("0", "Não")]
            else:
                valores = qs.order_by(nome).values_list(nome, flat=True).distinct()
                escolhas = [(str(v), str(v)) for v in valores if v not in (None, "")]
            valor = self._valor_filtro(nome)
            if nome == self.cad.por_semestre:
                rotulo = "Semestre"
            if valor:
                if campo.get_internal_type() == "BooleanField":
                    qs = qs.filter(**{nome: valor == "1"})
                else:
                    qs = qs.filter(**{nome: valor})
                ativos[nome] = valor
            opcoes.append({"nome": nome, "rotulo": str(rotulo).capitalize(), "escolhas": escolhas, "valor": valor})
        return qs.distinct() if ativos else qs, opcoes

    def _semestre_exibido(self, filtros):
        """Texto do aviso "Mostrando ..." das listas que dependem de semestre."""
        filtro = next((f for f in filtros if f["nome"] == self.cad.por_semestre), None)
        if filtro is None:
            return None
        if not filtro["valor"]:
            return {"todos": True}
        semestre = SemestreLetivo.objects.filter(pk=filtro["valor"]).first()
        return {"semestre": semestre, "ativo": semestre is not None and semestre == self.semestre_ativo}

    def get(self, request, slug):
        self.semestre_ativo = SemestreLetivo.atual() if self.cad.por_semestre else None
        qs = self.consulta()
        if self.cad.select_related:
            qs = qs.select_related(*self.cad.select_related)
        busca = request.GET.get("q", "").strip()
        if busca and self.cad.busca:
            cond = Q()
            for campo in self.cad.busca:
                cond |= Q(**{f"{campo}__icontains": busca})
            qs = qs.filter(cond).distinct()
        qs, filtros = self._filtros(qs)
        pagina = Paginator(qs, 50).get_page(request.GET.get("pagina"))
        linhas = [(o, [_valor(o, a) for _, a in self.cad.colunas]) for o in pagina]
        params = request.GET.copy()
        params.pop("pagina", None)
        return render(request, "cadastros/lista.html", self.ctx(
            linhas=linhas, pagina=pagina, busca=busca, filtros=filtros, total=pagina.paginator.count,
            colunas=[t for t, _ in self.cad.colunas], params=params.urlencode(),
            semestre_exibido=self._semestre_exibido(filtros),
        ))


class FormularioView(_Base):
    def dispatch(self, request, *args, **kwargs):
        self.acao = "change" if "pk" in kwargs else "add"
        return super().dispatch(request, *args, **kwargs)

    def _objeto(self):
        if "pk" in self.kwargs:
            return get_object_or_404(self.consulta(), pk=self.kwargs["pk"])
        return None

    def _form(self, *args, **kwargs):
        return limitar_formulario(self.cad.get_form_class()(*args, **kwargs), self.request.user)

    def _render(self, form, obj):
        return render(request=self.request, template_name="cadastros/form.html",
                      context=self.ctx(form=form, obj=obj))

    def get(self, request, slug, pk=None):
        obj = self._objeto()
        Form = self.cad.get_form_class()
        initial = {k: v for k, v in request.GET.items() if k in Form.base_fields}
        return self._render(self._form(instance=obj, initial=initial), obj)

    def post(self, request, slug, pk=None):
        obj = self._objeto()
        form = self._form(request.POST, instance=obj)
        if not form.is_valid():
            return self._render(form, obj)
        salvo = form.save()
        messages.success(request, f"{self.cad.nome.capitalize()} “{salvo}” salvo(a).")
        if "salvar_e_novo" in request.POST:
            return redirect("cadastros:novo", slug=self.cad.slug)
        if self.cad.detalhe_url:
            return redirect(self.cad.detalhe_url, pk=salvo.pk)
        return redirect(self.url_lista())


class ExcluirView(_Base):
    acao = "delete"

    def get(self, request, slug, pk):
        obj = get_object_or_404(self.consulta(), pk=pk)
        return render(request, "cadastros/excluir.html", self.ctx(obj=obj))

    def post(self, request, slug, pk):
        obj = get_object_or_404(self.consulta(), pk=pk)
        try:
            obj.delete()
        except (ProtectedError, RestrictedError) as exc:
            objs = getattr(exc, "protected_objects", None) or getattr(exc, "restricted_objects", [])
            usados = sorted({str(o._meta.verbose_name_plural) for o in objs})
            messages.error(request, f"Não é possível excluir “{obj}”: está em uso"
                                    + (f" ({', '.join(usados)})." if usados else "."))
            return redirect(self.url_lista())
        messages.success(request, f"“{obj}” excluído(a).")
        return redirect(self.url_lista())
