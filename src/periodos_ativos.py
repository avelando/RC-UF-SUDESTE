from pathlib import Path

import pandas as pd

from .siape_mensal import (
    CSV_SAIDA_ENCODING,
    CSV_SEP,
    DADOS_PORTAL_DIR,
    PROFESSORES_MENSAIS_DIR,
)
from .text_utils import normalizar_texto


PERIODOS_ATIVOS_DIR = DADOS_PORTAL_DIR / "professores_periodos_ativos"
PERIODOS_POR_UNIVERSIDADE_DIR = PERIODOS_ATIVOS_DIR / "por_universidade"
DIAGNOSTICOS_DIR = PERIODOS_ATIVOS_DIR / "diagnosticos"


COLUNAS_BASE = [
    "ano",
    "mes",
    "competencia",
    "_sigla_universidade",
    "_nome_universidade",
    "_estado",
    "_codigo_universidade_detectado",
    "_tipo_match_universidade",
    "Id_SERVIDOR_PORTAL",
    "NOME",
    "CPF",
    "MATRICULA",
    "DESCRICAO_CARGO",
    "SITUACAO_VINCULO",
    "TIPO_VINCULO",
    "JORNADA_DE_TRABALHO",
    "REGIME_JURIDICO",
    "ORG_EXERCICIO",
    "ORG_LOTACAO",
    "UF_EXERCICIO",
    "DATA_INGRESSO_ORGAO",
    "DATA_INGRESSO_CARGOFUNCAO",
]


def garantir_pastas():
    for pasta in [
        PERIODOS_ATIVOS_DIR,
        PERIODOS_POR_UNIVERSIDADE_DIR,
        DIAGNOSTICOS_DIR,
    ]:
        pasta.mkdir(parents=True, exist_ok=True)


def valor_limpo(valor):
    if pd.isna(valor):
        return ""

    texto = str(valor).strip()

    if texto.lower() in {"nan", "none", "null"}:
        return ""

    return texto


def juntar_unicos(serie, sep=" | "):
    vistos = set()
    saida = []

    for valor in serie:
        texto = valor_limpo(valor)

        if texto and texto not in vistos:
            vistos.add(texto)
            saida.append(texto)

    return sep.join(saida)


def primeiro_valido(serie):
    for valor in serie:
        texto = valor_limpo(valor)

        if texto:
            return texto

    return ""


def competencia_para_indice(competencia):
    competencia = str(competencia)
    ano = int(competencia[:4])
    mes = int(competencia[4:6])

    return ano * 12 + mes


def indice_para_competencia(indice):
    ano = (indice - 1) // 12
    mes = indice - ano * 12

    return f"{ano}{mes:02d}"


def competencia_para_mm_aaaa(competencia):
    competencia = valor_limpo(competencia)

    if not competencia:
        return ""

    return f"{competencia[4:6]}/{competencia[:4]}"


def criar_id_pessoa(row):
    """
    Nome não é chave. Nome só serve para diagnóstico de homônimo.

    Prioridade:
    1. Id_SERVIDOR_PORTAL
    2. CPF + nome normalizado
    3. matrícula + nome normalizado
    4. nome normalizado
    """

    id_portal = valor_limpo(row.get("Id_SERVIDOR_PORTAL", ""))
    cpf = valor_limpo(row.get("CPF", ""))
    matricula = valor_limpo(row.get("MATRICULA", ""))
    nome_norm = valor_limpo(row.get("nome_normalizado", ""))

    if id_portal:
        return f"ID:{id_portal}", "Id_SERVIDOR_PORTAL"

    if cpf:
        return f"CPF_NOME:{cpf}|{nome_norm}", "CPF+NOME"

    if matricula:
        return f"MATRICULA_NOME:{matricula}|{nome_norm}", "MATRICULA+NOME"

    return f"NOME:{nome_norm}", "NOME"


def listar_csvs_mensais_gerais():
    arquivos = sorted(
        PROFESSORES_MENSAIS_DIR.glob(
            "*/*/professores_magisterio_superior_*_geral.csv"
        )
    )

    return [
        arquivo
        for arquivo in arquivos
        if arquivo.name.endswith("_geral.csv")
    ]


def ler_csv_mensal(caminho):
    cabecalho = pd.read_csv(
        caminho,
        sep=CSV_SEP,
        encoding=CSV_SAIDA_ENCODING,
        nrows=0,
    )

    colunas = [
        coluna
        for coluna in COLUNAS_BASE
        if coluna in cabecalho.columns
    ]

    df = pd.read_csv(
        caminho,
        sep=CSV_SEP,
        encoding=CSV_SAIDA_ENCODING,
        dtype=str,
        usecols=colunas,
        low_memory=False,
    )

    for coluna in COLUNAS_BASE:
        if coluna not in df.columns:
            df[coluna] = ""

    return df[COLUNAS_BASE].copy()


