import logging
import threading
from collections import defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import close_old_connections, connection
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import FormView

from apps.cadastros.choices import ORDEM_TURNO, Turno
from apps.cadastros.models import SemestreLetivo

from ..forms import ExcecaoDistribuicaoForm, ExcecaoNoturnoForm, GerarGradeForm, RegraDocenteForm
from ..models import GradeHorario, GradeManual, ProgressoGeracao, RegraExcecao
from ..services.gerador import GeracaoInviavel, gerar_e_salvar
from ..services.premissas import OBRIGATORIA, PREMISSAS

logger = logging.getLogger(__name__)


def excecoes_distribuicao(semestre):
    return (RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.AULAS_JUNTAS)
            .filter(Q(semestre=semestre) | Q(semestre__isnull=True))
            .filter(atribuicao__turma__semestre=semestre)
            .select_related("atribuicao__turma", "atribuicao__disciplina", "atribuicao__professor")
            .order_by("atribuicao__turma__curso__sigla", "atribuicao__turma__etapa", "atribuicao__disciplina__nome"))


def excecoes_noturno(semestre):
    return (RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO)
            .filter(Q(semestre=semestre) | Q(semestre__isnull=True))
            .select_related("curso", "disciplina").order_by("curso__sigla", "disciplina__etapa", "disciplina__nome"))


def regras_docentes(semestre):
    return (RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.PROFESSOR_INDISPONIVEL)
            .filter(Q(semestre=semestre) | Q(semestre__isnull=True))
            .select_related("professor").prefetch_related("horarios").order_by("professor__nome_ordem"))


class GerarGradeView(PermissionRequiredMixin, FormView):
    permission_required = "horarios.add_gradehorario"
    template_name = "horarios/gerar.html"
    form_class = GerarGradeForm

    def dispatch(self, request, *args, **kwargs):
        self.semestre = SemestreLetivo.atual()
        if self.semestre is None and request.user.is_authenticated:
            messages.warning(request, "Cadastre um semestre letivo antes de gerar o horário.")
            return redirect("cadastros:novo", "semestres")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "semestre": self.semestre}

    def get_initial(self):
        inicial = super().get_initial()
        pk = self.request.GET.get("grade_manual")
        if pk and pk.isdigit():
            inicial["grade_manual"] = GradeManual.objects.filter(pk=pk, semestre=self.semestre).first()
        return inicial

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = ctx["form"]
        marcadas = set(form["premissas"].value() or [])
        premissas = [(p, (not p.desativavel) or p.codigo in marcadas) for p in PREMISSAS]
        regra_form = kwargs.get("regra_form") or RegraDocenteForm()
        for campo in regra_form.fields.values():  # os campos ficam dentro do formulário de geração
            campo.widget.attrs["form"] = "form-regra-docente"
        por_turno = defaultdict(list)
        for opcao in regra_form["horarios"]:
            por_turno[opcao.data["value"].instance.turno].append(opcao)
        ctx.update(
            semestre=self.semestre,
            premissas_grupos=[
                ("Sempre aplicadas",
                 "Regras básicas do horário. Não podem ser desligadas e nunca são violadas.",
                 [x for x in premissas if not x[0].desativavel]),
                ("Obrigatórias, se marcadas",
                 "Marcadas, o gerador nunca as viola. Desmarque para ignorá-las só nesta geração.",
                 [x for x in premissas if x[0].desativavel and x[0].tipo == OBRIGATORIA]),
                ("Preferências (quando possível)",
                 "O gerador tenta cumprir; quando não consegue, o horário sai assim mesmo e o "
                 "descumprimento aparece como aviso.",
                 [x for x in premissas if x[0].tipo != OBRIGATORIA]),
            ],
            regra_form=regra_form,
            excecao_form=_excecao_form(self.semestre),
            excecoes_distribuicao=excecoes_distribuicao(self.semestre),
            excecao_noturno_form=_excecao_noturno_form(),
            excecoes_noturno=excecoes_noturno(self.semestre),
            horarios_por_turno=[(Turno(t).label, por_turno[t]) for t in ORDEM_TURNO if por_turno.get(t)],
            regras_docentes=regras_docentes(self.semestre),
        )
        return ctx

    def form_valid(self, form):
        dados = form.cleaned_data
        parametros = dict(
            nome=dados["nome"], tentativas=dados["tentativas"], semente=dados["semente"],
            grade_base_id=dados["grade_base"].pk if dados["grade_base"] else None,
            grade_manual_id=dados["grade_manual"].pk if dados["grade_manual"] else None,
            desativadas=form.desativadas, alocar_docentes=dados["alocar_docentes"],
        )
        if self.request.headers.get("X-Geracao") == "segundo-plano":
            # A tela mostra a barra de progresso e consulta o andamento enquanto o horário é gerado.
            progresso = ProgressoGeracao.objects.create(usuario=self.request.user, total=dados["tentativas"])
            threading.Thread(
                target=_gerar_em_segundo_plano, daemon=True,
                args=(progresso.pk, self.semestre.pk, self.request.user.pk, parametros),
            ).start()
            return JsonResponse({"progresso": reverse("horarios:progresso", args=[progresso.pk])})
        try:
            grade = _gerar(self.semestre, self.request.user, parametros)
        except GeracaoInviavel as e:
            if e.lote:
                messages.warning(self.request, _texto_sugestoes(e))
                return redirect("horarios:sugestoes", lote=e.lote)
            for linha in _texto_inviavel(e).splitlines():
                form.add_error(None, linha)
            return super().form_invalid(form)
        messages.success(self.request, f"Horário '{grade.nome}' gerado. Confira a validação abaixo.")
        return redirect("horarios:detalhe", pk=grade.pk)

    def form_invalid(self, form):
        if self.request.headers.get("X-Geracao") == "segundo-plano":
            erros = [f"{form[c].label}: {e}" if c in form.fields else e
                     for c, lista in form.errors.items() for e in lista]
            return JsonResponse({"erros": erros}, status=400)
        return super().form_invalid(form)


