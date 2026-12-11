"""Normalização de textos digitados à mão (planilhas, formulários)."""
import re
import unicodedata

PALAVRAS_VAZIAS = frozenset({"a", "o", "as", "os", "de", "da", "do", "das", "dos", "e", "em", "para", "com", "à"})


def limpar(texto) -> str:
    """Remove espaços extras, preservando maiúsculas e acentos."""
    return re.sub(r"\s+", " ", str(texto or "")).strip()


def normalizar(texto) -> str:
    """'  Programação  para Web ' -> 'programacao para web' (para comparar)."""
    sem_acento = unicodedata.normalize("NFKD", limpar(texto)).encode("ascii", "ignore").decode()
    return sem_acento.lower()


def palavras(texto) -> list[str]:
    """Palavras significativas (sem acentos e sem 'de', 'para', etc.)."""
    return [p for p in re.findall(r"[a-z0-9]+", normalizar(texto)) if p not in PALAVRAS_VAZIAS]


def abreviar(texto, tamanho_max=10) -> str:
    """'Fundamentos de Programação' -> 'FP'; 'Matemática' -> 'MATE'."""
    ps = palavras(texto)
    if not ps:
        return "?"
    if len(ps) == 1:
        return ps[0][:4].upper()
    return "".join(p[0] for p in ps).upper()[:tamanho_max]
