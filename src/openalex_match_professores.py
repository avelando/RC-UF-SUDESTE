import pandas as pd
from tqdm import tqdm

from .config import (
    PROFESSORES_PERIODOS_ATIVOS_GERAL_PATH,
    UF_WORKS_COM_AUTHOR_IDS_PATH,
    UF_WORKS_SEM_AUTHOR_IDS_PATH,
    OPENALEX_PROFESSORES_DIR,
    OPENALEX_AUDITORIA_DIR,
    OPENALEX_MATCH_TODOS_ELEGIVEIS_PATH,
    OPENALEX_MATCH_COM_AUTHOR_ID_PATH,
    OPENALEX_MATCH_OCORRENCIAS_PATH,
    OPENALEX_MATCH_NOMES_NAO_ELEGIVEIS_PATH,
    OPENALEX_MATCH_ACEITOS_CONSERVADOR_PATH,
    OPENALEX_MATCH_PENDENTES_REVISAO_PATH,
)

from .text_utils import normalizar_texto


CSV_SEP_PROFESSORES = ";"
CSV_SEP_WORKS = ","
CSV_ENCODING = "utf-8-sig"
CHUNKSIZE_WORKS = 25_000

COL_AUTHOR = "Author"
COL_AUTHOR_IDS = "Author IDs"
COL_ORCID = "ORCID"
COL_INSTITUTION = "Institution"
COL_INSTITUTION_IDS = "Institution IDs"
COL_WORK_ID = "Work ID"
COL_YEAR = "Year"
COL_DATE = "Date"
COL_TITLE = "Title"


COLUNAS_PROFESSORES_NECESSARIAS = [
    "_id_pessoa",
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
    "teve_vinculo_em_mais_de_uma_universidade",
]


def valor_limpo(valor):
    if pd.isna(valor):
        return ""

    texto = str(valor).strip()

    if texto.lower() in {"nan", "none", "null"}:
        return ""

    return texto


def juntar_unicos(valores, sep=" | "):
    vistos = set()
    saida = []

    for valor in valores:
        texto = valor_limpo(valor)

        if texto and texto not in vistos:
            vistos.add(texto)
            saida.append(texto)

    return sep.join(saida)


def normalizar_orcid(valor):
    texto = valor_limpo(valor)

    if not texto:
        return ""

    texto = texto.replace("https://orcid.org/", "")
    texto = texto.replace("http://orcid.org/", "")
    texto = texto.strip().upper()

    return texto


def juntar_orcids_unicos(valores, sep=" | "):
    vistos = set()
    saida = []

    for valor in valores:
        orcid = normalizar_orcid(valor)

        if orcid and orcid not in vistos:
            vistos.add(orcid)
            saida.append(orcid)

    return sep.join(saida)


def avaliar_author_ids_por_orcid(ocorrencias):
    """
    Avalia se múltiplos Author IDs podem ser tratados como fragmentação
    do mesmo autor usando ORCID.

    Regra conservadora:
    - 1 Author ID: resolvido por unicidade.
    - múltiplos Author IDs:
        - só resolve se todos os Author IDs tiverem ORCID
          e todos apontarem para o mesmo ORCID.
    """

    author_ids = sorted(
        {
            valor_limpo(valor)
            for valor in ocorrencias["author_id_openalex"]
            if valor_limpo(valor)
        }
    )

    author_id_para_orcids = {author_id: set() for author_id in author_ids}

    for _, row in ocorrencias.iterrows():
        author_id = valor_limpo(row.get("author_id_openalex", ""))
        orcid = normalizar_orcid(row.get("orcid_openalex", ""))

        if not author_id:
            continue

        if author_id not in author_id_para_orcids:
            author_id_para_orcids[author_id] = set()

        if orcid:
            author_id_para_orcids[author_id].add(orcid)

    orcids_validos = sorted(
        {
            orcid
            for orcids in author_id_para_orcids.values()
            for orcid in orcids
            if orcid
        }
    )

    resumo_orcids_por_author_id = " | ".join(
        [
            f"{author_id}={','.join(sorted(orcids)) if orcids else 'sem_orcid'}"
            for author_id, orcids in author_id_para_orcids.items()
        ]
    )

    if len(author_ids) == 0:
        return {
            "author_ids": [],
            "author_ids_resolvidos": [],
            "orcids_validos": orcids_validos,
            "qtd_orcids_validos": len(orcids_validos),
            "orcids_por_author_id_openalex": resumo_orcids_por_author_id,
            "status_unicidade_openalex": "sem_author_id",
            "status_orcid_openalex": "sem_author_id",
            "author_id_resolvido_rodada1": False,
        }

    if len(author_ids) == 1:
        status_orcid = (
            "author_id_unico_com_orcid"
            if len(orcids_validos) >= 1
            else "author_id_unico_sem_orcid"
        )

        return {
            "author_ids": author_ids,
            "author_ids_resolvidos": author_ids,
            "orcids_validos": orcids_validos,
            "qtd_orcids_validos": len(orcids_validos),
            "orcids_por_author_id_openalex": resumo_orcids_por_author_id,
            "status_unicidade_openalex": "nome_openalex_com_author_id_unico",
            "status_orcid_openalex": status_orcid,
            "author_id_resolvido_rodada1": True,
        }

    todos_author_ids_tem_orcid = all(
        len(author_id_para_orcids.get(author_id, set())) > 0
        for author_id in author_ids
    )

    todos_author_ids_tem_o_mesmo_orcid = (
        len(orcids_validos) == 1
        and all(
            author_id_para_orcids.get(author_id, set()) == set(orcids_validos)
            for author_id in author_ids
        )
    )

    if todos_author_ids_tem_orcid and todos_author_ids_tem_o_mesmo_orcid:
        return {
            "author_ids": author_ids,
            "author_ids_resolvidos": author_ids,
            "orcids_validos": orcids_validos,
            "qtd_orcids_validos": len(orcids_validos),
            "orcids_por_author_id_openalex": resumo_orcids_por_author_id,
            "status_unicidade_openalex": (
                "nome_openalex_com_multiplos_author_ids_resolvidos_por_orcid"
            ),
            "status_orcid_openalex": (
                "multiplos_author_ids_com_mesmo_orcid"
            ),
            "author_id_resolvido_rodada1": True,
        }

    if len(orcids_validos) > 1:
        status_orcid = "multiplos_author_ids_com_orcids_distintos"
    elif len(orcids_validos) == 1:
        status_orcid = (
            "multiplos_author_ids_com_orcid_unico_mas_algum_author_id_sem_orcid"
        )
    else:
        status_orcid = "multiplos_author_ids_sem_orcid"

    return {
        "author_ids": author_ids,
        "author_ids_resolvidos": [],
        "orcids_validos": orcids_validos,
        "qtd_orcids_validos": len(orcids_validos),
        "orcids_por_author_id_openalex": resumo_orcids_por_author_id,
        "status_unicidade_openalex": (
            "nome_openalex_com_multiplos_author_ids_nao_resolvidos"
        ),
        "status_orcid_openalex": status_orcid,
        "author_id_resolvido_rodada1": False,
    }