def _texto_inviavel(e: GeracaoInviavel) -> str:
    feitas = f" em {e.tentativas} tentativa(s)" if e.tentativas else ""
    return "\n".join(
        [f"Horário descartado: não foi possível cumprir todas as regras obrigatórias{feitas}. Nada foi salvo."]
        + e.motivos
        + ["O que fazer: ajuste os cadastros indicados (preferências, regras, carga), desmarque a premissa "
           "envolvida ou aumente as tentativas em “Opções avançadas”."])


def _texto_sugestoes(e: GeracaoInviavel) -> str:
    return (f"Nenhuma tentativa cumpriu todas as premissas obrigatórias. Foram salvas {e.sugestoes} sugestão(ões) "
            "de horário que quebram alguma premissa do grupo “Obrigatórias, se marcadas”: veja qual e onde.")


def _gerar(semestre, usuario, p, progresso=None):
    grade_base = GradeHorario.objects.filter(pk=p["grade_base_id"]).first() if p["grade_base_id"] else None
    grade_manual = GradeManual.objects.filter(pk=p["grade_manual_id"]).first() if p.get("grade_manual_id") else None
    return gerar_e_salvar(
        semestre, p["nome"], usuario=usuario, tentativas=p["tentativas"], semente=p["semente"],
        grade_base=grade_base, grade_manual=grade_manual, desativadas=p["desativadas"], alocar_docentes=p["alocar_docentes"],
        progresso=progresso,
    )


