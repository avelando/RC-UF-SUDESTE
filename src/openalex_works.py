from pathlib import Path

import pandas as pd
from tqdm import tqdm

from .config import (
    UF_WORKS_PATH,
    OPENALEX_WORKS_DIR,
    UF_WORKS_COM_AUTHOR_IDS_PATH,
    UF_WORKS_SEM_AUTHOR_IDS_PATH,
)


CSV_SEP = ","
CSV_ENCODING_ENTRADA = "utf-8"
CSV_ENCODING_SAIDA = "utf-8-sig"

CHUNKSIZE = 50_000

COLUNA_AUTHOR = "Author"
COLUNA_AUTHOR_IDS = "Author IDs"


def garantir_pastas_openalex():
    OPENALEX_WORKS_DIR.mkdir(parents=True, exist_ok=True)


def limpar_texto_serie(serie):
    return serie.fillna("").astype(str).str.strip()


def contar_itens_pipe(serie):
    """
    Conta quantos elementos existem em uma célula separada por pipe.

    Exemplo:
    'A|B|C' -> 3
    ''      -> 0
    NaN     -> 0
    """

    serie = limpar_texto_serie(serie)

    return (
        serie.str.count(r"\|")
        .add(1)
        .where(serie.ne(""), 0)
        .astype("int64")
    )


def tem_item_vazio_pipe(serie):
    """
    Detecta campos vazios dentro de uma sequência separada por pipe.

    Exemplos problemáticos:
    ''
    '|A123'
    'A123|'
    'A123||A456'
    'A123| |A456'
    """

    serie = limpar_texto_serie(serie)

    return (
        serie.eq("")
        | serie.str.contains(
            r"(^\s*\||\|\s*\||\|\s*$)",
            regex=True,
            na=True,
        )
    )


def validar_colunas_obrigatorias(df):
    colunas_faltantes = []

    for coluna in [COLUNA_AUTHOR, COLUNA_AUTHOR_IDS]:
        if coluna not in df.columns:
            colunas_faltantes.append(coluna)

    if colunas_faltantes:
        raise ValueError(
            "Colunas obrigatórias ausentes no arquivo UF_works.csv: "
            + ", ".join(colunas_faltantes)
        )


def criar_mascara_trabalhos_com_author_ids(df):
    """
    Retorna True para trabalhos em que todos os autores possuem Author ID.

    Regra:
    - precisa existir pelo menos um autor;
    - quantidade de autores deve ser igual à quantidade de Author IDs;
    - nenhum Author ID pode estar vazio.
    """

    validar_colunas_obrigatorias(df)

    qtd_authors = contar_itens_pipe(df[COLUNA_AUTHOR])
    qtd_author_ids = contar_itens_pipe(df[COLUNA_AUTHOR_IDS])
    existe_author_id_vazio = tem_item_vazio_pipe(df[COLUNA_AUTHOR_IDS])

    mascara_completa = (
        (qtd_authors > 0)
        & (qtd_authors == qtd_author_ids)
        & (~existe_author_id_vazio)
    )

    return mascara_completa


def preparar_arquivo_saida(caminho, colunas):
    """
    Cria arquivo de saída vazio apenas com cabeçalho.
    Isso garante que o CSV exista mesmo se nenhum registro cair nele.
    """

    caminho = Path(caminho)

    if caminho.exists():
        caminho.unlink()

    df_vazio = pd.DataFrame(columns=colunas)

    df_vazio.to_csv(
        caminho,
        index=False,
        sep=CSV_SEP,
        encoding=CSV_ENCODING_SAIDA,
    )


def anexar_chunk_csv(df, caminho):
    """
    Acrescenta linhas ao CSV já criado com cabeçalho.
    """

    if df.empty:
        return

    df.to_csv(
        caminho,
        index=False,
        sep=CSV_SEP,
        encoding="utf-8",
        mode="a",
        header=False,
    )