def decidir_status_aceite_rodada1(author_id_resolvido, qtd_works_periodo_inst):
    """
    Rodada 1 conservadora:
    só aceita se o Author ID estiver resolvido e houver evidência
    de período + instituição alinhada.
    """

    if not author_id_resolvido:
        return (
            False,
            "pendente_revisao_author_id_nao_resolvido",
        )

    if qtd_works_periodo_inst <= 0:
        return (
            False,
            "pendente_revisao_sem_periodo_e_instituicao_compativeis",
        )

    return (
        True,
        "aceito_rodada1_conservadora_author_id_periodo_instituicao",
    )


def split_pipe(valor):
    texto = valor_limpo(valor)

    if texto == "":
        return []

    return [parte.strip() for parte in texto.split("|")]


def contar_tokens_nome(nome_normalizado):
    texto = valor_limpo(nome_normalizado)

    if not texto:
        return 0

    return len([parte for parte in texto.split(" ") if parte])


def competencia_para_int(valor):
    texto = valor_limpo(valor)

    if texto.isdigit() and len(texto) == 6:
        return int(texto)

    return None


def ano_de_competencia(valor):
    comp = competencia_para_int(valor)

    if comp is None:
        return None

    return comp // 100


def extrair_competencia_publicacao(data_publicacao, ano_publicacao):
    """
    Retorna competência AAAAMM quando a coluna Date permite.

    Exemplo:
    2020-04-03 -> 202004
    """

    data_txt = valor_limpo(data_publicacao)

    if len(data_txt) >= 7:
        ano = data_txt[:4]
        mes = data_txt[5:7]

        if ano.isdigit() and mes.isdigit():
            mes_int = int(mes)

            if 1 <= mes_int <= 12:
                return int(f"{ano}{mes}")

    return None


def extrair_ano_publicacao(data_publicacao, ano_publicacao):
    data_txt = valor_limpo(data_publicacao)

    if len(data_txt) >= 4 and data_txt[:4].isdigit():
        return int(data_txt[:4])

    ano_txt = valor_limpo(ano_publicacao)

    if ano_txt.isdigit():
        return int(ano_txt)

    return None


def publicacao_compativel_com_periodo(row_professor, row_ocorrencia):
    inicio = competencia_para_int(row_professor.get("competencia_inicio", ""))
    fim = competencia_para_int(row_professor.get("competencia_fim", ""))

    if inicio is None or fim is None:
        return False

    competencia_publicacao = row_ocorrencia.get("competencia_publicacao")

    if (
        pd.notna(competencia_publicacao)
        and valor_limpo(competencia_publicacao) != ""
    ):
        return inicio <= int(competencia_publicacao) <= fim

    ano_publicacao = row_ocorrencia.get("ano_publicacao")

    if pd.notna(ano_publicacao) and valor_limpo(ano_publicacao) != "":
        ano = int(ano_publicacao)
        ano_inicio = ano_de_competencia(str(inicio))
        ano_fim = ano_de_competencia(str(fim))

        if ano_inicio is None or ano_fim is None:
            return False

        return ano_inicio <= ano <= ano_fim

    return False


def instituicao_compativel_com_vinculo(row_professor, row_ocorrencia):
    """
    A instituição só é usada como evidência quando a lista de instituições
    pode ser lida na mesma ordem dos autores.

    Regra conservadora:
    Author, Author IDs, Institution e Institution IDs precisam ter o mesmo tamanho.
    """

    if not bool(row_ocorrencia.get("instituicoes_alinhadas_com_autores", False)):
        return False

    inst_author = normalizar_texto(
        row_ocorrencia.get("institution_author_alinhada", "")
    )
    inst_prof = normalizar_texto(row_professor.get("nome_universidade", ""))
    sigla_prof = normalizar_texto(row_professor.get("sigla_universidade", ""))

    if not inst_author:
        return False

    candidatos = [valor for valor in [inst_prof, sigla_prof] if valor]

    for candidato in candidatos:
        if inst_author == candidato:
            return True

        if candidato in inst_author or inst_author in candidato:
            return True

    return False


def garantir_pastas():
    OPENALEX_PROFESSORES_DIR.mkdir(parents=True, exist_ok=True)
    OPENALEX_AUDITORIA_DIR.mkdir(parents=True, exist_ok=True)


def validar_colunas_professores(df):
    faltantes = [
        coluna
        for coluna in COLUNAS_PROFESSORES_NECESSARIAS
        if coluna not in df.columns
    ]

    if faltantes:
        raise ValueError(
            "Colunas ausentes na base de professores por períodos ativos: "
            + ", ".join(faltantes)
        )


