from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any


COLUNAS_OBRIGATORIAS = frozenset(
    {
        "TITLE",
        "AUTHOR",
        "AUTHOR_IDS",
        "INSTITUTION",
        "INSTITUTION_IDS",
        "DATE",
        "YEAR",
        "WORK_ID",
        "TYPE",
    }
)


COLUNAS_RECOMENDADAS = frozenset(
    {
        "ORCID",
        "CORRESPONDING_AUTHOR",
        "CORRESPONDING_INSTITUTION",
        "INSTITUTIONS_COUNT",
        "ROR_ID",
        "COUNTRY",
        "CONTINENT",
        "LANGUAGE",
        "DOI",
        "OPEN_ACCESS",
        "OPEN_ACCESS_STATUS",
        "PDF_LINKED",
        "CITATION_COUNT",
        "REFERENCE_COUNT",
        "FWCI",
        "SOURCE",
        "SOURCE_IDS",
        "DOMAIN",
        "DOMAIN_IDS",
        "FIELD",
        "FIELD_IDS",
        "SUBFIELD",
        "SUBFIELD_IDS",
        "TOPIC",
        "TOPIC_IDS",
        "KEYWORD",
        "KEYWORD_IDS",
    }
)


def transformar_trabalho(
    linha: dict[str, str],
) -> dict[str, Any]:
    nomes_autores = _dividir_pipe(
        _valor(
            linha,
            "AUTHOR",
            "AUTHORS",
        )
    )

    ids_autores = _dividir_pipe(
        _valor(
            linha,
            "AUTHOR_IDS",
            "AUTHORS_IDS",
            "AUTHOR_ID",
        )
    )

    orcids = _dividir_pipe(
        _valor(
            linha,
            "ORCID",
        )
    )

    ids_correspondentes = set(
        _normalizar_lista_ids(
            _dividir_pipe(
                _valor(
                    linha,
                    "CORRESPONDING_AUTHOR",
                )
            ),
            "A",
        )
    )

    ids_instituicoes_correspondentes = (
        _normalizar_lista_ids(
            _dividir_pipe(
                _valor(
                    linha,
                    "CORRESPONDING_INSTITUTION",
                )
            ),
            "I",
        )
    )

    autorias = _alinhar_autorias(
        nomes=nomes_autores,
        ids=ids_autores,
        orcids=orcids,
        correspondentes=ids_correspondentes,
    )

    nomes_instituicoes = _dividir_pipe(
        _valor(
            linha,
            "INSTITUTION",
            "INSTITUTIONS",
        )
    )

    ids_instituicoes = _dividir_pipe(
        _valor(
            linha,
            "INSTITUTION_IDS",
            "INSTITUTIONS_IDS",
            "INSTITUTION_ID",
        )
    )

    instituicoes = _alinhar_instituicoes(
        nomes=nomes_instituicoes,
        ids=ids_instituicoes,
    )

    data_publicacao = _data_ou_none(
        _valor(
            linha,
            "DATE",
            "PUBLICATION_DATE",
        )
    )

    ano_publicacao = _ano_ou_none(
        _valor(
            linha,
            "YEAR",
            "PUBLICATION_YEAR",
        ),
        data_publicacao,
    )

    quantidade_autores_declarada = (
        _inteiro_ou_none(
            _valor(
                linha,
                "AUTHORS_COUNT",
            )
        )
    )

    quantidade_instituicoes_declarada = (
        _inteiro_ou_none(
            _valor(
                linha,
                "INSTITUTIONS_COUNT",
            )
        )
    )

    ids_autores_exportados = {
        autoria["openalex_author_id"]
        for autoria in autorias
        if autoria["openalex_author_id"]
    }

    ids_instituicoes_exportadas = {
        instituicao[
            "openalex_institution_id"
        ]
        for instituicao in instituicoes
        if instituicao[
            "openalex_institution_id"
        ]
    }

    correspondentes_nao_exportados = sorted(
        ids_correspondentes
        - ids_autores_exportados
    )

    instituicoes_correspondentes_nao_exportadas = (
        sorted(
            set(
                ids_instituicoes_correspondentes
            )
            - ids_instituicoes_exportadas
        )
    )

    autor_id_alinhado = (
        not ids_autores
        or len(nomes_autores)
        == len(ids_autores)
    )

    autor_orcid_alinhado = (
        not orcids
        or len(nomes_autores)
        == len(orcids)
    )

    instituicao_id_alinhado = (
        not ids_instituicoes
        or len(nomes_instituicoes)
        == len(ids_instituicoes)
    )

    autorias_truncadas = (
        (
            quantidade_autores_declarada
            is not None
            and quantidade_autores_declarada
            > len(autorias)
        )
        or len(autorias) >= 100
        or bool(
            correspondentes_nao_exportados
        )
    )

    instituicoes_truncadas = (
        (
            quantidade_instituicoes_declarada
            is not None
            and quantidade_instituicoes_declarada
            > len(instituicoes)
        )
        or bool(
            instituicoes_correspondentes_nao_exportadas
        )
    )

    return {
        "openalex_work_id": (
            _normalizar_openalex_id(
                _valor(
                    linha,
                    "WORK_ID",
                    "OPENALEX_WORK_ID",
                ),
                "W",
            )
        ),

        "titulo": _texto_ou_none(
            _valor(
                linha,
                "TITLE",
                "WORK_TITLE",
            )
        ),

        "data_publicacao": (
            data_publicacao
        ),

        "ano_publicacao": (
            ano_publicacao
        ),

        "tipo": _minusculo_ou_none(
            _valor(
                linha,
                "TYPE",
            )
        ),

        "doi": _normalizar_doi(
            _valor(
                linha,
                "DOI",
            )
        ),

        "idioma": _minusculo_ou_none(
            _valor(
                linha,
                "LANGUAGE",
            )
        ),

        "autorias": autorias,

        "instituicoes_do_trabalho": (
            instituicoes
        ),

        "openalex_ids_autores_correspondentes": (
            sorted(
                ids_correspondentes
            )
        ),

        "openalex_ids_instituicoes_correspondentes": (
            ids_instituicoes_correspondentes
        ),

        "paises_observados": _unicos(
            _dividir_pipe(
                _valor(
                    linha,
                    "COUNTRY",
                )
            )
        ),

        "continentes_observados": _unicos(
            _dividir_pipe(
                _valor(
                    linha,
                    "CONTINENT",
                )
            )
        ),

        "ror_ids_observados": (
            _normalizar_rors(
                _dividir_pipe(
                    _valor(
                        linha,
                        "ROR_ID",
                    )
                )
            )
        ),

        "fontes": _alinhar_entidades(
            nomes=_dividir_pipe(
                _valor(
                    linha,
                    "SOURCE",
                )
            ),
            ids=_dividir_pipe(
                _valor(
                    linha,
                    "SOURCE_IDS",
                )
            ),
            prefixo="S",
        ),

        "classificacao": {
            "dominios": (
                _alinhar_entidades(
                    nomes=_dividir_pipe(
                        _valor(
                            linha,
                            "DOMAIN",
                        )
                    ),
                    ids=_dividir_pipe(
                        _valor(
                            linha,
                            "DOMAIN_IDS",
                        )
                    ),
                )
            ),

            "campos": (
                _alinhar_entidades(
                    nomes=_dividir_pipe(
                        _valor(
                            linha,
                            "FIELD",
                        )
                    ),
                    ids=_dividir_pipe(
                        _valor(
                            linha,
                            "FIELD_IDS",
                        )
                    ),
                )
            ),

            "subcampos": (
                _alinhar_entidades(
                    nomes=_dividir_pipe(
                        _valor(
                            linha,
                            "SUBFIELD",
                        )
                    ),
                    ids=_dividir_pipe(
                        _valor(
                            linha,
                            "SUBFIELD_IDS",
                        )
                    ),
                )
            ),

            "topicos": (
                _alinhar_entidades(
                    nomes=_dividir_pipe(
                        _valor(
                            linha,
                            "TOPIC",
                        )
                    ),
                    ids=_dividir_pipe(
                        _valor(
                            linha,
                            "TOPIC_IDS",
                        )
                    ),
                    prefixo="T",
                )
            ),

            "palavras_chave": (
                _alinhar_entidades(
                    nomes=_dividir_pipe(
                        _valor(
                            linha,
                            "KEYWORD",
                        )
                    ),
                    ids=_dividir_pipe(
                        _valor(
                            linha,
                            "KEYWORD_IDS",
                        )
                    ),
                    prefixo="K",
                )
            ),
        },

        "acesso_aberto": {
            "e_acesso_aberto": (
                _booleano_acesso_aberto(
                    _valor(
                        linha,
                        "OPEN_ACCESS",
                    )
                )
            ),

            "status": (
                _minusculo_ou_none(
                    _valor(
                        linha,
                        "OPEN_ACCESS_STATUS",
                    )
                )
            ),

            "pdf_vinculado": (
                _booleano_pdf(
                    _valor(
                        linha,
                        "PDF_LINKED",
                    )
                )
            ),
        },

        "metricas": {
            "quantidade_citacoes": (
                _inteiro_ou_none(
                    _valor(
                        linha,
                        "CITATION_COUNT",
                    )
                )
            ),

            "quantidade_referencias": (
                _inteiro_ou_none(
                    _valor(
                        linha,
                        "REFERENCE_COUNT",
                    )
                )
            ),

            "fwci": _float_ou_none(
                _valor(
                    linha,
                    "FWCI",
                )
            ),
        },

        "integridade_exportacao": {
            "quantidade_autores_declarada": (
                quantidade_autores_declarada
            ),

            "quantidade_autorias_exportadas": (
                len(autorias)
            ),

            "quantidade_instituicoes_declarada": (
                quantidade_instituicoes_declarada
            ),

            "quantidade_instituicoes_exportadas": (
                len(instituicoes)
            ),

            "lista_autor_id_alinhada": (
                autor_id_alinhado
            ),

            "lista_autor_orcid_alinhada": (
                autor_orcid_alinhado
            ),

            "lista_instituicao_id_alinhada": (
                instituicao_id_alinhado
            ),

            "autorias_possivelmente_truncadas": (
                autorias_truncadas
            ),

            "instituicoes_possivelmente_truncadas": (
                instituicoes_truncadas
            ),

            "autores_correspondentes_nao_exportados": (
                correspondentes_nao_exportados
            ),

            "instituicoes_correspondentes_nao_exportadas": (
                instituicoes_correspondentes_nao_exportadas
            ),

            "vinculo_autor_instituicao_disponivel": (
                False
            ),

            "observacao": (
                "O CSV traz listas globais de "
                "autores e instituições, mas não "
                "informa qual instituição pertence "
                "a cada autor."
            ),
        },
    }