def executar_separacao_works_por_author_ids():
    """
    Separa UF_works.csv em dois arquivos:

    1. UF_works_com_author_ids.csv
       - trabalhos em que todos os autores têm Author ID.

    2. UF_works_sem_author_ids.csv
       - trabalhos em que pelo menos um autor está sem Author ID,
         ou em que a quantidade de autores e IDs não bate.

    Todas as colunas originais são preservadas.
    """

    garantir_pastas_openalex()

    if not UF_WORKS_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo não encontrado: {UF_WORKS_PATH}\n"
            "Coloque a planilha do OpenAlex em data/input/UF_works.csv"
        )

    print("\nLendo cabeçalho de UF_works.csv...")

    cabecalho = pd.read_csv(
        UF_WORKS_PATH,
        sep=CSV_SEP,
        encoding=CSV_ENCODING_ENTRADA,
        nrows=0,
    )

    validar_colunas_obrigatorias(cabecalho)

    colunas_originais = list(cabecalho.columns)

    preparar_arquivo_saida(
        UF_WORKS_COM_AUTHOR_IDS_PATH,
        colunas_originais,
    )

    preparar_arquivo_saida(
        UF_WORKS_SEM_AUTHOR_IDS_PATH,
        colunas_originais,
    )

    total_trabalhos = 0
    total_com_author_ids = 0
    total_sem_author_ids = 0

    total_qtd_diferente_author_e_ids = 0
    total_author_ids_com_vazios = 0

    print("\nSeparando trabalhos por completude de Author IDs...")

    leitor = pd.read_csv(
        UF_WORKS_PATH,
        sep=CSV_SEP,
        encoding=CSV_ENCODING_ENTRADA,
        dtype=str,
        chunksize=CHUNKSIZE,
        low_memory=False,
    )

    for chunk in tqdm(leitor, desc="Processando UF_works", unit="chunk"):
        validar_colunas_obrigatorias(chunk)

        qtd_authors = contar_itens_pipe(chunk[COLUNA_AUTHOR])
        qtd_author_ids = contar_itens_pipe(chunk[COLUNA_AUTHOR_IDS])
        author_ids_com_vazios = tem_item_vazio_pipe(chunk[COLUNA_AUTHOR_IDS])

        mascara_completa = (
            (qtd_authors > 0)
            & (qtd_authors == qtd_author_ids)
            & (~author_ids_com_vazios)
        )

        chunk_com_author_ids = chunk[mascara_completa].copy()
        chunk_sem_author_ids = chunk[~mascara_completa].copy()

        anexar_chunk_csv(
            chunk_com_author_ids,
            UF_WORKS_COM_AUTHOR_IDS_PATH,
        )

        anexar_chunk_csv(
            chunk_sem_author_ids,
            UF_WORKS_SEM_AUTHOR_IDS_PATH,
        )

        total_trabalhos += len(chunk)
        total_com_author_ids += len(chunk_com_author_ids)
        total_sem_author_ids += len(chunk_sem_author_ids)

        total_qtd_diferente_author_e_ids += int(
            ((qtd_authors == 0) | (qtd_authors != qtd_author_ids)).sum()
        )

        total_author_ids_com_vazios += int(
            ((qtd_authors == qtd_author_ids) & author_ids_com_vazios).sum()
        )

    print("\n" + "=" * 80)
    print("SEPARAÇÃO CONCLUÍDA")
    print("=" * 80)
    print(f"Arquivo de entrada: {UF_WORKS_PATH}")
    print(f"Total de trabalhos lidos: {total_trabalhos}")
    print(f"Trabalhos com todos os Author IDs: {total_com_author_ids}")
    print(f"Trabalhos com algum Author ID ausente: {total_sem_author_ids}")
    print("-" * 80)
    print(
        "Casos com quantidade de autores diferente da quantidade de Author IDs: "
        f"{total_qtd_diferente_author_e_ids}"
    )
    print(
        "Casos com quantidade igual, mas algum Author ID vazio: "
        f"{total_author_ids_com_vazios}"
    )
    print("-" * 80)
    print(f"Saída principal: {UF_WORKS_COM_AUTHOR_IDS_PATH}")
    print(f"Saída para análise futura: {UF_WORKS_SEM_AUTHOR_IDS_PATH}")
    print("=" * 80)