def validar_colunas_works(df):
    obrigatorias = [
        COL_AUTHOR,
        COL_AUTHOR_IDS,
        COL_WORK_ID,
        COL_DATE,
        COL_YEAR,
    ]

    faltantes = [coluna for coluna in obrigatorias if coluna not in df.columns]

    if faltantes:
        raise ValueError(
            "Colunas ausentes na base UF_works_com_author_ids.csv: "
            + ", ".join(faltantes)
        )


def carregar_professores_periodos():
    if not PROFESSORES_PERIODOS_ATIVOS_GERAL_PATH.exists():
        raise FileNotFoundError(
            "Arquivo de professores por períodos ativos não encontrado: "
            f"{PROFESSORES_PERIODOS_ATIVOS_GERAL_PATH}\n"
            "Rode antes a etapa 4 do menu."
        )

    df = pd.read_csv(
        PROFESSORES_PERIODOS_ATIVOS_GERAL_PATH,
        sep=CSV_SEP_PROFESSORES,
        encoding=CSV_ENCODING,
        dtype=str,
        low_memory=False,
    )

    validar_colunas_professores(df)

    df["nome"] = df["nome"].map(valor_limpo)
    df["nome_normalizado_match"] = df["nome"].map(normalizar_texto)
    df["qtd_tokens_nome_match"] = df["nome_normalizado_match"].map(
        contar_tokens_nome
    )

    qtd_pessoas_por_nome = (
        df.groupby("nome_normalizado_match")["_id_pessoa"]
        .nunique()
        .to_dict()
    )

    df["qtd_pessoas_com_mesmo_nome_match"] = df[
        "nome_normalizado_match"
    ].map(qtd_pessoas_por_nome)

    df["elegivel_rodada1_nome_unico_siape"] = (
        (df["nome_normalizado_match"] != "")
        & (df["qtd_tokens_nome_match"] >= 2)
        & (df["qtd_pessoas_com_mesmo_nome_match"] == 1)
    )

    return df


def salvar_nomes_nao_elegiveis(df_professores):
    df_diag = df_professores[
        ~df_professores["elegivel_rodada1_nome_unico_siape"]
    ].copy()

    if df_diag.empty:
        df_diag = pd.DataFrame(
            columns=list(df_professores.columns)
            + ["motivo_nao_elegivel_rodada1"]
        )
    else:
        motivos = []

        for _, row in df_diag.iterrows():
            if valor_limpo(row.get("nome_normalizado_match", "")) == "":
                motivos.append("nome_vazio")
            elif int(row.get("qtd_tokens_nome_match", 0)) < 2:
                motivos.append("nome_incompleto")
            elif int(row.get("qtd_pessoas_com_mesmo_nome_match", 0)) > 1:
                motivos.append("nome_repetido_em_mais_de_uma_pessoa_siape")
            else:
                motivos.append("nao_elegivel")

        df_diag["motivo_nao_elegivel_rodada1"] = motivos

    df_diag.to_csv(
        OPENALEX_MATCH_NOMES_NAO_ELEGIVEIS_PATH,
        sep=CSV_SEP_PROFESSORES,
        index=False,
        encoding=CSV_ENCODING,
        lineterminator="\n",
    )