def carregar_base_mensal():
    arquivos = listar_csvs_mensais_gerais()

    if not arquivos:
        raise FileNotFoundError(
            "Nenhum arquivo mensal geral foi encontrado. "
            "Rode primeiro a etapa que gera "
            "professores_magisterio_superior_AAAAMM_geral.csv."
        )

    partes = []

    for arquivo in arquivos:
        print(f"Lendo {arquivo}")

        df = ler_csv_mensal(arquivo)

        if not df.empty:
            partes.append(df)

    if not partes:
        raise ValueError("Os CSVs mensais existem, mas estão vazios.")

    df = pd.concat(partes, ignore_index=True)

    df["competencia"] = df["competencia"].astype(str).str.strip()

    df = df[
        df["competencia"].str.match(r"^\d{6}$", na=False)
    ].copy()

    df["_competencia_indice"] = df["competencia"].map(
        competencia_para_indice
    )

    df["nome"] = df["NOME"].map(valor_limpo)
    df["nome_normalizado"] = df["NOME"].map(normalizar_texto)

    ids = df.apply(
        criar_id_pessoa,
        axis=1,
        result_type="expand",
    )

    df["_id_pessoa"] = ids[0]
    df["_fonte_identidade"] = ids[1]

    df["_sigla_universidade"] = df["_sigla_universidade"].map(valor_limpo)
    df["_codigo_universidade_detectado"] = df[
        "_codigo_universidade_detectado"
    ].map(valor_limpo)

    df = df[
        (df["_id_pessoa"].map(valor_limpo) != "")
        & (df["_sigla_universidade"] != "")
        & (df["_codigo_universidade_detectado"] != "")
    ].copy()

    return df


def gerar_diagnostico_nomes_repetidos(df):
    diagnostico = (
        df.groupby("nome_normalizado", dropna=False)
        .agg(
            nome=("nome", primeiro_valido),
            qtd_identidades=("_id_pessoa", "nunique"),
            ids_pessoa=("_id_pessoa", juntar_unicos),
            cpfs=("CPF", juntar_unicos),
            ids_servidor_portal=("Id_SERVIDOR_PORTAL", juntar_unicos),
            matriculas=("MATRICULA", juntar_unicos),
            universidades=("_sigla_universidade", juntar_unicos),
            primeira_competencia=("competencia", "min"),
            ultima_competencia=("competencia", "max"),
            registros_mensais=("competencia", "count"),
        )
        .reset_index()
    )

    diagnostico = diagnostico[
        diagnostico["qtd_identidades"] > 1
    ].copy()

    diagnostico["classificacao"] = (
        "nome_repetido_com_identidades_distintas_possivel_homonimo"
    )

    diagnostico["primeira_competencia"] = diagnostico[
        "primeira_competencia"
    ].map(competencia_para_mm_aaaa)

    diagnostico["ultima_competencia"] = diagnostico[
        "ultima_competencia"
    ].map(competencia_para_mm_aaaa)

    return diagnostico.sort_values(
        ["qtd_identidades", "nome"],
        ascending=[False, True],
    )


