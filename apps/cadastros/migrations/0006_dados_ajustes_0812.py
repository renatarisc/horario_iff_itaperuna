"""Preenche os novos campos a partir dos dados existentes (podem ser ajustados depois)."""
import unicodedata

from django.db import migrations


def _norm(texto):
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()


CATEGORIAS = [("direcao", "DIR"), ("projeto", "PRJ"), ("coordena", "COO"), ("stricto", "STR"), ("ministrante", "MIN")]
AREAS_LAB = [("informatica", "INF"), ("quimica", "QUI"), ("fisica", "FIS"), ("automacao", "AUT"),
             ("eletr", "ELE"), ("motores", "ELE"), ("mecanic", "MEC"), ("administra", "ADM")]
FORMA = {"TI": "INT", "TC": "CON", "TS": "SUB", "GR": "SUP", "PG": "POS"}


def preencher(apps, schema_editor):
    PerfilRAD = apps.get_model("cadastros", "PerfilRAD")
    for p in PerfilRAD.objects.all():
        nome = _norm(p.nome)
        p.categoria = next((c for chave, c in CATEGORIAS if chave in nome), "OUT")
        p.save(update_fields=["categoria"])

    Laboratorio = apps.get_model("cadastros", "Laboratorio")
    for lab in Laboratorio.objects.filter(area_prioritaria=""):
        nome = _norm(lab.nome)
        area = next((a for chave, a in AREAS_LAB if chave in nome), "")
        if area:
            lab.area_prioritaria = area
            lab.save(update_fields=["area_prioritaria"])

    # Uma matriz para cada (curso, ano) já usado nas disciplinas.
    Disciplina = apps.get_model("cadastros", "Disciplina")
    MatrizCurricular = apps.get_model("cadastros", "MatrizCurricular")
    pares = Disciplina.objects.exclude(matriz__isnull=True).values_list("curso_id", "matriz").distinct()
    Curso = apps.get_model("cadastros", "Curso")
    for curso_id, ano in pares:
        curso = Curso.objects.get(pk=curso_id)
        MatrizCurricular.objects.get_or_create(
            curso=curso, ano=ano,
            defaults={"forma_oferta": FORMA.get(curso.nivel, "SUP"), "regime": curso.tipo_etapa,
                      "quantidade_series": curso.quantidade_etapas},
        )


class Migration(migrations.Migration):
    dependencies = [("cadastros", "0005_ajustes_0812")]
    operations = [migrations.RunPython(preencher, migrations.RunPython.noop)]