def atualizar_estatisticas(
    estatisticas: Counter,
    registro: dict[str, Any],
) -> None:
    estatisticas["trabalhos"] += 1

    tipo = (
        registro.get("tipo")
        or "nao_informado"
    )

    estatisticas[
        f"tipo::{tipo}"
    ] += 1

    if registro.get(
        "data_publicacao"
    ):
        estatisticas["com_data"] += 1
    else:
        estatisticas["sem_data"] += 1

    if registro.get("doi"):
        estatisticas["com_doi"] += 1
    else:
        estatisticas["sem_doi"] += 1

    autorias = registro[
        "autorias"
    ]

    sem_id = sum(
        not autoria[
            "openalex_author_id"
        ]
        for autoria in autorias
    )

    estatisticas["autorias"] += (
        len(autorias)
    )

    estatisticas[
        "autorias_sem_id"
    ] += sem_id

    estatisticas[
        "autorias_com_orcid"
    ] += sum(
        bool(
            autoria["orcid"]
        )
        for autoria in autorias
    )

    if not autorias:
        estatisticas[
            "trabalhos_sem_autores"
        ] += 1

    elif sem_id == 0:
        estatisticas[
            "trabalhos_ids_completos"
        ] += 1

    elif sem_id == len(autorias):
        estatisticas[
            "trabalhos_sem_ids"
        ] += 1

    else:
        estatisticas[
            "trabalhos_ids_parciais"
        ] += 1

    integridade = registro[
        "integridade_exportacao"
    ]

    if integridade[
        "autorias_possivelmente_truncadas"
    ]:
        estatisticas[
            "autorias_truncadas"
        ] += 1

    if integridade[
        "instituicoes_possivelmente_truncadas"
    ]:
        estatisticas[
            "instituicoes_truncadas"
        ] += 1

    if not integridade[
        "lista_autor_id_alinhada"
    ]:
        estatisticas[
            "autor_id_desalinhado"
        ] += 1

    if not integridade[
        "lista_autor_orcid_alinhada"
    ]:
        estatisticas[
            "autor_orcid_desalinhado"
        ] += 1

    if not integridade[
        "lista_instituicao_id_alinhada"
    ]:
        estatisticas[
            "instituicao_id_desalinhado"
        ] += 1


