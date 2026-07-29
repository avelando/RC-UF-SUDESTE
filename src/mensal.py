from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterator

from .configuracao import (
    Configuracao,
    Universidade,
)
from .download import (
    baixar_competencia,
    extrair_arquivos_necessarios,
    limpar_temporarios_competencia,
)
from .util import (
    EscritorJsonlParticionado,
    REGIOES_SLUG,
    anexar_jsonl,
    hash_estavel,
    limpar_valor,
    normalizar_cabecalho,
    normalizar_codigo_orgao,
    normalizar_data,
    normalizar_id_servidor,
    normalizar_texto,
    normalizar_uf,
    numero_brasileiro,
    salvar_json_atomico,
    valor_primeiro,
)


CAMPOS_IDENTIDADE = {
    "ID_SERVIDOR_PORTAL",
    "NOME",
    "CPF",
    "MATRICULA",
    "MATRÍCULA",
}

CAMPOS_REPETIDOS = {
    "DESCRICAO_CARGO",
    "UF_EXERCICIO",
}

CAMPOS_DATA = {
    "DATA_INICIO_AFASTAMENTO",
    "DATA_TERMINO_AFASTAMENTO",
    "DATA_INGRESSO_CARGOFUNCAO",
    "DATA_NOMEACAO_CARGOFUNCAO",
    "DATA_INGRESSO_ORGAO",
    "DATA_DIPLOMA_INGRESSO_SERVPUBLICO",
    "DATA_DIPLOMA_INGRESSO_SERVICOPUBLICO",
}