def construir_periodos(df):
    """
    Consolida a base mensal em uma tabela final com uma linha por:

        professor identificado + universidade

    Regra:
    - o professor não é consolidado por nome;
    - nomes repetidos só permanecem se forem pessoas diferentes;
    - a mesma pessoa só aparece mais de uma vez se tiver vínculo em universidades diferentes;
    - a saída final mostra apenas mês/ano inicial e mês/ano final;
    - não salva lista de todos os meses.
    """

    if df.empty:
        return pd.DataFrame()

    ultima_idx = df["_competencia_indice"].max()

    # Diagnóstico de homônimos: mesmo nome, identidades diferentes.
    qtd_identidades_por_nome = (
        df.groupby("nome_normalizado")["_id_pessoa"]
        .nunique()
        .to_dict()
    )

    # Quantas universidades cada pessoa teve ao longo da série.
    qtd_universidades_por_pessoa = (
        df.groupby("_id_pessoa")["_codigo_universidade_detectado"]
        .nunique()
        .to_dict()
    )

    universidades_por_pessoa = (
        df.groupby("_id_pessoa")["_sigla_universidade"]
        .agg(juntar_unicos)
        .to_dict()
    )

    registros = []

    grupos = df.groupby(
        ["_id_pessoa", "_codigo_universidade_detectado"],
        sort=True,
        dropna=False,
    )

    for (id_pessoa, cod_universidade), grupo in grupos:
        grupo = grupo.sort_values(
            ["_competencia_indice", "MATRICULA"]
        ).copy()

        competencias_idx = sorted(
            grupo["_competencia_indice"].dropna().unique()
        )

        if not competencias_idx:
            continue

        inicio_idx = min(competencias_idx)
        fim_idx = max(competencias_idx)

        comp_inicio = indice_para_competencia(inicio_idx)
        comp_fim = indice_para_competencia(fim_idx)

        # Verifica se houve buracos entre início e fim.
        # Isso não aparece como lista de meses, mas ajuda a auditar.
        competencias_set = set(competencias_idx)
        intervalo_completo = set(range(inicio_idx, fim_idx + 1))
        competencias_faltantes = sorted(intervalo_completo - competencias_set)

        houve_gap = len(competencias_faltantes) > 0

        if fim_idx < ultima_idx:
            status = "nao_aparece_apos_mes_ano_fim"
        else:
            status = "presente_na_ultima_competencia_observada"

        nome_norm = primeiro_valido(grupo["nome_normalizado"])
        qtd_identidades_mesmo_nome = qtd_identidades_por_nome.get(nome_norm, 1)

        registros.append(
            {
                "_id_pessoa": id_pessoa,
                "_fonte_identidade": primeiro_valido(grupo["_fonte_identidade"]),

                "nome": primeiro_valido(grupo["nome"]),
                "nome_normalizado": nome_norm,
                "cpf": primeiro_valido(grupo["CPF"]),
                "ids_servidor_portal_observados": juntar_unicos(
                    grupo["Id_SERVIDOR_PORTAL"]
                ),
                "matriculas_observadas": juntar_unicos(
                    grupo["MATRICULA"]
                ),

                "sigla_universidade": primeiro_valido(
                    grupo["_sigla_universidade"]
                ),
                "nome_universidade": primeiro_valido(
                    grupo["_nome_universidade"]
                ),
                "estado": primeiro_valido(grupo["_estado"]),
                "codigo_universidade": cod_universidade,

                "competencia_inicio": comp_inicio,
                "mes_ano_inicio": competencia_para_mm_aaaa(comp_inicio),

                "competencia_fim": comp_fim,
                "mes_ano_fim": competencia_para_mm_aaaa(comp_fim),

                "status_vinculo_observado": status,

                "quantidade_meses_observados": grupo["competencia"].nunique(),

                "houve_gap_entre_inicio_e_fim": houve_gap,
                "quantidade_meses_faltantes_no_intervalo": len(
                    competencias_faltantes
                ),

                "teve_vinculo_em_mais_de_uma_universidade": (
                    qtd_universidades_por_pessoa.get(id_pessoa, 0) > 1
                ),
                "universidades_observadas_para_pessoa": (
                    universidades_por_pessoa.get(id_pessoa, "")
                ),

                "classificacao_nome_repetido": (
                    "nome_repetido_com_identidades_distintas_possivel_homonimo"
                    if qtd_identidades_mesmo_nome > 1
                    else "nome_sem_homonimo_detectado"
                ),
                "qtd_identidades_com_mesmo_nome": qtd_identidades_mesmo_nome,

                "descricoes_cargo_observadas": juntar_unicos(
                    grupo["DESCRICAO_CARGO"]
                ),
                "situacoes_vinculo_observadas": juntar_unicos(
                    grupo["SITUACAO_VINCULO"]
                ),
                "tipos_vinculo_observados": juntar_unicos(
                    grupo["TIPO_VINCULO"]
                ),
                "jornadas_observadas": juntar_unicos(
                    grupo["JORNADA_DE_TRABALHO"]
                ),
                "regimes_juridicos_observados": juntar_unicos(
                    grupo["REGIME_JURIDICO"]
                ),
                "org_exercicio_observados": juntar_unicos(
                    grupo["ORG_EXERCICIO"]
                ),
                "org_lotacao_observados": juntar_unicos(
                    grupo["ORG_LOTACAO"]
                ),
                "uf_exercicio_observadas": juntar_unicos(
                    grupo["UF_EXERCICIO"]
                ),
                "data_ingresso_orgao_observada": primeiro_valido(
                    grupo["DATA_INGRESSO_ORGAO"]
                ),
                "data_ingresso_cargofuncao_observada": primeiro_valido(
                    grupo["DATA_INGRESSO_CARGOFUNCAO"]
                ),
            }
        )

    df_periodos = pd.DataFrame(registros)

    if df_periodos.empty:
        return df_periodos

    df_periodos = df_periodos.sort_values(
        [
            "_id_pessoa",
            "competencia_inicio",
            "sigla_universidade",
        ]
    ).reset_index(drop=True)

    df_periodos["ordem_vinculo_para_pessoa"] = (
        df_periodos.groupby("_id_pessoa").cumcount() + 1
    )

    df_periodos["total_vinculos_institucionais_para_pessoa"] = (
        df_periodos.groupby("_id_pessoa")["_id_pessoa"].transform("count")
    )

    df_periodos["id_vinculo_institucional"] = (
        df_periodos["_id_pessoa"].astype(str)
        + "|"
        + df_periodos["codigo_universidade"].astype(str)
    )

    colunas_prioridade = [
        "id_vinculo_institucional",
        "_id_pessoa",
        "_fonte_identidade",

        "nome",
        "cpf",

        "sigla_universidade",
        "nome_universidade",
        "estado",
        "codigo_universidade",

        "mes_ano_inicio",
        "mes_ano_fim",
        "competencia_inicio",
        "competencia_fim",

        "status_vinculo_observado",
        "quantidade_meses_observados",

        "teve_vinculo_em_mais_de_uma_universidade",
        "universidades_observadas_para_pessoa",
        "ordem_vinculo_para_pessoa",
        "total_vinculos_institucionais_para_pessoa",

        "classificacao_nome_repetido",
        "qtd_identidades_com_mesmo_nome",

        "houve_gap_entre_inicio_e_fim",
        "quantidade_meses_faltantes_no_intervalo",
    ]

    colunas = [
        coluna
        for coluna in colunas_prioridade
        if coluna in df_periodos.columns
    ]

    colunas += [
        coluna
        for coluna in df_periodos.columns
        if coluna not in colunas
    ]

    return df_periodos[colunas]