def _gerar_em_segundo_plano(progresso_id, semestre_id, usuario_id, parametros):
    from django.contrib.auth import get_user_model

    close_old_connections()
    registro = ProgressoGeracao.objects.filter(pk=progresso_id)
    try:
        # Limpa registros antigos de gerações já concluídas.
        ProgressoGeracao.objects.filter(criado_em__lt=timezone.now() - timedelta(days=1)).delete()
        semestre = SemestreLetivo.objects.get(pk=semestre_id)
        usuario = get_user_model().objects.get(pk=usuario_id)

        def avancar(feitas, total, etapa=None):
            registro.update(feitas=feitas, total=total, etapa=(etapa or f"Tentativa {feitas} de {total}")[:120])

        registro.update(etapa="Alocando docentes e carregando os dados" if parametros["alocar_docentes"]
                        else "Carregando os dados")
        grade = _gerar(semestre, usuario, parametros, progresso=avancar)
        registro.update(grade=grade, concluido=True, etapa="Concluído")
    except GeracaoInviavel as e:
        if e.lote:
            registro.update(sugestoes_lote=e.lote, erro="", concluido=True, etapa="Sugestões prontas")
        else:
            registro.update(erro=_texto_inviavel(e), concluido=True, etapa="Descartado")
    except Exception as e:  # noqa: BLE001 - o erro é mostrado na tela
        logger.exception("Falha ao gerar o horário")
        registro.update(erro=str(e) or e.__class__.__name__, concluido=True, etapa="Erro")
    finally:
        connection.close()


class ProgressoGeracaoView(PermissionRequiredMixin, View):
    permission_required = "horarios.add_gradehorario"

    def get(self, request, pk):
        p = get_object_or_404(ProgressoGeracao, pk=pk, usuario=request.user)
        resposta = {"feitas": p.feitas, "total": p.total, "etapa": p.etapa, "concluido": p.concluido,
                    "erro": p.erro}
        if p.grade_id:
            messages.success(request, f"Horário '{p.grade.nome}' gerado. Confira a validação abaixo.")
            resposta["url"] = reverse("horarios:detalhe", args=[p.grade_id])
            p.delete()
        elif p.sugestoes_lote:
            n = GradeHorario.objects.filter(sugestao_lote=p.sugestoes_lote).count()
            messages.warning(request, _texto_sugestoes(GeracaoInviavel([], sugestoes=n)))
            resposta["url"] = reverse("horarios:sugestoes", args=[p.sugestoes_lote])
            p.delete()
        return JsonResponse(resposta)


class RegraDocenteCriarView(PermissionRequiredMixin, View):
    permission_required = "horarios.add_regraexcecao"

    def post(self, request):
        semestre = SemestreLetivo.atual()
        form = RegraDocenteForm(request.POST)
        if form.is_valid():
            regra = form.criar(semestre)
            messages.success(request, f"Regra incluída: {regra.descricao}.")
        else:
            erros = "; ".join(e for lista in form.errors.values() for e in lista)
            messages.error(request, f"Regra não incluída: {erros}")
        return redirect(reverse("horarios:gerar") + "#regras-docentes")


def _excecao_form(semestre, data=None):
    form = ExcecaoDistribuicaoForm(data, semestre=semestre)
    for campo in form.fields.values():  # os campos ficam dentro do formulário de geração
        campo.widget.attrs["form"] = "form-excecao-distribuicao"
    return form


class ExcecaoDistribuicaoCriarView(PermissionRequiredMixin, View):
    permission_required = "horarios.add_regraexcecao"

    def post(self, request):
        semestre = SemestreLetivo.atual()
        form = _excecao_form(semestre, request.POST)
        if form.is_valid():
            regra = form.criar(semestre)
            messages.success(request, f"Exceção incluída: {regra.descricao}.")
        else:
            erros = "; ".join(e for lista in form.errors.values() for e in lista)
            messages.error(request, f"Exceção não incluída: {erros}")
        return redirect(reverse("horarios:gerar") + "#excecoes-distribuicao")