def finalizar_estatisticas(
    estatisticas: Counter,
) -> dict[str, Any]:
    tipos = {
        chave.split("::", 1)[1]: valor
        for chave, valor in sorted(
            estatisticas.items()
        )
        if chave.startswith(
            "tipo::"
        )
    }

    return {
        "trabalhos": (
            estatisticas["trabalhos"]
        ),

        "tipos_trabalho": tipos,

        "trabalhos_com_data_publicacao": (
            estatisticas["com_data"]
        ),

        "trabalhos_sem_data_publicacao": (
            estatisticas["sem_data"]
        ),

        "trabalhos_com_doi": (
            estatisticas["com_doi"]
        ),

        "trabalhos_sem_doi": (
            estatisticas["sem_doi"]
        ),

        "quantidade_autorias": (
            estatisticas["autorias"]
        ),

        "autorias_com_orcid": (
            estatisticas[
                "autorias_com_orcid"
            ]
        ),

        "autorias_sem_openalex_id": (
            estatisticas[
                "autorias_sem_id"
            ]
        ),

        "trabalhos_com_ids_autores_completos": (
            estatisticas[
                "trabalhos_ids_completos"
            ]
        ),

        "trabalhos_com_ids_autores_parciais": (
            estatisticas[
                "trabalhos_ids_parciais"
            ]
        ),

        "trabalhos_sem_nenhum_id_autor": (
            estatisticas[
                "trabalhos_sem_ids"
            ]
        ),

        "trabalhos_sem_autores": (
            estatisticas[
                "trabalhos_sem_autores"
            ]
        ),

        "trabalhos_com_autorias_possivelmente_truncadas": (
            estatisticas[
                "autorias_truncadas"
            ]
        ),

        "trabalhos_com_instituicoes_possivelmente_truncadas": (
            estatisticas[
                "instituicoes_truncadas"
            ]
        ),

        "trabalhos_com_desalinhamento_autor_id": (
            estatisticas[
                "autor_id_desalinhado"
            ]
        ),

        "trabalhos_com_desalinhamento_autor_orcid": (
            estatisticas[
                "autor_orcid_desalinhado"
            ]
        ),

        "trabalhos_com_desalinhamento_instituicao_id": (
            estatisticas[
                "instituicao_id_desalinhado"
            ]
        ),

        "vinculo_autor_instituicao_preservado_no_csv": (
            False
        ),
    }