def processar_competencia(
    config: Configuracao,
    ano: int,
    mes: int,
    *,
    forcar: bool = False,
    manter_temporarios: bool = False,
) -> dict[str, Any]:
    competencia = f"{ano:04d}-{mes:02d}"

    pasta_saida = (
        config.pasta_final
        / "mensal"
        / f"{ano:04d}"
        / f"{mes:02d}"
    )

    manifesto_path = (
        pasta_saida
        / "manifest.json"
    )

    caminho_geral = (
        pasta_saida
        / "geral.jsonl"
    )

    if manifesto_path.exists() and not forcar:
        try:
            manifesto = json.loads(
                manifesto_path.read_text(
                    encoding="utf-8"
                )
            )

        except (
            OSError,
            json.JSONDecodeError,
        ):
            manifesto = {}

        resultado_valido = (
            manifesto.get("status") == "concluida"
            and manifesto.get(
                "quantidade_registros_brasil",
                0,
            ) > 0
            and caminho_geral.exists()
            and caminho_geral.stat().st_size > 0
        )

        if resultado_valido:
            return manifesto

        print(
            f"A saída existente de {competencia} "
            "está vazia ou inválida e será refeita."
        )

        if pasta_saida.exists():
            shutil.rmtree(pasta_saida)

    elif forcar and pasta_saida.exists():
        shutil.rmtree(pasta_saida)

    pasta_saida.mkdir(
        parents=True,
        exist_ok=True,
    )

    try:
        zip_path = baixar_competencia(
            config,
            ano,
            mes,
            forcar=forcar,
        )

        arquivos = extrair_arquivos_necessarios(
            config,
            zip_path,
            ano,
            mes,
            forcar=forcar,
        )

        cadastro_path = arquivos["cadastro"]
        remuneracao_path = arquivos["remuneracao"]

        complementares_paths = arquivos.get(
            "complementares",
            [],
        )

        assert isinstance(
            cadastro_path,
            Path,
        )

        assert isinstance(
            complementares_paths,
            list,
        )

        pasta_trabalho = (
            config.pasta_trabalho
            / f"competencia={competencia}"
            / "processado"
        )

        pasta_trabalho.mkdir(
            parents=True,
            exist_ok=True,
        )

        filtrado_path = (
            pasta_trabalho
            / "professores_filtrados.jsonl"
        )

        remuneracao_path_real = (
            remuneracao_path
            if isinstance(remuneracao_path, Path)
            else None
        )

        ids_com_remuneracao: set[str] | None = None

        if config.exigir_remuneracao_na_competencia:
            ids_com_remuneracao = (
                _carregar_ids_com_remuneracao(
                    remuneracao_path_real,
                    competencia,
                )
            )

        primeira_etapa = _filtrar_cadastro(
            config=config,
            cadastro_path=cadastro_path,
            filtrado_path=filtrado_path,
            competencia=competencia,
            ids_com_remuneracao=ids_com_remuneracao,
        )

        quantidade_filtrada = primeira_etapa[
            "estatisticas"
        ]["registros_filtrados"]

        if (
            config.falhar_se_competencia_sem_resultados
            and quantidade_filtrada == 0
        ):
            raise RuntimeError(
                f"A competência {competencia} produziu "
                "zero professores. O resultado não será "
                "considerado concluído e os arquivos "
                "temporários não serão excluídos. "
                f"Estatísticas: "
                f"{primeira_etapa['estatisticas']}"
            )

        remuneracoes = _carregar_remuneracoes_alvo(
            remuneracao_path_real,
            primeira_etapa["ids_pessoa"],
        )

        dados_complementares = (
            _carregar_complementares_alvo(
                [
                    caminho
                    for caminho in complementares_paths
                    if isinstance(caminho, Path)
                ],
                primeira_etapa["ids_pessoa"],
            )
        )

        manifesto = _gerar_saidas_mensais(
            config=config,
            ano=ano,
            mes=mes,
            competencia=competencia,
            pasta_saida=pasta_saida,
            filtrado_path=filtrado_path,
            remuneracoes=remuneracoes,
            dados_complementares=(
                dados_complementares
            ),
            nomes_para_ids=(
                primeira_etapa["nomes_para_ids"]
            ),
            pessoa_para_universidades=(
                primeira_etapa[
                    "pessoa_para_universidades"
                ]
            ),
            cadastro_path=cadastro_path,
            remuneracao_path=remuneracao_path_real,
            complementares_paths=[
                caminho
                for caminho in complementares_paths
                if isinstance(caminho, Path)
            ],
            zip_path=zip_path,
            estatisticas_filtro=(
                primeira_etapa["estatisticas"]
            ),
        )

        if (
            manifesto.get(
                "quantidade_registros_brasil",
                0,
            ) <= 0
        ):
            raise RuntimeError(
                f"A competência {competencia} gerou "
                "um manifesto sem registros."
            )

        if (
            not caminho_geral.exists()
            or caminho_geral.stat().st_size == 0
        ):
            raise RuntimeError(
                f"O arquivo final nacional de "
                f"{competencia} não foi criado "
                "corretamente ou está vazio."
            )

        salvar_json_atomico(
            manifesto_path,
            manifesto,
        )

        anexar_jsonl(
            (
                config.pasta_controle
                / "competencias_processadas.jsonl"
            ),
            {
                "competencia": competencia,
                "status": "concluida",
                "quantidade_registros": (
                    manifesto[
                        "quantidade_registros_brasil"
                    ]
                ),
                "manifesto": str(
                    manifesto_path.relative_to(
                        config.raiz
                    )
                ),
                "temporarios_excluidos": bool(
                    (
                        config
                        .excluir_temporarios_apos_sucesso
                    )
                    and not manter_temporarios
                ),
            },
        )

        if (
            config.excluir_temporarios_apos_sucesso
            and not manter_temporarios
        ):
            limpar_temporarios_competencia(
                config,
                ano,
                mes,
            )

        return manifesto

    except Exception as erro:
        anexar_jsonl(
            (
                config.pasta_controle
                / "competencias_com_erro.jsonl"
            ),
            {
                "competencia": competencia,
                "status": "erro",
                "tipo_erro": type(erro).__name__,
                "mensagem": str(erro),
            },
        )

        raise


def _carregar_ids_com_remuneracao(
    remuneracao_path: Path | None,
    competencia: str,
) -> set[str]:
    """
    Retorna os IDs de servidores que possuem registro
    de remuneração na competência analisada.
    """
    if (
        remuneracao_path is None
        or not remuneracao_path.exists()
    ):
        raise FileNotFoundError(
            "O filtro exige remuneração na competência, "
            "mas o arquivo de remuneração não foi encontrado."
        )

    ano_esperado, mes_esperado = competencia.split("-")
    ids: set[str] = set()

    for row in iterar_csv_portal(
        remuneracao_path
    ):
        ano = valor_primeiro(
            row,
            "ANO",
        ).split(".")[0]

        mes = valor_primeiro(
            row,
            "MES",
        ).split(".")[0].zfill(2)

        if (
            ano != ano_esperado
            or mes != mes_esperado
        ):
            continue

        id_servidor = normalizar_id_servidor(
            valor_primeiro(
                row,
                "ID_SERVIDOR_PORTAL",
            )
        )

        if id_servidor:
            ids.add(id_servidor)

    if not ids:
        raise RuntimeError(
            f"Nenhum servidor com remuneração foi "
            f"encontrado em {competencia}."
        )

    return ids


