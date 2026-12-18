"""Cadastros mantidos dentro do próprio sistema (sem o painel administrativo do Django).

Cada `Cadastro` descreve um modelo: campos do formulário, colunas da listagem,
busca e filtros. As views genéricas em `views/crud.py` usam este registro e as
permissões do Django (`app.view_modelo`, `app.add_modelo`...).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from django import forms
from django.contrib.auth.models import Group
from django.db.models import Q

from apps.cadastros.choices import Nivel, TurnoCurso
from apps.contas.models import Usuario
from apps.horarios.models import AtividadeLaboratorio, GrupoReserva, HorarioAula, RegraExcecao

from .models import (
    AreaConhecimento, AtividadeEnsino, Atribuicao, Curso, Disciplina, Laboratorio, MatrizCurricular, PerfilRAD,
    PreferenciaTurno, Professor, SemestreLetivo, Turma,
)


@dataclass
class Cadastro:
    slug: str
    model: type
    grupo: str
    campos: list[str] | None = None
    colunas: list[tuple[str, str | Callable]] = field(default_factory=list)
    busca: list[str] = field(default_factory=list)
    filtros: list[str] = field(default_factory=list)
    form_class: type | None = None
    descricao: str = ""
    select_related: list[str] = field(default_factory=list)
    acoes_linha: list[tuple[str, str]] = field(default_factory=list)  # (rótulo, nome da url com pk)
    detalhe_url: str | None = None  # url (com pk) usada no lugar de "editar" ao clicar no item
    # Filtro que liga o registro ao semestre (ex.: "semestre", "turma__semestre"). Quando definido,
    # a lista abre mostrando só o semestre ativo; o filtro permite ver outro semestre ou todos.
    por_semestre: str | None = None
    # Caminho até o curso (ex.: "curso", "turma__curso"): a Coordenação só vê e altera os seus cursos.
    por_curso: str | None = None

    def limitar(self, qs, user):
        """Restringe a consulta aos cursos do coordenador (sem efeito para os demais usuários)."""
        cursos = getattr(user, "cursos_limitados", None)
        if self.por_curso and cursos is not None:
            qs = qs.filter(**{f"{self.por_curso}__in": cursos})
        return qs

    @property
    def meta(self):
        return self.model._meta

    @property
    def titulo(self):
        nome = str(self.meta.verbose_name_plural)
        return nome[:1].upper() + nome[1:]

    @property
    def nome(self):
        return self.meta.verbose_name

    def perm(self, acao):
        return f"{self.meta.app_label}.{acao}_{self.meta.model_name}"

    def get_form_class(self):
        if self.form_class:
            return self.form_class
        widgets = {}
        for f in self.meta.many_to_many:
            if self.campos is None or f.name in self.campos:
                widgets[f.name] = forms.CheckboxSelectMultiple
        return forms.modelform_factory(self.model, fields=self.campos or "__all__", widgets=widgets)


# ---------------------------------------------------------------- formulários específicos
class SemestreForm(forms.ModelForm):
    class Meta:
        model = SemestreLetivo
        fields = ["ano", "semestre", "ativo"]
        help_texts = {"ativo": "Ao marcar, os demais semestres deixam de ser o ativo."}

    def validate_unique(self):
        exclusoes = self._get_validation_exclusions() | {"ativo"}
        try:
            self.instance.validate_unique(exclude=exclusoes)
            self.instance.validate_constraints(exclude=exclusoes)
        except forms.ValidationError as e:
            self._update_errors(e)

    def save(self, commit=True):
        obj = super().save(commit=False)
        if commit:
            if obj.ativo:
                SemestreLetivo.objects.exclude(pk=obj.pk).filter(ativo=True).update(ativo=False)
            obj.save()
        return obj


class UsuarioForm(forms.ModelForm):
    senha = forms.CharField(
        label="Senha", required=False,
        # "new-password": o navegador não preenche com a senha salva de quem está usando o sistema.
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
        help_text="Obrigatória ao criar. Ao editar, deixe vazio para manter a senha atual (mínimo 10 caracteres).",
    )

    class Meta:
        model = Usuario
        fields = ["username", "first_name", "last_name", "email", "groups", "cursos_coordenados", "is_active"]
        widgets = {"groups": forms.CheckboxSelectMultiple, "cursos_coordenados": forms.CheckboxSelectMultiple,
                   # cadastro de outra pessoa: sem o preenchimento automático do login de quem está usando
                   "username": forms.TextInput(attrs={"autocomplete": "off"}),
                   "email": forms.EmailInput(attrs={"autocomplete": "off"})}
        labels = {"groups": "Grupos de acesso", "is_active": "Ativo"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["groups"].queryset = Group.objects.order_by("name")
        self.fields["cursos_coordenados"].queryset = Curso.objects.order_by("sigla")
        self.fields["cursos_coordenados"].label_from_instance = lambda c: f"{c.sigla} – {c.nome}"

    def clean(self):
        dados = super().clean()
        from apps.contas.grupos import COORDENACAO, DIRECAO
        nomes = {g.name for g in dados.get("groups") or []}
        if COORDENACAO in nomes and DIRECAO not in nomes and not dados.get("cursos_coordenados"):
            self.add_error("cursos_coordenados", "Escolha os cursos que este usuário coordena.")
        return dados

    def clean_senha(self):
        senha = self.cleaned_data.get("senha")
        if not self.instance.pk and not senha:
            raise forms.ValidationError("Informe a senha do novo usuário.")
        if senha:
            from django.contrib.auth.password_validation import validate_password
            validate_password(senha, self.instance)
        return senha

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("senha"):
            user.set_password(self.cleaned_data["senha"])
        if commit:
            user.save()
            self.save_m2m()
        return user


class AtividadeLaboratorioForm(forms.ModelForm):
    class Meta:
        model = AtividadeLaboratorio
        fields = ["semestre", "laboratorio", "descricao", "responsavel", "responsavel_externo", "dia", "horarios",
                  "observacoes"]
        widgets = {"horarios": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["semestre"].initial = SemestreLetivo.atual()
        self.fields["responsavel"].queryset = Professor.objects.filter(ativo=True)

    def clean(self):
        dados = super().clean()
        horarios = dados.get("horarios")
        if horarios and dados.get("laboratorio") and dados.get("dia") is not None and dados.get("semestre"):
            self.instance.laboratorio = dados["laboratorio"]
            self.instance.dia = dados["dia"]
            self.instance.semestre = dados["semestre"]
            try:
                self.instance.validar_horarios(horarios)
            except forms.ValidationError as e:
                self.add_error("horarios", e)
        return dados


def _cursos_e_turmas(regra):
    """Ex.: "INFO-TI (INFO 1 A, INFO 2 A), QUIM-TI" — sem turmas = todas as turmas do curso."""
    turmas = list(regra.turmas.all())
    partes = []
    for c in regra.cursos.all():
        do_curso = [str(t) for t in turmas if t.curso_id == c.id]
        partes.append(f"{c.sigla} ({', '.join(do_curso)})" if do_curso else c.sigla)
    return ", ".join(partes)


class _CheckboxTurmas(forms.CheckboxSelectMultiple):
    """Cada turma leva o curso e o semestre, usados para mostrar só as turmas dos cursos marcados."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcao = super().create_option(name, value, label, selected, index, subindex, attrs)
        turma = getattr(value, "instance", None)
        if turma is not None:
            opcao["attrs"]["data-curso"] = turma.curso_id
            opcao["attrs"]["data-semestre"] = turma.semestre_id
            opcao["attrs"]["data-etapa"] = turma.etapa
        return opcao