def pontuar_registro(
    registro: dict[str, Any],
) -> int:
    autorias = registro[
        "autorias"
    ]

    instituicoes = registro[
        "instituicoes_do_trabalho"
    ]

    integridade = registro[
        "integridade_exportacao"
    ]

    autores_com_id = sum(
        bool(
            autoria[
                "openalex_author_id"
            ]
        )
        for autoria in autorias
    )

    autores_com_orcid = sum(
        bool(
            autoria["orcid"]
        )
        for autoria in autorias
    )

    instituicoes_com_id = sum(
        bool(
            instituicao[
                "openalex_institution_id"
            ]
        )
        for instituicao in instituicoes
    )

    return (
        autores_com_id * 1000
        + autores_com_orcid * 100
        + instituicoes_com_id * 10
        + len(autorias)
        + len(instituicoes)
        + int(
            bool(
                registro.get(
                    "data_publicacao"
                )
            )
        )
        + int(
            bool(
                registro.get("doi")
            )
        )
        - int(
            integridade[
                "autorias_possivelmente_truncadas"
            ]
        )
        - int(
            integridade[
                "instituicoes_possivelmente_truncadas"
            ]
        )
    )


def _alinhar_autorias(
    *,
    nomes: list[str],
    ids: list[str],
    orcids: list[str],
    correspondentes: set[str],
) -> list[dict[str, Any]]:
    resultado = []

    quantidade = max(
        len(nomes),
        len(ids),
        len(orcids),
    )

    for indice in range(
        quantidade
    ):
        nome = _item(
            nomes,
            indice,
        )

        autor_id = (
            _normalizar_openalex_id(
                _item(
                    ids,
                    indice,
                ),
                "A",
            )
        )

        orcid = _normalizar_orcid(
            _item(
                orcids,
                indice,
            )
        )

        if (
            not nome
            and not autor_id
            and not orcid
        ):
            continue

        resultado.append(
            {
                "ordem": indice + 1,

                "nome": (
                    _texto_ou_none(
                        nome
                    )
                ),

                "nome_normalizado": (
                    _normalizar_nome(
                        nome
                    )
                    or None
                ),

                "openalex_author_id": (
                    autor_id
                ),

                "orcid": orcid,

                "autor_correspondente": (
                    bool(
                        autor_id
                        and autor_id
                        in correspondentes
                    )
                ),
            }
        )

    return resultado


