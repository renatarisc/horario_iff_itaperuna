from collections import defaultdict
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.generic import FormView, TemplateView

from apps.core.texto import normalizar

from ..choices import MIN_TURNOS_PREFERENCIA, DiaSemana, Turno
from ..forms import PreferenciasForm
from ..models import PreferenciaTurno, Professor, SemestreLetivo


class PreferenciasView(FormView):
    """O professor marca os turnos disponíveis no semestre ativo (ou no `?semestre=<id>` informado).

    Sem `professor_id` na URL: edita as do próprio usuário.
    Com `professor_id`: somente a Direção de Ensino.
    """

    template_name = "cadastros/preferencias.html"
    form_class = PreferenciasForm

    def dispatch(self, request, *args, **kwargs):
        sid = request.GET.get("semestre", "")
        self.semestre = get_object_or_404(SemestreLetivo, pk=sid) if sid.isdigit() else SemestreLetivo.atual()
        if self.semestre is None:
            raise Http404("Nenhum semestre letivo cadastrado.")
        pid = kwargs.get("professor_id")
        if pid is None:
            self.professor = getattr(request.user, "professor", None)
            if self.professor is None:
                messages.warning(request, "Seu usuário não está vinculado a um cadastro de professor.")
                return redirect("core:inicio")
        else:
            if not request.user.eh_diretor:
                raise PermissionDenied
            self.professor = get_object_or_404(Professor, pk=pid)
        return super().dispatch(request, *args, **kwargs)

    def _atuais(self):
        return PreferenciaTurno.objects.filter(professor=self.professor, semestre=self.semestre)

    def get_initial(self):
        return {"turnos": [f"{p.dia}-{p.turno}" for p in self._atuais()]}

    @transaction.atomic
    def form_valid(self, form):
        self._atuais().delete()
        PreferenciaTurno.objects.bulk_create([
            PreferenciaTurno(professor=self.professor, semestre=self.semestre, dia=dia, turno=turno)
            for dia, turno in form.cleaned_data["turnos"]
        ])
        messages.success(self.request, "Preferências salvas.")
        return redirect(self.request.get_full_path())

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = ctx["form"]
        marcados = set(form["turnos"].value() or [])
        ctx.update(
            professor=self.professor,
            semestre=self.semestre,
            turnos=Turno.choices,
            linhas=[
                (dia, [(f"{dia.value}-{t}", f"{dia.value}-{t}" in marcados) for t, _ in Turno.choices])
                for dia in DiaSemana
            ],
        )
        return ctx


class PreferenciasTurnoView(PermissionRequiredMixin, TemplateView):
    """Cadastro das preferências de turno pela Direção, num quadro dia × turno.

    Um único campo de semestre vale para a tela inteira: o lançamento (docente + quadro)
    e a visualização (o quadro de cada docente com preferências no semestre).
    """

    permission_required = "cadastros.view_preferenciaturno"
    template_name = "cadastros/preferencias_turno.html"

    def dispatch(self, request, *args, **kwargs):
        sid = (request.POST.get("semestre") or request.GET.get("semestre") or "")
        self.semestre = get_object_or_404(SemestreLetivo, pk=sid) if sid.isdigit() else SemestreLetivo.atual()
        if self.semestre is None:
            raise Http404("Nenhum semestre letivo cadastrado.")
        return super().dispatch(request, *args, **kwargs)

    def _url(self, **extra):
        return reverse("cadastros:lista", args=["preferencias-turno"]) + "?" + urlencode(
            {"semestre": self.semestre.pk, **extra})

    def post(self, request, *args, **kwargs):
        if request.POST.get("acao") == "excluir":
            if not request.user.has_perm("cadastros.delete_preferenciaturno"):
                raise PermissionDenied
            professor = get_object_or_404(Professor, pk=request.POST.get("professor"))
            PreferenciaTurno.objects.filter(professor=professor, semestre=self.semestre).delete()
            messages.success(request, f"Preferências de {professor} em {self.semestre} excluídas.")
            return redirect(self._url())
        if not (request.user.has_perm("cadastros.add_preferenciaturno")
                and request.user.has_perm("cadastros.change_preferenciaturno")):
            raise PermissionDenied
        professor = Professor.objects.filter(pk=request.POST.get("professor") or 0, ativo=True).first()
        form = PreferenciasForm(request.POST)
        if professor is None or not form.is_valid():
            if professor is None:
                form.is_valid()
                form.add_error(None, "Escolha o docente.")
            return self.render_to_response(self.get_context_data(form=form, professor=professor))
        with transaction.atomic():
            PreferenciaTurno.objects.filter(professor=professor, semestre=self.semestre).delete()
            PreferenciaTurno.objects.bulk_create([
                PreferenciaTurno(professor=professor, semestre=self.semestre, dia=dia, turno=turno)
                for dia, turno in form.cleaned_data["turnos"]
            ])
        messages.success(request, f"Preferências de {professor} em {self.semestre} salvas.")
        return redirect(self._url() + f"#docente-{professor.pk}")

    def get_context_data(self, form=None, professor=None, **kwargs):
        ctx = super().get_context_data(**kwargs)
        u = self.request.user
        prefs = PreferenciaTurno.objects.filter(semestre=self.semestre).select_related("professor")
        por_prof = defaultdict(set)
        nomes = {}
        for p in prefs:
            por_prof[p.professor_id].add(f"{p.dia}-{p.turno}")
            nomes[p.professor_id] = p.professor
        if professor is None and form is None:
            pid = self.request.GET.get("professor", "")
            professor = Professor.objects.filter(pk=pid).first() if pid.isdigit() else None
        if form is None:
            form = PreferenciasForm(initial={"turnos": sorted(por_prof.get(professor.pk, set())) if professor else []})
        marcados = set(form["turnos"].value() or [])
        busca = normalizar(self.request.GET.get("q", ""))
        quadros = [
            {"professor": nomes[pid], "total": len(v), "abaixo": len(v) < MIN_TURNOS_PREFERENCIA,
             "linhas": _linhas(v)}
            for pid, v in por_prof.items() if not busca or busca in normalizar(nomes[pid].nome)
        ]
        quadros.sort(key=lambda q: q["professor"].nome_ordem)
        ativos = Professor.objects.filter(ativo=True).order_by("nome_ordem")
        ctx.update(
            semestre=self.semestre,
            semestres=SemestreLetivo.objects.all(),
            form=form,
            professor=professor,
            professores=[(p, p.pk in por_prof) for p in ativos],
            sem_preferencias=[p for p in ativos if p.pk not in por_prof],
            turnos=Turno.choices,
            linhas=_linhas(marcados),
            quadros=quadros,
            busca=self.request.GET.get("q", ""),
            minimo=MIN_TURNOS_PREFERENCIA,
            pode_lancar=u.has_perm("cadastros.add_preferenciaturno") and u.has_perm("cadastros.change_preferenciaturno"),
            pode_excluir=u.has_perm("cadastros.delete_preferenciaturno"),
        )
        return ctx


def _linhas(marcados):
    return [(dia, [(f"{dia.value}-{t}", f"{dia.value}-{t}" in marcados, nome) for t, nome in Turno.choices])
            for dia in DiaSemana]
