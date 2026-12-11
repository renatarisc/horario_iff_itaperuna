"""Encontra no banco os registros citados pelas planilhas (cursos, turmas, disciplinas...).

As planilhas são digitadas à mão: maiúsculas, acentos e espaços variam
("Info1A", "info 3a", "INFO3B"). Tudo é comparado em forma normalizada.
"""
from __future__ import annotations

import re

from apps.cadastros.models import Curso, Disciplina, SemestreLetivo, Turma
from apps.core.texto import limpar, normalizar, palavras

RE_CODIGO_TURMA = re.compile(r"^([A-Z]+?)(\d{1,2})([A-Z]?)$")
RE_SEMESTRE = re.compile(r"(\d)")


class NaoResolvido(Exception):
    """O texto da planilha não corresponde (ou corresponde a mais de um) registro."""


def codigo_turma(texto) -> str:
    return re.sub(r"\s+", "", normalizar(texto)).upper()


def _descrever(cursos):
    return "; ".join(f"{c.sigla} = {c.nome} ({c.get_nivel_display()}, {c.get_turno_display()})" for c in cursos)


def curso_por_texto(texto) -> Curso:
    """Aceita sigla, prefixo de turma ou nome do curso."""
    alvo = normalizar(texto)
    cursos = list(Curso.objects.all())
    for criterio in (lambda c: normalizar(c.sigla) == alvo,
                     lambda c: c.prefixo_turma and normalizar(c.prefixo_turma) == alvo,
                     lambda c: normalizar(c.nome) == alvo):
        achados = [c for c in cursos if criterio(c)]
        if len(achados) == 1:
            return achados[0]
        if len(achados) > 1:
            raise NaoResolvido(
                f"Curso '{limpar(texto)}' é ambíguo ({_descrever(achados)}). Use a sigla do curso na planilha.")
    raise NaoResolvido(f"Curso '{limpar(texto)}' não cadastrado.")


def curso_por_prefixo(prefixo: str) -> tuple[Curso, bool]:
    """Curso das turmas com este prefixo (INFO → Informática). Devolve (curso, foi_deduzido)."""
    cursos = list(Curso.objects.filter(ativo=True))
    exatos = [c for c in cursos if c.prefixo_turma and c.prefixo_turma.upper() == prefixo]
    if len(exatos) == 1:
        return exatos[0], False
    if len(exatos) > 1:
        raise NaoResolvido(f"Mais de um curso usa o prefixo {prefixo}: {_descrever(exatos)}.")

    p = prefixo.lower()
    candidatos = [
        c for c in cursos
        if c.sigla.upper() == prefixo
        or (len(p) >= 3 and normalizar(c.nome).startswith(p))
        or "".join(w[0] for w in palavras(c.nome)) == p
    ]
    if len(candidatos) == 1:
        curso = candidatos[0]
        curso.prefixo_turma = prefixo
        curso.save(update_fields=["prefixo_turma"])
        return curso, True
    if not candidatos:
        raise NaoResolvido(
            f"Nenhum curso corresponde ao prefixo de turma '{prefixo}'. "
            "Preencha o campo 'prefixo das turmas' no cadastro do curso.")
    raise NaoResolvido(
        f"O prefixo de turma '{prefixo}' pode ser de mais de um curso ({_descrever(candidatos)}). "
        "Preencha o campo 'prefixo das turmas' no curso correto.")


def turma_por_codigo(texto, semestre: SemestreLetivo, criar: bool) -> tuple[Turma, list[str]]:
    """Devolve (turma, avisos). Cria a turma se `criar` e ela ainda não existir."""
    codigo = codigo_turma(texto)
    existente = Turma.objects.filter(semestre=semestre, codigo=codigo).select_related("curso").first()
    if existente:
        return existente, []
    m = RE_CODIGO_TURMA.match(codigo)
    if not m:
        raise NaoResolvido(f"Código de turma '{limpar(texto)}' fora do padrão PREFIXO + ano/período + letra "
                           "(ex.: INFO1A).")
    prefixo, etapa, ident = m.group(1), int(m.group(2)), m.group(3)
    curso, deduzido = curso_por_prefixo(prefixo)
    avisos = []
    if deduzido:
        avisos.append(f"Prefixo {prefixo} associado ao curso {curso}.")
    if etapa > curso.quantidade_etapas:
        avisos.append(f"Turma {codigo}: {etapa}º ano/período, mas o curso tem {curso.quantidade_etapas}.")
    turma = Turma.objects.filter(semestre=semestre, curso=curso, etapa=etapa, identificador=ident).first()
    if turma is None:
        if not criar:
            raise NaoResolvido(f"Turma {codigo} não existe em {semestre}. Importe a alocação primeiro.")
        turma = Turma.objects.create(semestre=semestre, curso=curso, etapa=etapa, identificador=ident,
                                     codigo=codigo)
        avisos.append(f"Turma {codigo} criada em {semestre}.")
    elif not turma.codigo:
        turma.codigo = codigo
        turma.save(update_fields=["codigo"])
    return turma, avisos


def disciplina_do_curso(nome, curso: Curso) -> tuple[Disciplina, list[str]]:
    alvo = normalizar(nome)
    achadas = [d for d in Disciplina.objects.filter(curso=curso) if normalizar(d.nome) == alvo]
    if not achadas:
        raise NaoResolvido(f"Disciplina '{limpar(nome)}' não cadastrada no curso {curso.sigla}. "
                           "Importe a planilha de disciplinas primeiro.")
    achadas.sort(key=lambda d: d.matriz or 0, reverse=True)
    avisos = []
    if len(achadas) > 1:
        avisos.append(f"'{achadas[0].nome}' existe em mais de uma matriz; usada a de {achadas[0].matriz}.")
    return achadas[0], avisos


def semestre_da_linha(ano, semestre_txt) -> SemestreLetivo:
    try:
        ano = int(ano)
        sem = int(RE_SEMESTRE.search(str(semestre_txt)).group(1))
    except (TypeError, ValueError, AttributeError) as exc:
        raise NaoResolvido(f"Ano/semestre inválidos: '{ano}' / '{semestre_txt}'.") from exc
    if sem not in (1, 2):
        raise NaoResolvido(f"Semestre deve ser 1 ou 2 (recebido '{semestre_txt}').")
    return SemestreLetivo.objects.get_or_create(ano=ano, semestre=sem)[0]


def sim_nao(valor) -> bool | None:
    v = normalizar(valor)
    if v in {"sim", "s", "x", "true", "1", "✓"}:
        return True
    if v in {"nao", "n", "false", "0"}:
        return False
    return None