class ExcecaoDistribuicaoExcluirView(PermissionRequiredMixin, View):
    permission_required = "horarios.delete_regraexcecao"

    def post(self, request, pk):
        get_object_or_404(RegraExcecao, pk=pk, tipo=RegraExcecao.Tipo.AULAS_JUNTAS).delete()
        messages.success(request, "Exceção excluída.")
        return redirect(reverse("horarios:gerar") + "#excecoes-distribuicao")


def _excecao_noturno_form(data=None):
    form = ExcecaoNoturnoForm(data)
    for campo in form.fields.values():  # os campos ficam dentro do formulário de geração
        campo.widget.attrs["form"] = "form-excecao-noturno"
    return form


class ExcecaoNoturnoCriarView(PermissionRequiredMixin, View):
    permission_required = "horarios.add_regraexcecao"

    def post(self, request):
        form = _excecao_noturno_form(request.POST)
        if form.is_valid():
            regra = form.criar(SemestreLetivo.atual())
            alvo = regra.disciplina.nome if regra.disciplina else "todas as disciplinas"
            messages.success(request, f"Exceção incluída: {regra.curso.sigla} – {alvo} ({regra.descricao}).")
        else:
            erros = "; ".join(e for lista in form.errors.values() for e in lista)
            messages.error(request, f"Exceção não incluída: {erros}")
        return redirect(reverse("horarios:gerar") + "#excecoes-noturno")


class ExcecaoNoturnoExcluirView(PermissionRequiredMixin, View):
    permission_required = "horarios.delete_regraexcecao"

    def post(self, request, pk):
        get_object_or_404(RegraExcecao, pk=pk, tipo=RegraExcecao.Tipo.NOTURNO_SEPARADO).delete()
        messages.success(request, "Exceção excluída.")
        return redirect(reverse("horarios:gerar") + "#excecoes-noturno")


class RegraDocenteExcluirView(PermissionRequiredMixin, View):
    permission_required = "horarios.delete_regraexcecao"

    def post(self, request, pk):
        regra = get_object_or_404(RegraExcecao, pk=pk, tipo=RegraExcecao.Tipo.PROFESSOR_INDISPONIVEL)
        regra.delete()
        messages.success(request, "Regra excluída.")
        return redirect(reverse("horarios:gerar") + "#regras-docentes")


class SugestoesView(PermissionRequiredMixin, View):
    """As sugestões de uma geração em que nenhum horário cumpriu todas as premissas (rascunhos:
    só para quem monta horários)."""

    permission_required = "horarios.add_gradehorario"

    def get(self, request, lote):
        from django.shortcuts import render

        grades = list(GradeHorario.objects.filter(sugestao_lote=lote).order_by("pk"))
        if not grades:
            raise Http404
        motivos = []
        linhas = grades[0].log_geracao.splitlines()
        if "Por que não houve horário cumprindo tudo:" in linhas:
            inicio = linhas.index("Por que não houve horário cumprindo tudo:") + 1
            for linha in linhas[inicio:]:
                if not linha.startswith(("Sem posição", "Fixação", "Turma ", "A turma")) and motivos:
                    break
                motivos.append(linha)
        from .grades import link_problema

        for g in grades:
            g.quebras_links = [(rotulo, [(q["onde"], link_problema(g.pk, q)) for q in lista])
                               for rotulo, lista in g.quebras_por_premissa]
        return render(request, "horarios/sugestoes.html", {"sugestoes": grades, "motivos": motivos, "lote": lote})


class ExcluirSugestoesView(PermissionRequiredMixin, View):
    permission_required = "horarios.delete_gradehorario"

    def post(self, request, lote):
        manter = request.POST.get("manter")
        qs = GradeHorario.objects.filter(sugestao_lote=lote).exclude(status="PUB")
        if manter:
            qs = qs.exclude(pk=manter)
        n = qs.count()
        qs.delete()
        messages.success(request, f"{n} sugestão(ões) excluída(s).")
        if manter:
            return redirect("horarios:detalhe", pk=manter)
        return redirect("horarios:lista")