def salvar_resultados(df_periodos, diagnostico):
    garantir_pastas()

    caminho_geral = (
        PERIODOS_ATIVOS_DIR
        / "professores_magisterio_superior_periodos_ativos_geral.csv"
    )

    df_periodos.to_csv(
        caminho_geral,
        sep=CSV_SEP,
        index=False,
        encoding=CSV_SAIDA_ENCODING,
        lineterminator="\n",
    )

    for sigla, df_uni in df_periodos.groupby(
        "sigla_universidade",
        dropna=False,
    ):
        sigla = (
            valor_limpo(sigla)
            .replace("/", "_")
            .replace("\\", "_")
            or "SEM_SIGLA"
        )

        caminho_uni = (
            PERIODOS_POR_UNIVERSIDADE_DIR
            / f"{sigla}_periodos_ativos.csv"
        )

        df_uni.to_csv(
            caminho_uni,
            sep=CSV_SEP,
            index=False,
            encoding=CSV_SAIDA_ENCODING,
            lineterminator="\n",
        )

    caminho_diag = DIAGNOSTICOS_DIR / "nomes_repetidos_diagnostico.csv"

    diagnostico.to_csv(
        caminho_diag,
        sep=CSV_SEP,
        index=False,
        encoding=CSV_SAIDA_ENCODING,
        lineterminator="\n",
    )

    return caminho_geral, PERIODOS_POR_UNIVERSIDADE_DIR, caminho_diag


def executar_pipeline_periodos_ativos():
    garantir_pastas()

    df_mensal = carregar_base_mensal()

    diagnostico = gerar_diagnostico_nomes_repetidos(df_mensal)

    df_periodos = construir_periodos(df_mensal)

    caminho_geral, pasta_unis, caminho_diag = salvar_resultados(
        df_periodos,
        diagnostico,
    )

    print("\n" + "=" * 80)
    print("Resumo da etapa 2 | períodos ativos")
    print("=" * 80)
    print(f"Registros mensais lidos: {len(df_mensal)}")
    print(f"Professores únicos detectados: {df_mensal['_id_pessoa'].nunique()}")
    print(f"Períodos professor-universidade gerados: {len(df_periodos)}")
    print(f"Nomes repetidos com identidades distintas: {len(diagnostico)}")
    print(f"CSV geral: {caminho_geral}")
    print(f"CSVs por universidade: {pasta_unis}")
    print(f"Diagnóstico de nomes repetidos: {caminho_diag}")
    print("=" * 80)

    if not df_periodos.empty:
        print("\nPeríodos por universidade:")
        print(
            df_periodos["sigla_universidade"]
            .value_counts()
            .sort_index()
        )

    return df_periodos


if __name__ == "__main__":
    executar_pipeline_periodos_ativos()