def _alinhar_instituicoes(
    *,
    nomes: list[str],
    ids: list[str],
) -> list[dict[str, Any]]:
    resultado = []

    quantidade = max(
        len(nomes),
        len(ids),
    )

    for indice in range(
        quantidade
    ):
        nome = _item(
            nomes,
            indice,
        )

        instituicao_id = (
            _normalizar_openalex_id(
                _item(
                    ids,
                    indice,
                ),
                "I",
            )
        )

        if (
            not nome
            and not instituicao_id
        ):
            continue

        resultado.append(
            {
                "ordem": indice + 1,

                "nome": (
                    _texto_ou_none(
                        nome
                    )
                ),

                "openalex_institution_id": (
                    instituicao_id
                ),
            }
        )

    return resultado


def _alinhar_entidades(
    *,
    nomes: list[str],
    ids: list[str],
    prefixo: str | None = None,
) -> dict[str, Any]:
    itens = []

    quantidade = max(
        len(nomes),
        len(ids),
    )

    for indice in range(
        quantidade
    ):
        nome = _texto_ou_none(
            _item(
                nomes,
                indice,
            )
        )

        id_bruto = _item(
            ids,
            indice,
        )

        if prefixo:
            identificador = (
                _normalizar_openalex_id(
                    id_bruto,
                    prefixo,
                )
            )
        else:
            identificador = (
                _texto_ou_none(
                    id_bruto
                )
            )

        if (
            nome
            or identificador
        ):
            itens.append(
                {
                    "nome": nome,
                    "openalex_id": (
                        identificador
                    ),
                }
            )

    return {
        "itens": itens,

        "listas_alinhadas": (
            not ids
            or len(nomes) == len(ids)
        ),
    }


def _valor(
    linha: dict[str, str],
    *nomes: str,
) -> str:
    for nome in nomes:
        valor = linha.get(
            nome,
            "",
        )

        if valor:
            return valor

    return ""


def _dividir_pipe(
    valor: Any,
) -> list[str]:
    texto = str(
        valor or ""
    )

    if not texto:
        return []

    return [
        _limpar_texto(
            item
        )
        for item in texto.split("|")
    ]


def _item(
    valores: list[str],
    indice: int,
) -> str:
    if indice >= len(valores):
        return ""

    return valores[indice]


def _limpar_texto(
    valor: Any,
) -> str:
    texto = re.sub(
        r"[\x00-\x1f\x7f]+",
        " ",
        str(
            valor or ""
        ),
    )

    return re.sub(
        r"\s+",
        " ",
        texto,
    ).strip()


def _texto_ou_none(
    valor: Any,
) -> str | None:
    texto = _limpar_texto(
        valor
    )

    return texto or None


def _minusculo_ou_none(
    valor: Any,
) -> str | None:
    texto = _limpar_texto(
        valor
    ).lower()

    return texto or None