def extrair_ocorrencias_openalex(nomes_elegiveis):
    if not UF_WORKS_COM_AUTHOR_IDS_PATH.exists():
        raise FileNotFoundError(
            "Arquivo UF_works_com_author_ids.csv não encontrado: "
            f"{UF_WORKS_COM_AUTHOR_IDS_PATH}\n"
            "Rode antes a etapa 5 do menu."
        )

    ocorrencias = []

    leitor = pd.read_csv(
        UF_WORKS_COM_AUTHOR_IDS_PATH,
        sep=CSV_SEP_WORKS,
        encoding=CSV_ENCODING,
        dtype=str,
        chunksize=CHUNKSIZE_WORKS,
        low_memory=False,
    )

    for chunk in tqdm(
        leitor,
        desc="Buscando professores em UF_works",
        unit="chunk",
    ):
        validar_colunas_works(chunk)

        for row_dict in chunk.to_dict("records"):
            autores = split_pipe(row_dict.get(COL_AUTHOR, ""))
            author_ids = split_pipe(row_dict.get(COL_AUTHOR_IDS, ""))
            orcids = split_pipe(row_dict.get(COL_ORCID, ""))
            instituicoes = split_pipe(row_dict.get(COL_INSTITUTION, ""))
            institution_ids = split_pipe(row_dict.get(COL_INSTITUTION_IDS, ""))

            if not autores or not author_ids:
                continue

            qtd_authors = len(autores)
            qtd_author_ids = len(author_ids)
            qtd_instituicoes = len(instituicoes)
            qtd_institution_ids = len(institution_ids)
            qtd_orcids = len(orcids)

            # A etapa anterior já deveria garantir isso.
            # Esta barreira evita erro silencioso caso o arquivo seja trocado.
            if qtd_authors != qtd_author_ids:
                continue

            instituicoes_alinhadas = (
                qtd_authors == qtd_instituicoes == qtd_institution_ids
            )

            orcids_alinhados = qtd_authors == qtd_orcids

            work_id = valor_limpo(row_dict.get(COL_WORK_ID, ""))
            data_publicacao = valor_limpo(row_dict.get(COL_DATE, ""))
            ano_publicacao_bruto = valor_limpo(row_dict.get(COL_YEAR, ""))

            competencia_publicacao = extrair_competencia_publicacao(
                data_publicacao,
                ano_publicacao_bruto,
            )

            ano_publicacao = extrair_ano_publicacao(
                data_publicacao,
                ano_publicacao_bruto,
            )

            titulo = valor_limpo(row_dict.get(COL_TITLE, ""))

            for posicao, nome_author in enumerate(autores):
                nome_author_norm = normalizar_texto(nome_author)

                if nome_author_norm not in nomes_elegiveis:
                    continue

                institution_author = ""
                institution_id_author = ""

                if instituicoes_alinhadas:
                    institution_author = valor_limpo(instituicoes[posicao])
                    institution_id_author = valor_limpo(
                        institution_ids[posicao]
                    )

                orcid_author = ""

                if orcids_alinhados:
                    orcid_author = valor_limpo(orcids[posicao])

                ocorrencias.append(
                    {
                        "nome_normalizado_match": nome_author_norm,
                        "nome_citado_openalex": valor_limpo(nome_author),
                        "author_id_openalex": valor_limpo(author_ids[posicao]),
                        "orcid_openalex": orcid_author,
                        "work_id": work_id,
                        "title": titulo,
                        "date": data_publicacao,
                        "year": ano_publicacao_bruto,
                        "competencia_publicacao": competencia_publicacao,
                        "ano_publicacao": ano_publicacao,
                        "posicao_autor": posicao + 1,
                        "qtd_authors": qtd_authors,
                        "qtd_instituicoes": qtd_instituicoes,
                        "qtd_institution_ids": qtd_institution_ids,
                        "instituicoes_alinhadas_com_autores": (
                            instituicoes_alinhadas
                        ),
                        "institution_author_alinhada": institution_author,
                        "institution_id_author_alinhado": institution_id_author,
                        "institutions_work": valor_limpo(
                            row_dict.get(COL_INSTITUTION, "")
                        ),
                        "institution_ids_work": valor_limpo(
                            row_dict.get(COL_INSTITUTION_IDS, "")
                        ),
                    }
                )

    df_ocorrencias = pd.DataFrame(ocorrencias)

    if df_ocorrencias.empty:
        return pd.DataFrame(
            columns=[
                "nome_normalizado_match",
                "nome_citado_openalex",
                "author_id_openalex",
                "orcid_openalex",
                "work_id",
                "title",
                "date",
                "year",
                "competencia_publicacao",
                "ano_publicacao",
                "posicao_autor",
                "qtd_authors",
                "qtd_instituicoes",
                "qtd_institution_ids",
                "instituicoes_alinhadas_com_autores",
                "institution_author_alinhada",
                "institution_id_author_alinhado",
                "institutions_work",
                "institution_ids_work",
            ]
        )

    df_ocorrencias = df_ocorrencias.drop_duplicates(
        subset=[
            "nome_normalizado_match",
            "author_id_openalex",
            "work_id",
        ]
    ).reset_index(drop=True)

    return df_ocorrencias


