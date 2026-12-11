from django import forms

from .choices import MIN_TURNOS_PREFERENCIA, DiaSemana, Turno

OPCOES_TURNO = [(f"{d.value}-{t.value}", f"{d.label} – {t.label}") for d in DiaSemana for t in Turno]


class PreferenciasForm(forms.Form):
    turnos = forms.MultipleChoiceField(
        choices=OPCOES_TURNO, widget=forms.CheckboxSelectMultiple, required=False,
        help_text=f"Marque os turnos em que pode dar aula (mínimo {MIN_TURNOS_PREFERENCIA}).",
    )

    def clean_turnos(self):
        valores = self.cleaned_data["turnos"]
        if len(valores) < MIN_TURNOS_PREFERENCIA:
            raise forms.ValidationError(
                f"Disponibilize pelo menos {MIN_TURNOS_PREFERENCIA} turnos (marcados: {len(valores)})."
            )
        return [(int(v.split("-")[0]), v.split("-")[1]) for v in valores]