class RegraExcecaoForm(forms.ModelForm):
    """Regra de exceção: a tela mostra só os campos que valem para o tipo escolhido."""

    # Campo que identifica "quem" a regra atinge, por tipo (os demais são limpos ao salvar).
    ALVOS = ["cursos", "turmas", "professor", "turma", "laboratorio", "atribuicao"]
    T = RegraExcecao.Tipo
    CAMPOS_POR_TIPO = {
        T.BLOQUEIO_GERAL: ["dia", "horarios"],
        T.BLOQUEIO_CURSO: ["cursos", "turmas", "dia", "horarios", "grupos"],
        T.PROFESSOR_INDISPONIVEL: ["professor", "dia", "horarios"],
        T.TURMA_INDISPONIVEL: ["turma", "dia", "horarios"],
        T.LABORATORIO_INDISPONIVEL: ["laboratorio", "dia", "horarios"],
        T.FIXAR_AULA: ["atribuicao", "dia", "horarios"],
        T.AULAS_JUNTAS: ["atribuicao"],
        T.NOTURNO_SEPARADO: [],
    }

    # Exemplos de motivo mostrados conforme o tipo escolhido (dica abaixo do campo e texto de exemplo nele).
    DICAS_MOTIVO = {
        T.BLOQUEIO_GERAL: ("Reunião pedagógica",
                           "Ex.: Reunião pedagógica, conselho de classe, evento do campus, formação docente."),
        T.BLOQUEIO_CURSO: ("Clube de Leitura",
                           "Ex.: Clube de Leitura, treinamento para olimpíadas, projeto de extensão, monitoria, "
                           "aula de reforço."),
        T.PROFESSOR_INDISPONIVEL: ("Capacitação às sextas",
                                   "Ex.: Capacitação, coordenação de curso, atuação em outro campus, "
                                   "atendimento a estudantes."),
        T.TURMA_INDISPONIVEL: ("Visita técnica",
                               "Ex.: Visita técnica, estágio, atividade de campo, semana de provas."),
        T.LABORATORIO_INDISPONIVEL: ("Manutenção dos computadores",
                                     "Ex.: Manutenção, reforma, uso por outro setor, instalação de equipamentos."),
        T.FIXAR_AULA: ("Aula prática combinada com o laboratório",
                       "Ex.: Docente de outro campus só nesse dia, aula prática agendada, combinação com a turma."),
        T.AULAS_JUNTAS: ("Aula prática que precisa de tempos seguidos",
                         "Ex.: Aula prática longa, saída de campo, laboratório que exige preparação."),
        T.NOTURNO_SEPARADO: ("Docente disponível só em dias diferentes",
                             "Ex.: Docente com disponibilidade em dias diferentes, disciplina com parte a distância."),
    }

    class Meta:
        model = RegraExcecao
        # Cursos/turmas por último, logo antes dos grupos e docentes (a tela põe "Ativa" no fim).
        fields = ["tipo", "descricao", "semestre", "professor", "turma", "laboratorio", "atribuicao",
                  "dia", "horarios", "cursos", "turmas", "ativa"]
        widgets = {"horarios": forms.CheckboxSelectMultiple, "cursos": forms.CheckboxSelectMultiple,
                   "turmas": _CheckboxTurmas}
        help_texts = {"descricao": "Escolha o tipo para ver exemplos de motivo."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cursos"].queryset = Curso.objects.order_by("sigla")
        self.fields["cursos"].label = "Cursos com a reserva"
        self.fields["horarios"].label = "Horários"
        self.fields["turmas"].queryset = Turma.objects.select_related("curso", "semestre")
        self.fields["cursos"].help_text = (
            "Cursos por turno e modalidade. Ao marcar um curso, as turmas dele (do semestre escolhido) "
            "aparecem logo abaixo, todas marcadas: desmarque as que não terão a reserva.")
        self.grupos_linhas = self._grupos_iniciais()

    # ------------------------------------------------------------------ grupos com docente (reserva)
    def _grupos_iniciais(self):
        """Linhas (nome do grupo, id do docente) da tela: do POST, se houver; senão, da regra salva."""
        if self.is_bound:
            nomes = self.data.getlist("grupo_nome") if hasattr(self.data, "getlist") else []
            profs = self.data.getlist("grupo_professor") if hasattr(self.data, "getlist") else []
            return [{"nome": n.strip(), "professor": p} for n, p in zip(nomes, profs) if n.strip() or p]
        if self.instance.pk:
            return [{"nome": g.nome, "professor": str(g.professor_id)} for g in self.instance.grupos.all()]
        return []

    @property
    def professores_opcoes(self):
        escolhidos = [g["professor"] for g in self.grupos_linhas if str(g["professor"]).isdigit()]
        return list(Professor.objects.filter(Q(ativo=True) | Q(pk__in=escolhidos))
                    .order_by("nome_ordem").values_list("pk", "nome"))

    def _validar_grupos(self, dados):
        grupos, vistos = [], set()
        validos = {str(pk): pk for pk, _ in self.professores_opcoes}
        for i, linha in enumerate(self.grupos_linhas, start=1):
            if not linha["nome"] or linha["professor"] not in validos:
                self.add_error(None, f"Grupo {i}: informe o nome do grupo e o docente.")
                continue
            if linha["professor"] in vistos:
                self.add_error(None, "O mesmo docente está em dois grupos desta reserva.")
                continue
            vistos.add(linha["professor"])
            grupos.append((linha["nome"][:60], validos[linha["professor"]]))
        if grupos and not dados.get("horarios"):
            self.add_error("horarios", "Com grupos e docentes, escolha os horários da reserva "
                                       "(eles contam na carga horária dos docentes).")
        self._grupos = grupos

    def save(self, commit=True):
        regra = super().save(commit=commit)
        if commit:
            regra.grupos.all().delete()
            if regra.tipo == self.T.BLOQUEIO_CURSO:
                GrupoReserva.objects.bulk_create([GrupoReserva(regra=regra, nome=n, professor_id=p, ordem=i)
                                                  for i, (n, p) in enumerate(getattr(self, "_grupos", []))])
        return regra

    @property
    def campos_por_tipo(self):
        return {str(k): v for k, v in self.CAMPOS_POR_TIPO.items()}

    @property
    def dicas_motivo(self):
        return {str(k): {"exemplo": e, "dica": d} for k, (e, d) in self.DICAS_MOTIVO.items()}

    @staticmethod
    def _instancia(w):
        return getattr(w.data["value"], "instance", None)

    @property
    def grupos_cursos(self):
        """Cursos por turno (uma coluna por turno) e, dentro dele, por modalidade; cada curso com as
        suas turmas logo abaixo."""
        turmas = {}
        for w in self["turmas"].subwidgets:
            t = self._instancia(w)
            if t is not None:
                turmas.setdefault(t.curso_id, []).append({"w": w, "nome": str(t)})
        por_turno = {tc: {n: [] for n in Nivel} for tc in TurnoCurso}
        for w in self["cursos"].subwidgets:
            c = self._instancia(w)
            if c is not None:
                por_turno.setdefault(c.turno, {}).setdefault(c.nivel, []).append(
                    {"w": w, "id": c.id, "sigla": c.sigla, "nome": c.nome, "nivel": c.nivel,
                     "turmas": turmas.get(c.id, [])})
        return [
            {"titulo": TurnoCurso(tc).label,
             "modalidades": [{"titulo": Nivel(n).label, "cursos": sorted(cs, key=lambda x: x["nome"])}
                             for n, cs in niveis.items() if cs]}
            for tc, niveis in por_turno.items() if any(niveis.values())
        ]

    def _validar_turmas_da_reserva(self, dados):
        """Na tela, marcar o curso marca todas as turmas dele; a pessoa desmarca as que ficam de fora.
        Ao salvar: curso com todas as turmas marcadas guarda nenhuma (= todas, inclusive turmas criadas
        depois); curso com turmas no semestre e nenhuma marcada é erro."""
        cursos = dados.get("cursos")
        if not cursos:
            self.add_error("cursos", "Escolha pelo menos um curso.")
            return
        turmas = (dados.get("turmas") or Turma.objects.none()).filter(curso__in=cursos)
        semestre = dados.get("semestre")
        if semestre is None:
            if turmas.exists():
                self.add_error("semestre", "Para excluir turmas, informe o semestre "
                                           "(as turmas mudam a cada semestre).")
            dados["turmas"] = turmas
            return
        if turmas.exclude(semestre=semestre).exists():
            self.add_error("cursos", "Escolha turmas do semestre informado.")
            return
        manter = []
        for curso in cursos:
            do_semestre = set(Turma.objects.filter(curso=curso, semestre=semestre).values_list("pk", flat=True))
            marcadas = {t.pk for t in turmas if t.curso_id == curso.pk}
            if do_semestre and not marcadas:
                self.add_error("cursos", f"Nenhuma turma de {curso.sigla} marcada: marque ao menos uma "
                                         "ou desmarque o curso.")
            elif marcadas != do_semestre:
                manter += marcadas
        dados["turmas"] = Turma.objects.filter(pk__in=manter)

    def clean(self):
        dados = super().clean()
        tipo = dados.get("tipo")
        if tipo in self.CAMPOS_POR_TIPO:
            usados = self.CAMPOS_POR_TIPO[tipo]
            for campo in self.ALVOS:
                if campo not in usados and campo in dados:
                    vazio = {"cursos": Curso.objects.none(), "turmas": Turma.objects.none()}
                    dados[campo] = vazio.get(campo)
        if tipo == self.T.BLOQUEIO_CURSO:
            self._validar_turmas_da_reserva(dados)
            self._validar_grupos(dados)
        return dados


class _SelectTurma(forms.Select):
    """Cada turma leva curso e ano/período, usados para filtrar as disciplinas na tela."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcao = super().create_option(name, value, label, selected, index, subindex, attrs)
        turma = getattr(value, "instance", None)
        if turma is not None:
            opcao["attrs"]["data-chave"] = f"{turma.curso_id}-{turma.etapa}"
        return opcao


class _SelectDisciplina(forms.Select):
    """Cada disciplina leva o curso e ano/período, e as turmas que já a têm atribuída."""

    atribuidas: dict[int, list[int]] = {}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcao = super().create_option(name, value, label, selected, index, subindex, attrs)
        d = getattr(value, "instance", None)
        if d is not None:
            opcao["attrs"]["data-chave"] = f"{d.curso_id}-{d.etapa}"
            opcao["attrs"]["data-turmas"] = " ".join(str(t) for t in self.atribuidas.get(d.pk, []))
        return opcao


class AtribuicaoForm(forms.ModelForm):
    """Ao escolher a turma, a lista de disciplinas mostra só as do curso e ano/período da turma
    que ainda não foram atribuídas a ela."""

    class Meta:
        model = Atribuicao
        fields = ["turma", "disciplina", "professor", "laboratorio", "aulas_laboratorio"]
        widgets = {"turma": _SelectTurma, "disciplina": _SelectDisciplina}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["turma"].queryset = Turma.objects.select_related("curso", "semestre")
        self.fields["disciplina"].queryset = Disciplina.objects.select_related("curso")
        self.fields["disciplina"].help_text = "Só aparecem as disciplinas do curso e ano/período da turma escolhida."
        atribuidas = {}
        for turma_id, disc_id in Atribuicao.objects.exclude(pk=self.instance.pk).values_list("turma_id", "disciplina_id"):
            atribuidas.setdefault(disc_id, []).append(turma_id)
        self.fields["disciplina"].widget.atribuidas = atribuidas
        # O filtro é feito na tela (todas as opções vão para a página); a validação do modelo
        # recusa disciplina de outro curso ou ano/período.
        self.fields["turma"].widget.attrs["data-filtra-disciplinas"] = "1"


class AtividadeEnsinoForm(forms.ModelForm):
    class Meta:
        model = AtividadeEnsino
        fields = ["professor", "semestre", "tipo", "detalhamento"]
        widgets = {"detalhamento": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["semestre"].initial = SemestreLetivo.atual()


class MatrizForm(forms.ModelForm):
    class Meta:
        model = MatrizCurricular
        fields = ["curso", "ano", "forma_oferta", "regime", "quantidade_series", "minutos_hora_aula",
                  "semanas_letivas", "horas_estagio", "horas_atividades_complementares", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 2})}


def _sim(v):
    return "Sim" if v else "Não"


CADASTROS = [
    # ---- Organização
    Cadastro("semestres", SemestreLetivo, "Organização", form_class=SemestreForm,
             colunas=[("Semestre", "__str__"), ("Ativo", lambda o: _sim(o.ativo))]),
    Cadastro("cursos", Curso, "Organização",
             campos=["nome", "sigla", "prefixo_turma", "nivel", "turno", "tipo_etapa", "quantidade_etapas", "ativo"],
             colunas=[("Sigla", "sigla"), ("Nome", "nome"), ("Prefixo das turmas", "prefixo_turma"),
                      ("Nível", "nivel"), ("Turno", "turno"), ("Regime", "tipo_etapa"),
                      ("Anos/períodos", "quantidade_etapas"), ("Ativo", lambda o: _sim(o.ativo))],
             busca=["nome", "sigla"], filtros=["nivel", "turno", "tipo_etapa", "ativo"]),
    Cadastro("turmas", Turma, "Organização",
             campos=["semestre", "curso", "etapa", "identificador", "codigo", "sala", "almoco"],
             colunas=[("Turma", "__str__"), ("Semestre", "semestre"), ("Curso", "curso"), ("Ano/período", "etapa"),
                      ("Sala", "sala"), ("Almoço", "almoco")],
             busca=["codigo", "sala", "curso__sigla", "curso__nome"], filtros=["semestre", "curso"],
             select_related=["curso", "semestre"], por_semestre="semestre", por_curso="curso"),
    Cadastro("areas", AreaConhecimento, "Organização", campos=["nome"],
             colunas=[("Nome", "nome")], busca=["nome"]),
    # ---- Matrizes
    Cadastro("matrizes", MatrizCurricular, "Matrizes curriculares", form_class=MatrizForm,
             colunas=[("Curso", "curso"), ("Ano", "ano"), ("Forma de oferta", "forma_oferta"), ("Regime", "regime"),
                      ("Séries/períodos", "quantidade_series"), ("Hora/aula (min)", "minutos_hora_aula")],
             busca=["curso__nome", "curso__sigla"], filtros=["curso", "forma_oferta", "regime"],
             select_related=["curso"], detalhe_url="cadastros:matriz_detalhe", por_curso="curso",
             descricao="Componentes curriculares por série, núcleos e totais de carga horária."),
    Cadastro("disciplinas", Disciplina, "Matrizes curriculares",
             campos=["curso", "matriz", "etapa", "nome", "sigla", "nucleo", "aulas_semanais", "area", "laboratorio",
                     "aulas_laboratorio"],
             colunas=[("Disciplina", "nome"), ("Sigla", "sigla"), ("Curso", lambda o: o.curso.sigla),
                      ("Matriz", "matriz"), ("Ano/período", "etapa"), ("Núcleo", "nucleo"), ("h/a semanais", "aulas_semanais"),
                      ("Área", "area"), ("Laboratório", lambda o: o.laboratorio.sigla if o.laboratorio else "")],
             busca=["nome", "sigla", "curso__sigla", "curso__nome"],
             filtros=["curso", "matriz", "etapa", "nucleo", "area"],
             select_related=["curso", "area", "laboratorio"], por_curso="curso",
             descricao="Componentes curriculares (disciplinas) das matrizes."),
    # ---- Docentes
    Cadastro("professores", Professor, "Docentes",
             campos=["nome", "siape", "email", "usuario", "areas", "perfil", "servidor_estudante", "reducao_carga",
                     "aceita_ter_qua_qui", "observacoes", "ativo"],
             colunas=[("Nome", "nome"), ("SIAPE", "siape"), ("Perfil RAD", "perfil"),
                      ("Áreas", lambda o: ", ".join(a.nome for a in o.areas.all())),
                      ("Carga no semestre ativo (h/a)", lambda o: o.carga_total(SemestreLetivo.atual())),
                      ("Ativo", lambda o: _sim(o.ativo))],
             busca=["nome", "siape", "email"], filtros=["perfil", "areas", "ativo"],
             select_related=["perfil"],
             acoes_linha=[("atividades de ensino", "cadastros:atividades_professor"),
                          ("preferências", "cadastros:preferencias")]),
    Cadastro("atividades-ensino", AtividadeEnsino, "Docentes", form_class=AtividadeEnsinoForm,
             colunas=[("Docente", "professor"), ("Semestre", "semestre"), ("Atividade", "tipo"), ("h/a", "horas"),
                      ("Alunos/detalhes", lambda o: "; ".join(o.alunos))],
             busca=["professor__nome", "detalhamento"], filtros=["semestre", "tipo"],
             select_related=["professor", "semestre"], por_semestre="semestre",
             descricao="NDE e orientações (TCC, estágio). Somadas, no máximo 4 h/a por docente."),
    Cadastro("perfis-rad", PerfilRAD, "Docentes", campos=["nome", "categoria", "min_aulas", "max_aulas", "apelidos"],
             colunas=[("Nome", "nome"), ("Ocupação", "categoria"), ("Mínimo (h/a)", "min_aulas"),
                      ("Máximo (h/a)", "max_aulas"), ("Apelidos", "apelidos")],
             busca=["nome", "apelidos"], filtros=["categoria"]),
    Cadastro("atribuicoes", Atribuicao, "Docentes", form_class=AtribuicaoForm,
             colunas=[("Turma", "turma"), ("Semestre", lambda o: o.turma.semestre),
                      ("Disciplina", lambda o: o.disciplina.nome),
                      ("h/a", lambda o: o.disciplina.aulas_semanais),
                      ("Docente", lambda o: o.professor or "— sem docente —"),
                      ("Laboratório", lambda o: o.laboratorio_efetivo.sigla if o.laboratorio_efetivo else "")],
             busca=["disciplina__nome", "professor__nome", "turma__codigo"],
             filtros=["turma__semestre", "turma__curso", "professor"],
             select_related=["turma__curso", "turma__semestre", "disciplina__laboratorio", "professor", "laboratorio"],
             por_semestre="turma__semestre", por_curso="turma__curso",
             descricao="Alocação: qual docente ministra cada disciplina em cada turma e em qual laboratório."),
    Cadastro("preferencias-turno", PreferenciaTurno, "Docentes",
             campos=["professor", "semestre", "dia", "turno"],
             colunas=[("Docente", "professor"), ("Semestre", "semestre"), ("Dia", "dia"), ("Turno", "turno")],
             busca=["professor__nome"], filtros=["semestre", "dia", "turno"],
             select_related=["professor", "semestre"], por_semestre="semestre",
             descricao="Para marcar vários turnos de uma vez, use o link 'preferências' na lista de professores."),
    # ---- Laboratórios
    Cadastro("laboratorios", Laboratorio, "Laboratórios",
             campos=["sigla", "nome", "bloco", "capacidade", "area_prioritaria", "cursos", "observacoes"],
             colunas=[("Sigla", "sigla"), ("Nome", "nome"), ("Bloco", "bloco"), ("Capacidade", "capacidade"),
                      ("Área prioritária", "area_prioritaria")],
             busca=["sigla", "nome"], filtros=["area_prioritaria", "bloco"]),
    Cadastro("atividades-laboratorio", AtividadeLaboratorio, "Laboratórios", form_class=AtividadeLaboratorioForm,
             colunas=[("Atividade", "descricao"), ("Laboratório", lambda o: o.laboratorio.sigla),
                      ("Responsável", "nome_responsavel"), ("Dia", "dia"),
                      ("Horários", lambda o: ", ".join(h.chave for h in o.horarios.all())), ("Semestre", "semestre")],
             busca=["descricao", "laboratorio__sigla", "responsavel__nome", "responsavel_externo"],
             filtros=["semestre", "laboratorio", "dia"],
             select_related=["laboratorio", "responsavel", "semestre"], por_semestre="semestre",
             descricao="Atividades extras (monitoria, projetos, manutenção...) que ocupam laboratórios."),
    # ---- Horários
    Cadastro("horarios-aula", HorarioAula, "Horário", campos=["turno", "ordem", "inicio", "fim", "apos_intervalo", "extra"],
             colunas=[("Tempo", "chave"), ("Turno", "turno"), ("Início", "inicio"), ("Fim", "fim"),
                      ("Após o intervalo", lambda o: _sim(o.apos_intervalo)),
                      ("Tempo extra", lambda o: _sim(o.extra))], filtros=["turno"]),
    Cadastro("regras-excecao", RegraExcecao, "Horário", form_class=RegraExcecaoForm,
             colunas=[("Descrição", "descricao"), ("Tipo", "tipo"),
                      ("Cursos", _cursos_e_turmas),
                      ("Grupos e docentes", lambda o: "; ".join(f"{g.nome}: {g.professor.nome}"
                                                               for g in o.grupos.select_related("professor"))),
                      ("Semestre", lambda o: o.semestre or "todos"),
                      ("Dia", lambda o: o.get_dia_display() if o.dia is not None else "todos"),
                      ("Horários", lambda o: ", ".join(h.chave for h in o.horarios.all()) or "dia todo"),
                      ("Ativa", lambda o: _sim(o.ativa))],
             busca=["descricao", "professor__nome"], filtros=["tipo", "semestre", "ativa"],
             select_related=["semestre"],
             descricao="Bloqueios (gerais, de turma...), reservas de horário para cursos/turmas, indisponibilidades e aulas fixadas."),
    # ---- Acesso
    Cadastro("usuarios", Usuario, "Acesso", form_class=UsuarioForm,
             colunas=[("Usuário", "username"), ("Nome", "get_full_name"), ("E-mail", "email"),
                      ("Grupos", lambda o: ", ".join(g.name for g in o.groups.all())),
                      ("Cursos que coordena", lambda o: ", ".join(c.sigla for c in o.cursos_coordenados.all())),
                      ("Ativo", lambda o: _sim(o.is_active))],
             busca=["username", "first_name", "last_name", "email"], filtros=["is_active", "groups"]),
]

POR_SLUG = {c.slug: c for c in CADASTROS}

# Campos de escolha que a Coordenação só vê dos seus cursos: modelo -> caminho até o curso.
_CAMINHO_CURSO = {Curso: "pk", Turma: "curso", Disciplina: "curso", MatrizCurricular: "curso"}


def limitar_formulario(form, user):
    """Deixa nas listas de escolha do formulário só os cursos (e turmas, disciplinas, matrizes) do coordenador.
    Uma escolha fora da lista é recusada na validação."""
    cursos = getattr(user, "cursos_limitados", None)
    if cursos is None:
        return form
    for campo in form.fields.values():
        qs = getattr(campo, "queryset", None)
        caminho = _CAMINHO_CURSO.get(getattr(qs, "model", None))
        if caminho:
            campo.queryset = qs.filter(**{f"{caminho}__in": cursos})
    return form