def montar_resultados_professores(df_professores_elegiveis, df_ocorrencias):
    ocorrencias_por_nome = {
        nome: grupo.reset_index(drop=True)
        for nome, grupo in df_ocorrencias.groupby("nome_normalizado_match")
    }

    registros = []

    for _, professor in tqdm(
        df_professores_elegiveis.iterrows(),
        total=len(df_professores_elegiveis),
        desc="Consolidando matches por professor-vínculo",
    ):
        nome_norm = professor["nome_normalizado_match"]
        ocorrencias = ocorrencias_por_nome.get(nome_norm)

        base = professor.to_dict()

        if ocorrencias is None or ocorrencias.empty:
            base.update(
                {
                    "author_ids_openalex": "",
                    "author_ids_resolvidos_rodada1": "",
                    "qtd_author_ids_openalex": 0,
                    "qtd_author_ids_resolvidos_rodada1": 0,
                    "nomes_citados_openalex": "",
                    "orcids_openalex": "",
                    "qtd_orcids_openalex": 0,
                    "orcids_por_author_id_openalex": "",
                    "work_ids_openalex": "",
                    "qtd_works_openalex": 0,
                    "work_ids_periodo_compativel": "",
                    "qtd_works_periodo_compativel": 0,
                    "work_ids_periodo_e_instituicao_compativeis": "",
                    "qtd_works_periodo_e_instituicao_compativeis": 0,
                    "instituicoes_author_alinhadas_compativeis": "",
                    "status_unicidade_openalex": "sem_match_nome_openalex",
                    "status_orcid_openalex": "sem_match_nome_openalex",
                    "status_match_nome_author_id": "sem_match_nome_openalex",
                    "status_match_periodo_instituicao": "sem_match_nome_openalex",
                    "aceito_rodada1_conservadora": False,
                    "status_decisao_rodada1": "pendente_revisao_sem_match_nome_openalex",
                    "status_match_rodada1": "sem_match_nome_openalex",
                }
            )
            registros.append(base)
            continue

        ocorrencias = ocorrencias.copy()

        avaliacao_author_id = avaliar_author_ids_por_orcid(ocorrencias)

        author_ids = avaliacao_author_id["author_ids"]
        author_ids_resolvidos = avaliacao_author_id["author_ids_resolvidos"]

        mascara_periodo = ocorrencias.apply(
            lambda row: publicacao_compativel_com_periodo(professor, row),
            axis=1,
        )

        ocorrencias_periodo = ocorrencias[mascara_periodo].copy()

        if not ocorrencias_periodo.empty:
            mascara_inst = ocorrencias_periodo.apply(
                lambda row: instituicao_compativel_com_vinculo(professor, row),
                axis=1,
            )
            ocorrencias_periodo_inst = ocorrencias_periodo[
                mascara_inst
            ].copy()
        else:
            ocorrencias_periodo_inst = ocorrencias_periodo.copy()

        qtd_works_periodo_inst = ocorrencias_periodo_inst[
            "work_id"
        ].nunique()

        aceito_rodada1, status_decisao = decidir_status_aceite_rodada1(
            author_id_resolvido=avaliacao_author_id[
                "author_id_resolvido_rodada1"
            ],
            qtd_works_periodo_inst=qtd_works_periodo_inst,
        )

        if len(author_ids) == 1:
            status_nome = "match_nome_unico_siape_e_openalex_author_id_unico"
        elif avaliacao_author_id["author_id_resolvido_rodada1"]:
            status_nome = (
                "match_nome_unico_siape_multiplos_author_ids_"
                "resolvidos_por_orcid_unico"
            )
        else:
            status_nome = (
                "match_nome_unico_siape_multiplos_author_ids_"
                "nao_resolvidos_por_orcid"
            )

        if not ocorrencias_periodo_inst.empty:
            status_periodo = "match_com_periodo_e_instituicao_compativeis"
        elif not ocorrencias_periodo.empty:
            status_periodo = "match_com_periodo_compativel_sem_instituicao"
        else:
            status_periodo = "match_sem_work_compativel_no_vinculo"

        status_final = f"{status_nome}__{status_periodo}__{status_decisao}"

        base.update(
            {
                "author_ids_openalex": " | ".join(author_ids),
                "author_ids_resolvidos_rodada1": " | ".join(
                    author_ids_resolvidos
                ),
                "qtd_author_ids_openalex": len(author_ids),
                "qtd_author_ids_resolvidos_rodada1": len(
                    author_ids_resolvidos
                ),

                "nomes_citados_openalex": juntar_unicos(
                    ocorrencias["nome_citado_openalex"]
                ),

                "orcids_openalex": " | ".join(
                    avaliacao_author_id["orcids_validos"]
                ),
                "qtd_orcids_openalex": avaliacao_author_id[
                    "qtd_orcids_validos"
                ],
                "orcids_por_author_id_openalex": avaliacao_author_id[
                    "orcids_por_author_id_openalex"
                ],

                "work_ids_openalex": juntar_unicos(
                    ocorrencias["work_id"]
                ),
                "qtd_works_openalex": ocorrencias["work_id"].nunique(),

                "work_ids_periodo_compativel": juntar_unicos(
                    ocorrencias_periodo["work_id"]
                ),
                "qtd_works_periodo_compativel": ocorrencias_periodo[
                    "work_id"
                ].nunique(),

                "work_ids_periodo_e_instituicao_compativeis": juntar_unicos(
                    ocorrencias_periodo_inst["work_id"]
                ),
                "qtd_works_periodo_e_instituicao_compativeis": (
                    qtd_works_periodo_inst
                ),

                "instituicoes_author_alinhadas_compativeis": juntar_unicos(
                    ocorrencias_periodo_inst["institution_author_alinhada"]
                ),

                "status_unicidade_openalex": avaliacao_author_id[
                    "status_unicidade_openalex"
                ],
                "status_orcid_openalex": avaliacao_author_id[
                    "status_orcid_openalex"
                ],
                "status_match_nome_author_id": status_nome,
                "status_match_periodo_instituicao": status_periodo,
                "aceito_rodada1_conservadora": aceito_rodada1,
                "status_decisao_rodada1": status_decisao,
                "status_match_rodada1": status_final,
            }
        )

        registros.append(base)

    df_resultado = pd.DataFrame(registros)

    colunas_prioridade = [
        "id_vinculo_institucional",
        "_id_pessoa",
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

        "teve_vinculo_em_mais_de_uma_universidade",

        "author_ids_openalex",
        "author_ids_resolvidos_rodada1",
        "qtd_author_ids_openalex",
        "qtd_author_ids_resolvidos_rodada1",

        "nomes_citados_openalex",
        "orcids_openalex",
        "qtd_orcids_openalex",
        "orcids_por_author_id_openalex",

        "work_ids_openalex",
        "qtd_works_openalex",

        "work_ids_periodo_compativel",
        "qtd_works_periodo_compativel",

        "work_ids_periodo_e_instituicao_compativeis",
        "qtd_works_periodo_e_instituicao_compativeis",
        "instituicoes_author_alinhadas_compativeis",

        "status_unicidade_openalex",
        "status_orcid_openalex",
        "status_match_nome_author_id",
        "status_match_periodo_instituicao",
        "aceito_rodada1_conservadora",
        "status_decisao_rodada1",
        "status_match_rodada1",

        "nome_normalizado_match",
        "qtd_pessoas_com_mesmo_nome_match",
    ]

    colunas = [
        coluna
        for coluna in colunas_prioridade
        if coluna in df_resultado.columns
    ]

    colunas += [
        coluna
        for coluna in df_resultado.columns
        if coluna not in colunas
    ]

    return df_resultado[colunas]


def selecionar_colunas_professores_final(df):
    """
    Mantém apenas as colunas relevantes para a base final de professores.

    Remove colunas de auditoria, como:
    - IDs de trabalhos;
    - quantidades de trabalhos;
    - colunas técnicas de contagem;
    - colunas auxiliares usadas apenas no processamento.
    """

    colunas_finais = [
        # Identificação do vínculo/pessoa
        "id_vinculo_institucional",
        "_id_pessoa",
        "nome",
        "cpf",

        # Dados institucionais do vínculo
        "sigla_universidade",
        "nome_universidade",
        "estado",
        "codigo_universidade",
        "mes_ano_inicio",
        "mes_ano_fim",
        "competencia_inicio",
        "competencia_fim",
        "teve_vinculo_em_mais_de_uma_universidade",

        # Dados OpenAlex principais
        "author_ids_openalex",
        "author_ids_resolvidos_rodada1",
        "nomes_citados_openalex",
        "orcids_openalex",
        "orcids_por_author_id_openalex",

        # Evidência institucional usada na decisão
        "instituicoes_author_alinhadas_compativeis",

        # Status da vinculação
        "status_unicidade_openalex",
        "status_orcid_openalex",
        "status_match_nome_author_id",
        "status_match_periodo_instituicao",
        "aceito_rodada1_conservadora",
        "status_decisao_rodada1",
        "status_match_rodada1",
    ]

    colunas_existentes = [
        coluna
        for coluna in colunas_finais
        if coluna in df.columns
    ]

    return df[colunas_existentes].copy()


