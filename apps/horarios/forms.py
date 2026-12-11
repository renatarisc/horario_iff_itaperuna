from django import forms

from apps.cadastros.choices import DiaSemana
from apps.cadastros.models import Atribuicao, Professor

from .models import GradeHorario, GradeManual, HorarioAula, RegraExcecao
from .services.premissas import DESATIVAVEIS


class GerarGradeForm(forms.Form):
    nome = forms.CharField(
        max_length=120, label="Nome",
        help_text="Um nome para identificar esta versão do horário (ex.: Versão 1, Proposta da Direção).",
    )
    tentativas = forms.IntegerField(
        min_value=1, max_value=1000, initial=20,
        help_text="Quantas vezes o gerador monta o horário do zero (com ordens diferentes) para ficar com o "
                  "melhor resultado (até 1000). Mais tentativas = resultado melhor, porém mais demorado: "
                  "cada tentativa leva cerca de 0,2 s (1000 tentativas ≈ 3 a 4 minutos).",
    )
    semente = forms.IntegerField(
        required=False, min_value=0,
        help_text="Opcional. Número que define o sorteio usado pelo gerador: a mesma semente com os mesmos "
                  "dados gera exatamente o mesmo horário. Vazio = sorteio novo a cada geração.",
    )
    grade_base = forms.ModelChoiceField(
        queryset=GradeHorario.objects.none(), required=False,
        label="Manter aulas fixadas do horário",
        help_text="Opcional. As aulas marcadas como fixadas neste horário são mantidas no lugar.",
    )
    grade_manual = forms.ModelChoiceField(
        queryset=GradeManual.objects.none(), required=False, label="Usar horário manual",
        empty_label="Não usar (gerar tudo automaticamente)",
        help_text="As aulas colocadas à mão neste horário manual ficam travadas: o gerador não muda nenhuma delas e só "
                  "completa as aulas que faltam.",
    )

    premissas = forms.MultipleChoiceField(
        choices=[(p.codigo, p.rotulo) for p in DESATIVAVEIS], required=False,
        initial=[p.codigo for p in DESATIVAVEIS], widget=forms.CheckboxSelectMultiple,
        label="Premissas consideradas",
    )
    alocar_docentes = forms.BooleanField(
        required=False, initial=True, label="Alocar docentes automaticamente nas disciplinas sem docente",
        help_text="Escolhe um docente da área da disciplina, equilibrando a carga horária.",
    )

    def __init__(self, *args, semestre=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["grade_base"].queryset = GradeHorario.objects.filter(semestre=semestre)
        self.fields["grade_manual"].queryset = GradeManual.objects.filter(semestre=semestre)
        self.fields["grade_manual"].label_from_instance = lambda g: f"{g.nome} ({g.aulas.count()} aulas)"

    @property
    def desativadas(self):
        marcadas = set(self.cleaned_data.get("premissas") or [])
        return sorted(p.codigo for p in DESATIVAVEIS if p.codigo not in marcadas)


class RegraDocenteForm(forms.Form):
    """Regra excepcional de um docente (ex.: não pode dar aula às 07h30)."""

    professor = forms.ModelChoiceField(queryset=Professor.objects.filter(ativo=True), label="Docente")
    dia = forms.TypedChoiceField(
        choices=[("", "Todos os dias")] + list(DiaSemana.choices), coerce=int, empty_value=None, required=False)
    horarios = forms.ModelMultipleChoiceField(
        queryset=HorarioAula.objects.order_by("inicio"), widget=forms.CheckboxSelectMultiple,
        label="Horários em que NÃO pode dar aula", required=False,
        help_text="Nenhum marcado = o dia inteiro.",
    )
    descricao = forms.CharField(label="Motivo", max_length=200, required=False)

    def criar(self, semestre):
        d = self.cleaned_data
        horarios = list(d["horarios"])
        if not d["descricao"]:
            quando = ", ".join(h.chave for h in horarios) or "o dia todo"
            dia = DiaSemana(d["dia"]).label if d["dia"] is not None else "todos os dias"
            d["descricao"] = f"{d['professor']} não pode dar aula: {dia}, {quando}"
        regra = RegraExcecao.objects.create(
            tipo=RegraExcecao.Tipo.PROFESSOR_INDISPONIVEL, semestre=semestre, dia=d["dia"],
            professor=d["professor"], descricao=d["descricao"][:255])
        regra.horarios.set(horarios)
        return regra


class ExcecaoDistribuicaoForm(forms.Form):
    """Exceção à premissa "Aulas distribuídas na semana": todas as aulas da disciplina seguidas no mesmo dia."""

    atribuicao = forms.ModelChoiceField(queryset=Atribuicao.objects.none(), label="Disciplina (turma – docente)")
    descricao = forms.CharField(label="Motivo", max_length=200, required=False)

    def __init__(self, *args, semestre=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .services.contexto import MIN_AULAS_JUNTAS

        ja = RegraExcecao.objects.filter(tipo=RegraExcecao.Tipo.AULAS_JUNTAS).values("atribuicao_id")
        self.fields["atribuicao"].queryset = (
            Atribuicao.objects.filter(turma__semestre=semestre, disciplina__aulas_semanais__gte=MIN_AULAS_JUNTAS)
            .exclude(pk__in=ja).select_related("turma", "disciplina", "professor")
            .order_by("turma__curso__sigla", "turma__etapa", "turma__identificador", "disciplina__nome"))
        self.fields["atribuicao"].label_from_instance = (
            lambda a: f"{a.turma} · {a.disciplina.nome} ({a.disciplina.aulas_semanais} tempos) · "
                      f"{a.professor or 'sem docente'}")

    def criar(self, semestre):
        a = self.cleaned_data["atribuicao"]
        descricao = self.cleaned_data["descricao"] or (
            f"{a.disciplina.nome} – {a.turma}: {a.disciplina.aulas_semanais} aulas seguidas no mesmo dia")
        return RegraExcecao.objects.create(
            tipo=RegraExcecao.Tipo.AULAS_JUNTAS, semestre=semestre, atribuicao=a, descricao=descricao[:255])


class MoverAulaForm(forms.Form):
    dia = forms.TypedChoiceField(choices=DiaSemana.choices, coerce=int)
    horario = forms.ModelChoiceField(queryset=HorarioAula.objects.all(), label="horário")
    forcar = forms.BooleanField(
        required=False, label="Forçar mesmo violando regras",
        help_text="Choques de turma, professor ou laboratório nunca podem ser forçados.",
    )


class GradeManualForm(forms.ModelForm):
    class Meta:
        model = GradeManual
        fields = ["nome"]
        help_texts = {"nome": "Ex.: Horário da Direção, Física e Química fixas."}