def _normalizar_nome(
    valor: Any,
) -> str:
    texto = unicodedata.normalize(
        "NFKD",
        _limpar_texto(
            valor
        ),
    )

    texto = "".join(
        caractere
        for caractere in texto
        if not unicodedata.combining(
            caractere
        )
    )

    texto = texto.upper()

    texto = re.sub(
        r"[^A-Z0-9]+",
        " ",
        texto,
    )

    return re.sub(
        r"\s+",
        " ",
        texto,
    ).strip()


def _normalizar_openalex_id(
    valor: Any,
    prefixo: str,
) -> str | None:
    texto = (
        _limpar_texto(
            valor
        )
        .rstrip("/")
        .split("/")[-1]
        .upper()
    )

    if re.fullmatch(
        rf"{re.escape(prefixo)}\d+",
        texto,
    ):
        return texto

    return None


def _normalizar_lista_ids(
    valores: list[str],
    prefixo: str,
) -> list[str]:
    resultado = []

    for valor in valores:
        identificador = (
            _normalizar_openalex_id(
                valor,
                prefixo,
            )
        )

        if (
            identificador
            and identificador
            not in resultado
        ):
            resultado.append(
                identificador
            )

    return resultado


def _normalizar_orcid(
    valor: Any,
) -> str | None:
    achado = re.search(
        r"\d{4}-\d{4}-\d{4}-[\dXx]{4}",
        _limpar_texto(
            valor
        ),
    )

    if not achado:
        return None

    return (
        achado.group(0).upper()
    )


def _normalizar_doi(
    valor: Any,
) -> str | None:
    texto = re.sub(
        (
            r"^(?:https?://"
            r"(?:dx\.)?doi\.org/"
            r"|doi:\s*)"
        ),
        "",
        _limpar_texto(
            valor
        ),
        flags=re.IGNORECASE,
    )

    texto = texto.strip().lower()

    return texto or None


def _normalizar_rors(
    valores: list[str],
) -> list[str]:
    normalizados = []

    for valor in valores:
        texto = _limpar_texto(
            valor
        )

        if not texto:
            continue

        texto = (
            texto.rstrip("/")
            .split("/")[-1]
            .lower()
        )

        normalizados.append(
            texto
        )

    return _unicos(
        normalizados
    )


def _data_ou_none(
    valor: Any,
) -> str | None:
    texto = _limpar_texto(
        valor
    )

    if re.fullmatch(
        r"\d{4}-\d{2}-\d{2}",
        texto,
    ):
        return texto

    if re.fullmatch(
        r"\d{4}-\d{2}",
        texto,
    ):
        return texto + "-01"

    return None


def _ano_ou_none(
    valor: Any,
    data_publicacao: str | None,
) -> int | None:
    texto = _limpar_texto(
        valor
    )

    if re.fullmatch(
        r"\d{4}",
        texto,
    ):
        return int(texto)

    if data_publicacao:
        return int(
            data_publicacao[:4]
        )

    return None


def _inteiro_ou_none(
    valor: Any,
) -> int | None:
    texto = (
        _limpar_texto(
            valor
        )
        .replace(",", "")
    )

    if not texto:
        return None

    try:
        return int(texto)

    except ValueError:
        return None


def _float_ou_none(
    valor: Any,
) -> float | None:
    texto = (
        _limpar_texto(
            valor
        )
        .replace(",", ".")
    )

    if not texto:
        return None

    try:
        return float(texto)

    except ValueError:
        return None


def _booleano_acesso_aberto(
    valor: Any,
) -> bool | None:
    texto = _limpar_texto(
        valor
    ).upper()

    if texto == "OPEN ACCESS":
        return True

    if texto == "NOT OPEN ACCESS":
        return False

    return None


def _booleano_pdf(
    valor: Any,
) -> bool | None:
    texto = _limpar_texto(
        valor
    ).lower()

    if texto == "linked to a pdf":
        return True

    if texto == "not linked to a pdf":
        return False

    return None


def _unicos(
    valores: list[str],
) -> list[str]:
    resultado = []

    for valor in valores:
        texto = _limpar_texto(
            valor
        )

        if (
            texto
            and texto not in resultado
        ):
            resultado.append(
                texto
            )

    return resultado