def extrair_ids_pipe_de_serie(serie):
    ids = set()

    for valor in serie.dropna():
        partes = split_pipe(valor)

        for parte in partes:
            parte = valor_limpo(parte)

            if parte:
                ids.add(parte)

    return ids


def contar_works_e_author_ids_openalex():
    """
    Conta trabalhos e Author IDs disponíveis nas planilhas da opção 5.

    Usa:
    - UF_works_com_author_ids.csv
    - UF_works_sem_author_ids.csv
    """

    total_works_com_author_ids = 0
    total_works_sem_author_ids = 0

    work_ids_com_author_ids = set()
    work_ids_sem_author_ids = set()
    author_ids_openalex = set()

    if UF_WORKS_COM_AUTHOR_IDS_PATH.exists():
        leitor = pd.read_csv(
            UF_WORKS_COM_AUTHOR_IDS_PATH,
            sep=CSV_SEP_WORKS,
            encoding=CSV_ENCODING,
            dtype=str,
            chunksize=CHUNKSIZE_WORKS,
            low_memory=False,
            usecols=[COL_WORK_ID, COL_AUTHOR_IDS],
        )

        for chunk in leitor:
            total_works_com_author_ids += len(chunk)

            work_ids_com_author_ids.update(
                chunk[COL_WORK_ID].dropna().map(str)
            )

            for valor in chunk[COL_AUTHOR_IDS].dropna():
                for author_id in str(valor).split("|"):
                    author_id = author_id.strip()

                    if author_id:
                        author_ids_openalex.add(author_id)

    if UF_WORKS_SEM_AUTHOR_IDS_PATH.exists():
        leitor = pd.read_csv(
            UF_WORKS_SEM_AUTHOR_IDS_PATH,
            sep=CSV_SEP_WORKS,
            encoding=CSV_ENCODING,
            dtype=str,
            chunksize=CHUNKSIZE_WORKS,
            low_memory=False,
            usecols=[COL_WORK_ID],
        )

        for chunk in leitor:
            total_works_sem_author_ids += len(chunk)

            work_ids_sem_author_ids.update(
                chunk[COL_WORK_ID].dropna().map(str)
            )

    return {
        "total_works_com_author_ids": total_works_com_author_ids,
        "total_works_sem_author_ids": total_works_sem_author_ids,
        "work_ids_com_author_ids": work_ids_com_author_ids,
        "work_ids_sem_author_ids": work_ids_sem_author_ids,
        "author_ids_openalex": author_ids_openalex,
    }


