import json
import pandas as pd

from .config import UNIVERSIDADES_PATH


def carregar_universidades():
    """
    Carrega as universidades federais do Sudeste a partir do JSON.

    Regra:
    - se o campo "incluir" não existir, a universidade é incluída;
    - se "incluir" for false, a universidade é ignorada;
    - exige código SIAPE.
    """

    with open(UNIVERSIDADES_PATH, "r", encoding="utf-8") as f:
        universidades = json.load(f)

    universidades = [
        universidade
        for universidade in universidades
        if universidade.get("incluir", True) is not False
        and universidade.get("codigo_orgao_siape")
    ]

    return universidades


def salvar_csv(df, caminho):
    """
    Salva DataFrame em CSV com UTF-8 compatível com Excel/LibreOffice.
    """

    df.to_csv(
        caminho,
        index=False,
        encoding="utf-8-sig"
    )