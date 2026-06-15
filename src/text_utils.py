import re
import unicodedata


def normalizar_texto(valor):
    """
    Normaliza texto para comparação:
    - transforma em string;
    - remove acentos;
    - coloca em maiúsculo;
    - remove espaços duplicados.
    """

    if valor is None:
        return ""

    texto = str(valor).strip().upper()

    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(
        caractere
        for caractere in texto
        if not unicodedata.combining(caractere)
    )

    texto = re.sub(r"\s+", " ", texto)

    return texto