def imprimir_relatorio_detalhado_rodada1(
    df_professores,
    df_elegiveis,
    df_resultado,
    df_ocorrencias,
    df_com_author_id_full,
    df_aceitos_full,
    df_pendentes_full,
):
    """
    Imprime um relatório detalhado da rodada 1.

    Importante:
    - "com Author ID" significa candidato encontrado;
    - "aceito conservadoramente" significa match mais seguro;
    - "work vinculado a author aceito" não é a mesma coisa que
      "work validado com período + instituição".
    """

    print("\nCalculando relatório detalhado da rodada 1...")

    resumo_works = contar_works_e_author_ids_openalex()

    work_ids_com_author_ids = resumo_works["work_ids_com_author_ids"]
    author_ids_openalex = resumo_works["author_ids_openalex"]

    # Professores e pessoas
    total_vinculos_professores = len(df_professores)
    total_pessoas_professores = df_professores["_id_pessoa"].nunique()

    total_vinculos_elegiveis = len(df_elegiveis)
    total_pessoas_elegiveis = df_elegiveis["_id_pessoa"].nunique()

    total_vinculos_com_author_id = len(df_com_author_id_full)
    total_pessoas_com_author_id = df_com_author_id_full["_id_pessoa"].nunique()

    total_vinculos_aceitos = len(df_aceitos_full)
    total_pessoas_aceitas = df_aceitos_full["_id_pessoa"].nunique()

    total_vinculos_pendentes = len(df_pendentes_full)
    total_pessoas_pendentes = df_pendentes_full["_id_pessoa"].nunique()

    # Nomes repetidos no SIAPE
    df_nomes_repetidos = df_professores[
        df_professores["qtd_pessoas_com_mesmo_nome_match"].fillna(0).astype(int) > 1
    ].copy()

    total_vinculos_nome_repetido = len(df_nomes_repetidos)
    total_pessoas_nome_repetido = df_nomes_repetidos["_id_pessoa"].nunique()
    total_nomes_repetidos = df_nomes_repetidos["nome_normalizado_match"].nunique()

    total_nomes_repetidos_com_mais_de_uma_instituicao = 0

    if not df_nomes_repetidos.empty:
        total_nomes_repetidos_com_mais_de_uma_instituicao = (
            df_nomes_repetidos
            .groupby("nome_normalizado_match")["sigla_universidade"]
            .nunique()
            .gt(1)
            .sum()
        )

    # Works vinculados
    works_candidatos_por_nome = extrair_ids_pipe_de_serie(
        df_resultado["work_ids_openalex"]
    )

    works_candidatos_com_periodo = extrair_ids_pipe_de_serie(
        df_resultado["work_ids_periodo_compativel"]
    )

    works_validados_periodo_instituicao = extrair_ids_pipe_de_serie(
        df_aceitos_full["work_ids_periodo_e_instituicao_compativeis"]
    )

    works_ligados_a_author_ids_aceitos = extrair_ids_pipe_de_serie(
        df_aceitos_full["work_ids_openalex"]
    )

    # Author IDs vinculados
    author_ids_aceitos = extrair_ids_pipe_de_serie(
        df_aceitos_full["author_ids_resolvidos_rodada1"]
    )

    author_ids_candidatos = extrair_ids_pipe_de_serie(
        df_com_author_id_full["author_ids_openalex"]
    )

    works_com_author_ids_nao_ligados_a_author_aceito = (
        work_ids_com_author_ids - works_ligados_a_author_ids_aceitos
    )

    works_com_author_ids_nao_validados_periodo_instituicao = (
        work_ids_com_author_ids - works_validados_periodo_instituicao
    )

    author_ids_openalex_nao_vinculados_a_professores_aceitos = (
        author_ids_openalex - author_ids_aceitos
    )

    print("\n" + "=" * 100)
    print("RELATÓRIO DETALHADO | RODADA 1 PROFESSORES x OPENALEX")
    print("=" * 100)

    print("\n[1] BASE DE PROFESSORES")
    print("-" * 100)
    print(f"Professores-vínculos totais: {total_vinculos_professores}")
    print(f"Pessoas únicas na base de professores: {total_pessoas_professores}")
    print(f"Professores-vínculos elegíveis na rodada 1: {total_vinculos_elegiveis}")
    print(f"Pessoas únicas elegíveis na rodada 1: {total_pessoas_elegiveis}")

    print("\n[2] NOMES REPETIDOS / HOMÔNIMOS NO SIAPE")
    print("-" * 100)
    print(f"Nomes repetidos envolvendo pessoas diferentes: {total_nomes_repetidos}")
    print(f"Pessoas envolvidas em nomes repetidos: {total_pessoas_nome_repetido}")
    print(f"Vínculos envolvidos em nomes repetidos: {total_vinculos_nome_repetido}")
    print(
        "Nomes repetidos com ocorrência em mais de uma sigla de universidade: "
        f"{total_nomes_repetidos_com_mais_de_uma_instituicao}"
    )
    print(
        "Observação: a rodada 1 atual NÃO tenta resolver esses casos por instituição; "
        "ela os deixa para etapa posterior."
    )

    print("\n[3] MATCH PROFESSOR → OPENALEX")
    print("-" * 100)
    print(f"Professores-vínculos com algum Author ID candidato: {total_vinculos_com_author_id}")
    print(f"Pessoas únicas com algum Author ID candidato: {total_pessoas_com_author_id}")
    print(f"Professores-vínculos aceitos conservadoramente: {total_vinculos_aceitos}")
    print(f"Pessoas únicas aceitas conservadoramente: {total_pessoas_aceitas}")
    print(f"Professores-vínculos pendentes de revisão: {total_vinculos_pendentes}")
    print(f"Pessoas únicas pendentes de revisão: {total_pessoas_pendentes}")

    print("\n[4] STATUS DE DECISÃO")
    print("-" * 100)
    print(df_resultado["status_decisao_rodada1"].value_counts(dropna=False))

    print("\n[5] STATUS DE PERÍODO / INSTITUIÇÃO")
    print("-" * 100)
    print(df_resultado["status_match_periodo_instituicao"].value_counts(dropna=False))

    print("\n[6] STATUS DE ORCID / AUTHOR ID")
    print("-" * 100)
    print(df_resultado["status_orcid_openalex"].value_counts(dropna=False))

    print("\n[7] TRABALHOS OPENALEX")
    print("-" * 100)
    print(
        "Trabalhos com todos os Author IDs disponíveis: "
        f"{resumo_works['total_works_com_author_ids']}"
    )
    print(
        "Trabalhos com algum Author ID ausente: "
        f"{resumo_works['total_works_sem_author_ids']}"
    )
    print(
        "Trabalhos encontrados por nome de professor, ainda como candidatos: "
        f"{len(works_candidatos_por_nome)}"
    )
    print(
        "Trabalhos candidatos com período compatível: "
        f"{len(works_candidatos_com_periodo)}"
    )
    print(
        "Trabalhos ligados a Author IDs aceitos conservadoramente: "
        f"{len(works_ligados_a_author_ids_aceitos)}"
    )
    print(
        "Trabalhos validados com período + instituição compatíveis: "
        f"{len(works_validados_periodo_instituicao)}"
    )

    print("\n[8] O QUE AINDA FALTA VINCULAR")
    print("-" * 100)
    print(
        "Trabalhos com todos os Author IDs que ainda NÃO estão ligados "
        "a Author IDs aceitos: "
        f"{len(works_com_author_ids_nao_ligados_a_author_aceito)}"
    )
    print(
        "Trabalhos com todos os Author IDs que ainda NÃO foram validados "
        "com período + instituição: "
        f"{len(works_com_author_ids_nao_validados_periodo_instituicao)}"
    )
    print(f"Author IDs únicos nos works completos: {len(author_ids_openalex)}")
    print(f"Author IDs candidatos encontrados por nome: {len(author_ids_candidatos)}")
    print(f"Author IDs aceitos como professores: {len(author_ids_aceitos)}")
    print(
        "Author IDs dos works completos ainda não vinculados a professores aceitos: "
        f"{len(author_ids_openalex_nao_vinculados_a_professores_aceitos)}"
    )

    print("\n[9] LEITURA METODOLÓGICA")
    print("-" * 100)
    print(
        "A rodada atual é conservadora, mas não prova identidade civil absoluta. "
        "Ela reduz o risco usando nome completo, Author ID, ORCID quando necessário, "
        "período e instituição alinhada."
    )
    print(
        "Ainda pode existir falso positivo se aluno/pesquisador homônimo tiver "
        "mesmo nome, mesma instituição e publicação no mesmo período."
    )
    print(
        "Os casos de nomes repetidos no SIAPE ainda não são resolvidos pela rodada atual. "
        "Eles devem entrar em uma rodada posterior com instituição, período, ORCID, "
        "Lattes ou validação manual."
    )

    print("=" * 100)