def _filtrar_cadastro(
    config: Configuracao,
    cadastro_path: Path,
    filtrado_path: Path,
    competencia: str,
    ids_com_remuneracao: set[str] | None,
) -> dict[str, Any]:
    ids_pessoa: set[str] = set()

    nomes_para_ids: dict[
        str,
        set[str],
    ] = defaultdict(set)

    pessoa_para_universidades: dict[
        str,
        set[str],
    ] = defaultdict(set)

    deduplicacao: set[str] = set()

    estatisticas = {
        "linhas_lidas": 0,
        "fora_dos_cargos_alvo": 0,
        "registros_com_cargo_alvo": 0,
        "fora_das_situacoes_alvo": 0,
        "sem_remuneracao_na_competencia": 0,
        "fora_das_universidades_alvo": 0,
        "duplicidades_exatas_removidas": 0,
        "registros_filtrados": 0,
        "uf_nao_informada": 0,
    }

    ids_remuneracao = (
        ids_com_remuneracao
        if ids_com_remuneracao is not None
        else set()
    )

    temporario = filtrado_path.with_suffix(
        filtrado_path.suffix + ".part"
    )

    colunas_validadas = False

    colunas_obrigatorias = {
        "ID_SERVIDOR_PORTAL",
        "DESCRICAO_CARGO",
        "SITUACAO_VINCULO",
        "COD_ORG_EXERCICIO",
        "COD_ORG_LOTACAO",
    }

    with temporario.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as saida:
        for row in iterar_csv_portal(
            cadastro_path
        ):
            if not colunas_validadas:
                colunas_ausentes = (
                    colunas_obrigatorias
                    - set(row.keys())
                )

                if colunas_ausentes:
                    raise ValueError(
                        "O CSV de cadastro não possui "
                        "as colunas obrigatórias: "
                        + ", ".join(
                            sorted(colunas_ausentes)
                        )
                    )

                colunas_validadas = True

            estatisticas["linhas_lidas"] += 1

            cargo = valor_primeiro(
                row,
                "DESCRICAO_CARGO",
            )

            if (
                normalizar_texto(cargo)
                not in config.cargos_alvo
            ):
                estatisticas[
                    "fora_dos_cargos_alvo"
                ] += 1

                continue

            estatisticas[
                "registros_com_cargo_alvo"
            ] += 1

            situacao = valor_primeiro(
                row,
                "SITUACAO_VINCULO",
            )

            if (
                normalizar_texto(situacao)
                not in config.situacoes_vinculo_alvo
            ):
                estatisticas[
                    "fora_das_situacoes_alvo"
                ] += 1

                continue

            id_servidor = normalizar_id_servidor(
                valor_primeiro(
                    row,
                    "ID_SERVIDOR_PORTAL",
                )
            )

            if (
                config.exigir_remuneracao_na_competencia
                and id_servidor not in ids_remuneracao
            ):
                estatisticas[
                    "sem_remuneracao_na_competencia"
                ] += 1

                continue

            (
                universidade_vinculo,
                criterio,
            ) = _identificar_universidade(
                config,
                row,
            )

            if universidade_vinculo is None:
                estatisticas[
                    "fora_das_universidades_alvo"
                ] += 1

                continue

            universidade_exercicio = (
                _universidade_por_codigo(
                    config,
                    valor_primeiro(
                        row,
                        "COD_ORG_EXERCICIO",
                    ),
                )
            )

            registro = _montar_registro_base(
                row=row,
                competencia=competencia,
                universidade_vinculo=(
                    universidade_vinculo
                ),
                universidade_exercicio=(
                    universidade_exercicio
                ),
                criterio_universidade=criterio,
            )

            # Uma linha mensal por vínculo.
            chave_deduplicacao = hash_estavel(
                competencia,
                registro["id_vinculo"],
            )

            if chave_deduplicacao in deduplicacao:
                estatisticas[
                    "duplicidades_exatas_removidas"
                ] += 1

                continue

            deduplicacao.add(
                chave_deduplicacao
            )

            id_pessoa = registro["id_pessoa"]

            ids_pessoa.add(id_pessoa)

            nomes_para_ids[
                normalizar_texto(
                    registro["nome"]
                )
            ].add(id_pessoa)

            pessoa_para_universidades[
                id_pessoa
            ].add(
                universidade_vinculo
                .codigo_orgao_siape
            )

            if (
                registro["localizacao"][
                    "uf_exercicio"
                ]
                == "NAO_INFORMADA"
            ):
                estatisticas[
                    "uf_nao_informada"
                ] += 1

            saida.write(
                json.dumps(
                    registro,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )

            saida.write("\n")

            estatisticas[
                "registros_filtrados"
            ] += 1

    temporario.replace(
        filtrado_path
    )

    return {
        "ids_pessoa": ids_pessoa,
        "nomes_para_ids": nomes_para_ids,
        "pessoa_para_universidades": (
            pessoa_para_universidades
        ),
        "estatisticas": estatisticas,
    }


def _identificar_universidade(
    config: Configuracao,
    row: dict[str, Any],
) -> tuple[
    Universidade | None,
    str | None,
]:
    """
    Prioriza o órgão de exercício.

    Caso o órgão de exercício não seja uma universidade
    federal conhecida, utiliza o órgão de lotação.
    """
    universidade_exercicio = (
        _universidade_por_codigo(
            config,
            valor_primeiro(
                row,
                "COD_ORG_EXERCICIO",
            ),
        )
    )

    if universidade_exercicio:
        return (
            universidade_exercicio,
            "codigo_org_exercicio",
        )

    universidade_lotacao = (
        _universidade_por_codigo(
            config,
            valor_primeiro(
                row,
                "COD_ORG_LOTACAO",
            ),
        )
    )

    if universidade_lotacao:
        return (
            universidade_lotacao,
            "codigo_org_lotacao",
        )

    return None, None


def _universidade_por_codigo(
    config: Configuracao,
    codigo: str,
) -> Universidade | None:
    return (
        config
        .universidades_por_codigo
        .get(
            normalizar_codigo_orgao(
                codigo
            )
        )
    )


def _montar_registro_base(
    *,
    row: dict[str, Any],
    competencia: str,
    universidade_vinculo: Universidade,
    universidade_exercicio: (
        Universidade | None
    ),
    criterio_universidade: str | None,
) -> dict[str, Any]:
    id_servidor = normalizar_id_servidor(
        valor_primeiro(
            row,
            "ID_SERVIDOR_PORTAL",
        )
    )

    nome = valor_primeiro(
        row,
        "NOME",
    )

    cpf = valor_primeiro(
        row,
        "CPF",
    )

    matricula = valor_primeiro(
        row,
        "MATRICULA",
        "MATRÍCULA",
    )

    if id_servidor:
        id_pessoa = (
            f"portal:{id_servidor}"
        )
    else:
        id_pessoa = (
            f"anon:{hash_estavel(cpf, nome)}"
        )

    id_vinculo = hash_estavel(
        id_pessoa,
        matricula,
        universidade_vinculo.codigo_orgao_siape,
    )

    uf_exercicio = normalizar_uf(
        valor_primeiro(
            row,
            "UF_EXERCICIO",
            "UF EXERCICIO",
        )
    )

    uf_criterio = (
        "campo_uf_exercicio_portal"
    )

    uf_inferida = False

    if not uf_exercicio:
        if (
            len(
                universidade_vinculo
                .ufs_atuacao
            )
            == 1
        ):
            uf_exercicio = (
                universidade_vinculo
                .ufs_atuacao[0]
            )

            uf_criterio = (
                "inferida_unica_uf_atuacao_"
                "universidade"
            )

            uf_inferida = True

        else:
            uf_exercicio = (
                "NAO_INFORMADA"
            )

            uf_criterio = (
                "indisponivel_universidade_"
                "multiplas_ufs"
            )

    dados_funcionais: dict[
        str,
        Any,
    ] = {}

    for chave, valor in row.items():
        if (
            chave in CAMPOS_IDENTIDADE
            or chave in CAMPOS_REPETIDOS
        ):
            continue

        limpo = limpar_valor(valor)

        if chave in CAMPOS_DATA:
            limpo = normalizar_data(
                limpo
            )

        dados_funcionais[
            chave.lower()
        ] = limpo

    return {
        "schema": "professor_mensal_v2",

        "competencia": competencia,
        "ano": int(
            competencia[:4]
        ),
        "mes": int(
            competencia[5:7]
        ),

        "id_pessoa": id_pessoa,
        "id_servidor_portal": (
            id_servidor or None
        ),
        "id_vinculo": id_vinculo,

        "nome": nome or None,
        "cpf": cpf or None,
        "matricula": matricula or None,

        "cargo": (
            valor_primeiro(
                row,
                "DESCRICAO_CARGO",
            )
            or None
        ),

        "universidade_vinculo": (
            universidade_vinculo
            .como_dict()
        ),

        "criterio_identificacao_universidade": (
            criterio_universidade
        ),

        "universidade_exercicio": (
            universidade_exercicio
            .como_dict()
            if universidade_exercicio
            else None
        ),

        "localizacao": {
            "uf_exercicio": uf_exercicio,
            "uf_inferida": uf_inferida,
            "criterio_uf": uf_criterio,
            "regiao_universidade": (
                universidade_vinculo
                .regiao
            ),
        },

        "dados_funcionais": (
            dados_funcionais
        ),
    }


def _carregar_remuneracoes_alvo(
    remuneracao_path: Path | None,
    ids_pessoa: set[str],
) -> dict[
    str,
    list[dict[str, Any]],
]:
    if (
        remuneracao_path is None
        or not remuneracao_path.exists()
        or not ids_pessoa
    ):
        return {}

    resultado: dict[
        str,
        list[dict[str, Any]],
    ] = defaultdict(list)

    for row in iterar_csv_portal(
        remuneracao_path
    ):
        id_servidor = normalizar_id_servidor(
            valor_primeiro(
                row,
                "ID_SERVIDOR_PORTAL",
            )
        )

        nome = valor_primeiro(
            row,
            "NOME",
        )

        cpf = valor_primeiro(
            row,
            "CPF",
        )

        if id_servidor:
            id_pessoa = (
                f"portal:{id_servidor}"
            )
        else:
            id_pessoa = (
                f"anon:{hash_estavel(cpf, nome)}"
            )

        if id_pessoa not in ids_pessoa:
            continue

        dados: dict[str, Any] = {}

        for chave, valor in row.items():
            if chave in CAMPOS_IDENTIDADE:
                continue

            limpo = limpar_valor(valor)

            if chave in {"ANO", "MES"}:
                try:
                    limpo = (
                        int(str(limpo))
                        if limpo is not None
                        else None
                    )
                except ValueError:
                    pass

            elif (
                chave.endswith("_RS")
                or chave.endswith("_US")
            ):
                limpo = numero_brasileiro(
                    limpo
                )

            dados[
                chave.lower()
            ] = limpo

        resultado[
            id_pessoa
        ].append(dados)

    return dict(resultado)


def _carregar_complementares_alvo(
    caminhos: list[Path],
    ids_pessoa: set[str],
) -> dict[
    str,
    dict[
        str,
        list[dict[str, Any]],
    ],
]:
    resultado: dict[
        str,
        dict[
            str,
            list[dict[str, Any]],
        ],
    ] = defaultdict(
        lambda: defaultdict(list)
    )

    for caminho in caminhos:
        tipo = _tipo_arquivo_complementar(
            caminho
        )

        for row in iterar_csv_portal(
            caminho
        ):
            id_servidor = normalizar_id_servidor(
                valor_primeiro(
                    row,
                    "ID_SERVIDOR_PORTAL",
                )
            )

            nome = valor_primeiro(
                row,
                "NOME",
            )

            cpf = valor_primeiro(
                row,
                "CPF",
            )

            if id_servidor:
                id_pessoa = (
                    f"portal:{id_servidor}"
                )
            else:
                id_pessoa = (
                    f"anon:{hash_estavel(cpf, nome)}"
                )

            if id_pessoa not in ids_pessoa:
                continue

            dados: dict[str, Any] = {}

            for chave, valor in row.items():
                if chave in CAMPOS_IDENTIDADE:
                    continue

                limpo = limpar_valor(
                    valor
                )

                if chave.startswith("DATA_"):
                    limpo = normalizar_data(
                        limpo
                    )

                elif (
                    chave.endswith("_RS")
                    or chave.endswith("_US")
                ):
                    limpo = numero_brasileiro(
                        limpo
                    )

                dados[
                    chave.lower()
                ] = limpo

            resultado[
                id_pessoa
            ][tipo].append(dados)

    return {
        id_pessoa: {
            tipo: linhas
            for tipo, linhas
            in grupos.items()
        }
        for id_pessoa, grupos
        in resultado.items()
    }


def _tipo_arquivo_complementar(
    caminho: Path,
) -> str:
    nome = caminho.stem

    nome = re.sub(
        r"^\d{6,8}[_-]*",
        "",
        nome,
    )

    return (
        normalizar_cabecalho(
            nome
        ).lower()
        or "complementar"
    )


def _gerar_saidas_mensais(
    *,
    config: Configuracao,
    ano: int,
    mes: int,
    competencia: str,
    pasta_saida: Path,
    filtrado_path: Path,

    remuneracoes: dict[
        str,
        list[dict[str, Any]],
    ],

    dados_complementares: dict[
        str,
        dict[
            str,
            list[dict[str, Any]],
        ],
    ],

    nomes_para_ids: dict[
        str,
        set[str],
    ],

    pessoa_para_universidades: dict[
        str,
        set[str],
    ],

    cadastro_path: Path,
    remuneracao_path: Path | None,
    complementares_paths: list[Path],
    zip_path: Path,

    estatisticas_filtro: dict[
        str,
        int,
    ],
) -> dict[str, Any]:
    caminho_geral = (
        pasta_saida
        / "geral.jsonl"
    )

    contagem_uf: dict[
        str,
        int,
    ] = defaultdict(int)

    contagem_regiao: dict[
        str,
        int,
    ] = defaultdict(int)

    total = 0

    with EscritorJsonlParticionado() as escritor:
        with filtrado_path.open(
            "r",
            encoding="utf-8",
        ) as arquivo:
            for linha in arquivo:
                if not linha.strip():
                    continue

                registro = json.loads(
                    linha
                )

                id_pessoa = (
                    registro["id_pessoa"]
                )

                nome_normalizado = (
                    normalizar_texto(
                        registro.get("nome")
                    )
                )

                universidades_mes = sorted(
                    pessoa_para_universidades.get(
                        id_pessoa,
                        set(),
                    )
                )

                ids_mesmo_nome = (
                    nomes_para_ids.get(
                        nome_normalizado,
                        set(),
                    )
                )

                registro[
                    "indicadores_competencia"
                ] = {
                    "possui_multiplas_universidades": (
                        len(universidades_mes) > 1
                    ),
                    "quantidade_universidades": (
                        len(universidades_mes)
                    ),
                    "codigos_universidades": (
                        universidades_mes
                    ),
                    "nome_associado_a_multiplos_ids": (
                        len(ids_mesmo_nome) > 1
                    ),
                    "quantidade_ids_associados_ao_nome": (
                        len(ids_mesmo_nome)
                    ),
                }

                remuneracoes_pessoa = (
                    remuneracoes.get(
                        id_pessoa,
                        [],
                    )
                )

                registro[
                    "tem_registro_remuneracao_no_arquivo"
                ] = bool(
                    remuneracoes_pessoa
                )

                if remuneracoes_pessoa:
                    registro[
                        "remuneracoes"
                    ] = remuneracoes_pessoa

                complementares_pessoa = (
                    dados_complementares.get(
                        id_pessoa,
                        {},
                    )
                )

                if complementares_pessoa:
                    registro[
                        "dados_complementares"
                    ] = complementares_pessoa

                if config.gerar_saida_brasil:
                    escritor.escrever(
                        caminho_geral,
                        registro,
                    )

                uf = (
                    registro["localizacao"][
                        "uf_exercicio"
                    ]
                )

                if (
                    config.gerar_saida_por_uf
                    and uf != "NAO_INFORMADA"
                ):
                    caminho_uf = (
                        pasta_saida
                        / "ufs"
                        / f"{uf}.jsonl"
                    )

                    escritor.escrever(
                        caminho_uf,
                        registro,
                    )

                    contagem_uf[uf] += 1

                regiao = (
                    registro["localizacao"][
                        "regiao_universidade"
                    ]
                )

                regiao_slug = (
                    REGIOES_SLUG.get(
                        normalizar_texto(
                            regiao
                        ),
                        normalizar_cabecalho(
                            regiao
                        ).lower(),
                    )
                )

                if (
                    config
                    .gerar_saida_por_regiao
                ):
                    caminho_regiao = (
                        pasta_saida
                        / "regioes"
                        / f"{regiao_slug}.jsonl"
                    )

                    escritor.escrever(
                        caminho_regiao,
                        registro,
                    )

                    contagem_regiao[
                        regiao_slug
                    ] += 1

                total += 1

    if (
        config.gerar_saida_brasil
        and not caminho_geral.exists()
    ):
        caminho_geral.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        caminho_geral.touch()

    return {
        "status": "concluida",
        "competencia": competencia,

        "quantidade_registros_brasil": (
            total
        ),

        "quantidade_por_uf": dict(
            sorted(
                contagem_uf.items()
            )
        ),

        "quantidade_por_regiao": dict(
            sorted(
                contagem_regiao.items()
            )
        ),

        "estatisticas_filtro": (
            estatisticas_filtro
        ),

        "arquivos_origem": {
            "zip": zip_path.name,
            "cadastro": cadastro_path.name,
            "remuneracao": (
                remuneracao_path.name
                if remuneracao_path
                else None
            ),
            "complementares": [
                caminho.name
                for caminho
                in complementares_paths
            ],
        },

        "arquivo_geral": "geral.jsonl",

        "sha256_geral": (
            _sha256(caminho_geral)
            if caminho_geral.exists()
            else None
        ),

        "quantidade_uf_nao_confirmada": (
            estatisticas_filtro.get(
                "uf_nao_informada",
                0,
            )
        ),

        "observacoes": [
            (
                "A ultima competencia observada "
                "nao equivale automaticamente a "
                "data de desligamento."
            ),
            (
                "Quando a UF nao existe no arquivo "
                "e a universidade atua em uma unica "
                "UF, a UF foi inferida."
            ),
            (
                "Universidades com atuacao em varias "
                "UFs permanecem como NAO_INFORMADA "
                "quando o Portal nao fornece UF."
            ),
        ],
    }


def _sha256(
    caminho: Path,
) -> str:
    digest = hashlib.sha256()

    with caminho.open("rb") as arquivo:
        for bloco in iter(
            lambda: arquivo.read(
                1024 * 1024
            ),
            b"",
        ):
            digest.update(bloco)

    return digest.hexdigest()


def iterar_csv_portal(
    caminho: Path,
) -> Iterator[dict[str, Any]]:
    ultimo_erro: Exception | None = None

    for encoding in (
        "cp1252",
        "latin-1",
        "utf-8-sig",
    ):
        try:
            with caminho.open(
                "r",
                encoding=encoding,
                newline="",
            ) as arquivo:
                leitor_bruto = csv.reader(
                    arquivo,
                    delimiter=";",
                )

                cabecalho_bruto = next(
                    leitor_bruto
                )

                cabecalho = [
                    normalizar_cabecalho(
                        coluna
                    )
                    for coluna
                    in cabecalho_bruto
                ]

                if not any(cabecalho):
                    raise ValueError(
                        "Cabeçalho vazio no arquivo "
                        f"{caminho}"
                    )

                for valores in leitor_bruto:
                    if (
                        not valores
                        or not any(
                            str(valor).strip()
                            for valor in valores
                        )
                    ):
                        continue

                    if len(valores) < len(
                        cabecalho
                    ):
                        valores.extend(
                            [""] * (
                                len(cabecalho)
                                - len(valores)
                            )
                        )

                    yield {
                        cabecalho[indice]: (
                            valores[indice]
                        )
                        for indice in range(
                            len(cabecalho)
                        )
                        if cabecalho[indice]
                    }

            return

        except (
            UnicodeDecodeError,
            csv.Error,
            StopIteration,
            ValueError,
        ) as erro:
            ultimo_erro = erro
            continue

    raise ValueError(
        f"Não foi possível ler {caminho}: "
        f"{ultimo_erro}"
    )