def executar_match_professores_openalex_rodada1():
    """
    Rodada 1 conservadora:

    - usa apenas professores cujo nome normalizado aponta para uma única pessoa
      na base SIAPE consolidada;
    - busca o nome completo do professor na lista Author dos works;
    - recupera Author ID, ORCID e Work ID por posição do autor;
    - só usa instituição como evidência quando Author, Author IDs, Institution
      e Institution IDs têm o mesmo tamanho.
    """

    garantir_pastas()

    print("\nCarregando professores por períodos ativos...")
    df_professores = carregar_professores_periodos()
    salvar_nomes_nao_elegiveis(df_professores)

    df_elegiveis = df_professores[
        df_professores["elegivel_rodada1_nome_unico_siape"]
    ].copy()

    nomes_elegiveis = set(df_elegiveis["nome_normalizado_match"])

    print("\nResumo de elegibilidade SIAPE para a rodada 1:")
    print(f"Professores-vínculos totais: {len(df_professores)}")
    print(f"Professores-vínculos elegíveis: {len(df_elegiveis)}")
    print(f"Nomes elegíveis únicos: {len(nomes_elegiveis)}")
    print(
        "Nomes/vínculos não elegíveis salvos em: "
        f"{OPENALEX_MATCH_NOMES_NAO_ELEGIVEIS_PATH}"
    )

    print("\nExtraindo ocorrências dos professores na base OpenAlex...")
    df_ocorrencias = extrair_ocorrencias_openalex(nomes_elegiveis)

    df_ocorrencias.to_csv(
        OPENALEX_MATCH_OCORRENCIAS_PATH,
        sep=CSV_SEP_PROFESSORES,
        index=False,
        encoding=CSV_ENCODING,
        lineterminator="\n",
    )

    print("\nConsolidando resultado por professor-vínculo...")
    df_resultado = montar_resultados_professores(
        df_elegiveis,
        df_ocorrencias,
    )

    # Arquivo completo, mantido apenas como auditoria
    df_resultado.to_csv(
        OPENALEX_MATCH_TODOS_ELEGIVEIS_PATH,
        sep=CSV_SEP_PROFESSORES,
        index=False,
        encoding=CSV_ENCODING,
        lineterminator="\n",
    )

    # Candidatos com algum Author ID
    df_com_author_id_full = df_resultado[
        df_resultado["qtd_author_ids_openalex"].fillna(0).astype(int) > 0
    ].copy()

    # Matches aceitos pela regra conservadora
    df_aceitos_full = df_resultado[
        df_resultado["aceito_rodada1_conservadora"] == True
    ].copy()

    # Casos que ainda precisam de revisão
    df_pendentes_full = df_resultado[
        df_resultado["aceito_rodada1_conservadora"] != True
    ].copy()


    # Versões finais enxutas para a pasta de professores
    df_com_author_id = selecionar_colunas_professores_final(
        df_com_author_id_full
    )

    df_aceitos = selecionar_colunas_professores_final(
        df_aceitos_full
    )

    df_pendentes = selecionar_colunas_professores_final(
        df_pendentes_full
    )


    df_com_author_id.to_csv(
        OPENALEX_MATCH_COM_AUTHOR_ID_PATH,
        sep=CSV_SEP_PROFESSORES,
        index=False,
        encoding=CSV_ENCODING,
        lineterminator="\n",
    )

    df_aceitos.to_csv(
        OPENALEX_MATCH_ACEITOS_CONSERVADOR_PATH,
        sep=CSV_SEP_PROFESSORES,
        index=False,
        encoding=CSV_ENCODING,
        lineterminator="\n",
    )

    df_pendentes.to_csv(
        OPENALEX_MATCH_PENDENTES_REVISAO_PATH,
        sep=CSV_SEP_PROFESSORES,
        index=False,
        encoding=CSV_ENCODING,
        lineterminator="\n",
    )

    print("\n" + "=" * 80)
    print("RODADA 1 | PROFESSORES x OPENALEX")
    print("=" * 80)
    print(f"Professores-vínculos elegíveis processados: {len(df_resultado)}")
    print(f"Professores-vínculos com Author ID: {len(df_com_author_id_full)}")
    print(f"Ocorrências professor-work encontradas: {len(df_ocorrencias)}")
    print("-" * 80)
    print("Status de match:")
    print(df_resultado["status_match_rodada1"].value_counts(dropna=False))
    print("-" * 80)
    print(f"Resultado completo dos elegíveis: {OPENALEX_MATCH_TODOS_ELEGIVEIS_PATH}")
    print(f"Resultado apenas com Author ID: {OPENALEX_MATCH_COM_AUTHOR_ID_PATH}")
    print(f"Ocorrências detalhadas: {OPENALEX_MATCH_OCORRENCIAS_PATH}")
    print(f"Diagnóstico de não elegíveis: {OPENALEX_MATCH_NOMES_NAO_ELEGIVEIS_PATH}")
    print(f"Matches aceitos conservadoramente: {len(df_aceitos_full)}")
    print(f"Matches pendentes de revisão: {len(df_pendentes_full)}")
    print(f"Arquivo de aceitos conservadores: {OPENALEX_MATCH_ACEITOS_CONSERVADOR_PATH}")
    print(f"Arquivo de pendentes/revisão: {OPENALEX_MATCH_PENDENTES_REVISAO_PATH}")
    print("=" * 80)

    imprimir_relatorio_detalhado_rodada1(
        df_professores=df_professores,
        df_elegiveis=df_elegiveis,
        df_resultado=df_resultado,
        df_ocorrencias=df_ocorrencias,
        df_com_author_id_full=df_com_author_id_full,
        df_aceitos_full=df_aceitos_full,
        df_pendentes_full=df_pendentes_full,
    )

    return df_resultado