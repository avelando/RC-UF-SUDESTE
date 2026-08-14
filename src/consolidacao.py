from __future__ import annotations

import json
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

from .configuracao import Configuracao
from .util import (
    EscritorJsonlParticionado,
    REGIOES_SLUG,
    compactar_competencias,
    competencia_para_indice,
    ler_jsonl,
    normalizar_cabecalho,
    normalizar_texto,
    salvar_json_atomico,
)


def consolidar_ano(
    config: Configuracao,
    ano: int,
    *,
    forcar: bool = False,
) -> dict[str, Any]:
    pasta_saida = (
        config.pasta_final
        / "anual"
        / f"{ano:04d}"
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
            and caminho_geral.exists()
            and caminho_geral.stat().st_size > 0
        )

        if resultado_valido:
            return manifesto

        if pasta_saida.exists():
            shutil.rmtree(pasta_saida)

    elif forcar and pasta_saida.exists():
        shutil.rmtree(pasta_saida)

    arquivos_mensais: list[Path] = []
    meses_ausentes: list[int] = []

    for mes in range(1, 13):
        caminho = (
            config.pasta_final
            / "mensal"
            / f"{ano:04d}"
            / f"{mes:02d}"
            / "geral.jsonl"
        )

        if (
            caminho.exists()
            and caminho.stat().st_size > 0
        ):
            arquivos_mensais.append(
                caminho
            )
        else:
            meses_ausentes.append(
                mes
            )

    if (
        meses_ausentes
        and config.falhar_se_ano_incompleto
    ):
        raise FileNotFoundError(
            f"O ano {ano} está incompleto. "
            "Meses sem arquivo mensal: "
            f"{meses_ausentes}"
        )

    if not arquivos_mensais:
        raise FileNotFoundError(
            f"Nenhum arquivo mensal "
            f"encontrado para {ano}."
        )

    agregados: dict[
        str,
        dict[str, Any],
    ] = {}

    registros_uf_nao_confirmada_descartados = 0

    for caminho in arquivos_mensais:
        for registro in ler_jsonl(
            caminho
        ):
            uf_exercicio = (
                registro
                .get("localizacao", {})
                .get("uf_exercicio")
            )

            if (
                config.excluir_uf_nao_confirmada_dos_consolidados
                and uf_exercicio == "NAO_INFORMADA"
            ):
                registros_uf_nao_confirmada_descartados += 1
                continue

            _acumular_vinculo_anual(
                agregados,
                registro,
            )

    if not agregados:
        raise RuntimeError(
            f"Os arquivos mensais de {ano} "
            "não produziram nenhum vínculo válido."
        )

    contagem_uf: dict[
        str,
        int,
    ] = defaultdict(int)

    contagem_regiao: dict[
        str,
        int,
    ] = defaultdict(int)

    with EscritorJsonlParticionado() as escritor:
        for agregado in agregados.values():
            registro = _finalizar_vinculo_anual(
                agregado,
                ano,
            )

            if config.gerar_saida_brasil:
                escritor.escrever(
                    caminho_geral,
                    registro,
                )

            if config.gerar_saida_por_uf:
                for uf in registro[
                    "ufs_exercicio_observadas"
                ]:
                    if uf == "NAO_INFORMADA":
                        continue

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
                registro[
                    "universidade_vinculo"
                ]["regiao"]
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

            if config.gerar_saida_por_regiao:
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

    if (
        config.gerar_saida_brasil
        and (
            not caminho_geral.exists()
            or caminho_geral.stat().st_size == 0
        )
    ):
        raise RuntimeError(
            f"O arquivo anual geral de {ano} "
            "não foi criado corretamente."
        )

    meses_processados = sorted(
        int(caminho.parent.name)
        for caminho in arquivos_mensais
    )

    ano_completo = not meses_ausentes

    manifesto = {
        "status": "concluida",
        "ano": ano,

        "meses_processados": (
            meses_processados
        ),

        "meses_ausentes": (
            meses_ausentes
        ),

        "quantidade_vinculos": len(
            agregados
        ),

        "registros_uf_nao_confirmada_descartados": (
            registros_uf_nao_confirmada_descartados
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

        "arquivo_geral": str(
            caminho_geral.relative_to(
                config.raiz
            )
        ),

        "arquivos_mensais_removidos": (
            ano_completo
        ),

        "observacao": (
            "Competências sem UF confirmada foram "
            "descartadas do consolidado quando a "
            "configuração correspondente estava ativa. "
            "A última competência observada não comprova "
            "a data real de desligamento."
        ),
    }

    salvar_json_atomico(
        manifesto_path,
        manifesto,
    )

    if ano_completo:
        _remover_mensal_do_ano(
            config,
            ano,
        )

    return manifesto


def _remover_mensal_do_ano(
    config: Configuracao,
    ano: int,
) -> None:
    """
    Remove os arquivos e pastas mensais de um ano já
    consolidado, para reduzir o uso de armazenamento.

    Só é chamada quando todos os meses do ano foram
    processados e o consolidado anual já foi gravado
    com sucesso.
    """
    pasta_mensal_ano = (
        config.pasta_final
        / "mensal"
        / f"{ano:04d}"
    )

    if not pasta_mensal_ano.exists():
        return

    try:
        shutil.rmtree(
            pasta_mensal_ano
        )

    except OSError as erro:
        print(
            "Aviso: não foi possível remover os "
            f"arquivos mensais de {ano} em "
            f"{pasta_mensal_ano}: {erro}"
        )


def _acumular_vinculo_anual(
    agregados: dict[
        str,
        dict[str, Any],
    ],
    registro: dict[str, Any],
) -> None:
    chave = registro["id_vinculo"]

    agregado = agregados.get(chave)

    if agregado is None:
        agregado = {
            "id_pessoa": (
                registro["id_pessoa"]
            ),

            "id_servidor_portal": (
                registro.get(
                    "id_servidor_portal"
                )
            ),

            "id_vinculo": (
                registro["id_vinculo"]
            ),

            "nomes": set(),
            "cpfs": set(),
            "matriculas": set(),
            "cargos": set(),

            "universidade_vinculo": (
                registro[
                    "universidade_vinculo"
                ]
            ),

            "universidades_exercicio": {},

            "competencias": set(),
            "ufs": set(),

            "situacoes": set(),
            "regimes": set(),
            "jornadas": set(),

            "datas_ingresso_cargo": set(),
            "datas_nomeacao_cargo": set(),
            "datas_ingresso_orgao": set(),

            "valores_remuneracao_basica": [],

            "quantidade_linhas_remuneracao": 0,
        }

        agregados[chave] = agregado

    _adicionar_se_valido(
        agregado["nomes"],
        registro.get("nome"),
    )

    _adicionar_se_valido(
        agregado["cpfs"],
        registro.get("cpf"),
    )

    _adicionar_se_valido(
        agregado["matriculas"],
        registro.get("matricula"),
    )

    _adicionar_se_valido(
        agregado["cargos"],
        registro.get("cargo"),
    )

    agregado["competencias"].add(
        registro["competencia"]
    )

    uf = (
        registro
        .get("localizacao", {})
        .get("uf_exercicio")
    )

    _adicionar_se_valido(
        agregado["ufs"],
        uf,
    )

    universidade_exercicio = (
        registro.get(
            "universidade_exercicio"
        )
    )

    if universidade_exercicio:
        codigo = (
            universidade_exercicio[
                "codigo_orgao_siape"
            ]
        )

        agregado[
            "universidades_exercicio"
        ][codigo] = universidade_exercicio

    dados = registro.get(
        "dados_funcionais",
        {},
    )

    _adicionar_se_valido(
        agregado["situacoes"],
        dados.get(
            "situacao_vinculo"
        ),
    )

    _adicionar_se_valido(
        agregado["regimes"],
        (
            dados.get(
                "regime_juridico"
            )
            or dados.get(
                "regime_jurídico"
            )
        ),
    )

    _adicionar_se_valido(
        agregado["jornadas"],
        (
            dados.get(
                "jornada_de_trabalho"
            )
            or dados.get(
                "jornada_trabalho"
            )
        ),
    )

    _adicionar_se_valido(
        agregado[
            "datas_ingresso_cargo"
        ],
        dados.get(
            "data_ingresso_cargofuncao"
        ),
    )

    _adicionar_se_valido(
        agregado[
            "datas_nomeacao_cargo"
        ],
        dados.get(
            "data_nomeacao_cargofuncao"
        ),
    )

    _adicionar_se_valido(
        agregado[
            "datas_ingresso_orgao"
        ],
        dados.get(
            "data_ingresso_orgao"
        ),
    )

    for remuneracao in registro.get(
        "remuneracoes",
        [],
    ):
        agregado[
            "quantidade_linhas_remuneracao"
        ] += 1

        valor = remuneracao.get(
            "remuneracao_basica_bruta_rs"
        )

        if isinstance(
            valor,
            (int, float),
        ):
            agregado[
                "valores_remuneracao_basica"
            ].append(
                float(valor)
            )


def _finalizar_vinculo_anual(
    agregado: dict[str, Any],
    ano: int,
) -> dict[str, Any]:
    competencias = sorted(
        agregado["competencias"],
        key=competencia_para_indice,
    )

    primeiro = competencias[0]
    ultimo = competencias[-1]

    intervalo = (
        competencia_para_indice(
            ultimo
        )
        - competencia_para_indice(
            primeiro
        )
        + 1
    )

    valores = agregado[
        "valores_remuneracao_basica"
    ]

    return {
        "tipo_registro": (
            "vinculo_anual"
        ),

        "ano": ano,

        "id_pessoa": (
            agregado["id_pessoa"]
        ),

        "id_servidor_portal": (
            agregado[
                "id_servidor_portal"
            ]
        ),

        "id_vinculo": (
            agregado["id_vinculo"]
        ),

        "nome_principal": _principal(
            agregado["nomes"]
        ),

        "nomes_observados": sorted(
            agregado["nomes"]
        ),

        "possui_variacao_de_nome": (
            len(agregado["nomes"]) > 1
        ),

        "cpfs_observados": sorted(
            agregado["cpfs"]
        ),

        "matriculas_observadas": sorted(
            agregado["matriculas"]
        ),

        "cargos_observados": sorted(
            agregado["cargos"]
        ),

        "universidade_vinculo": (
            agregado[
                "universidade_vinculo"
            ]
        ),

        "universidades_exercicio_observadas": sorted(
            agregado[
                "universidades_exercicio"
            ].values(),
            key=lambda item: item["sigla"],
        ),

        "ufs_exercicio_observadas": sorted(
            agregado["ufs"]
        ),

        "primeira_competencia_observada": (
            primeiro
        ),

        "ultima_competencia_observada": (
            ultimo
        ),

        "quantidade_meses_observados": (
            len(competencias)
        ),

        "competencias_observadas": (
            competencias
        ),

        "periodos_observados": (
            compactar_competencias(
                competencias
            )
        ),

        "quantidade_meses_ausentes_entre_primeira_e_ultima": (
            intervalo
            - len(competencias)
        ),

        "situacoes_vinculo_observadas": sorted(
            agregado["situacoes"]
        ),

        "regimes_juridicos_observados": sorted(
            agregado["regimes"]
        ),

        "jornadas_observadas": sorted(
            agregado["jornadas"]
        ),

        "datas_ingresso_cargo_observadas": sorted(
            agregado[
                "datas_ingresso_cargo"
            ]
        ),

        "datas_nomeacao_cargo_observadas": sorted(
            agregado[
                "datas_nomeacao_cargo"
            ]
        ),

        "datas_ingresso_orgao_observadas": sorted(
            agregado[
                "datas_ingresso_orgao"
            ]
        ),

        "remuneracao_basica_bruta_resumo": {
            "quantidade_valores": (
                len(valores)
            ),
            "minimo": (
                min(valores)
                if valores
                else None
            ),
            "maximo": (
                max(valores)
                if valores
                else None
            ),
            "media": (
                round(
                    sum(valores)
                    / len(valores),
                    2,
                )
                if valores
                else None
            ),
        },

        "quantidade_linhas_remuneracao": (
            agregado[
                "quantidade_linhas_remuneracao"
            ]
        ),

        "ultima_competencia_eh_fim_observado_na_base": (
            True
        ),

        "ultima_competencia_nao_comprova_desligamento": (
            True
        ),
    }


def consolidar_historico(
    config: Configuracao,
    *,
    ano_inicial: int | None = None,
    ano_final: int | None = None,
    forcar: bool = False,
) -> dict[str, Any]:
    inicio = (
        ano_inicial
        if ano_inicial is not None
        else config.ano_inicial
    )

    fim = (
        ano_final
        if ano_final is not None
        else config.ano_final
    )

    pasta_saida = (
        config.pasta_final
        / "historico"
        / f"{inicio:04d}-{fim:04d}"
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
            and caminho_geral.exists()
            and caminho_geral.stat().st_size > 0
        )

        if resultado_valido:
            return manifesto

        if pasta_saida.exists():
            shutil.rmtree(pasta_saida)

    elif forcar and pasta_saida.exists():
        shutil.rmtree(pasta_saida)

    arquivos_anuais: list[Path] = []
    anos_ausentes: list[int] = []

    for ano in range(
        inicio,
        fim + 1,
    ):
        caminho = (
            config.pasta_final
            / "anual"
            / f"{ano:04d}"
            / "geral.jsonl"
        )

        if (
            caminho.exists()
            and caminho.stat().st_size > 0
        ):
            arquivos_anuais.append(
                caminho
            )
        else:
            anos_ausentes.append(
                ano
            )

    if anos_ausentes:
        raise FileNotFoundError(
            "Arquivos anuais ausentes: "
            f"{anos_ausentes}"
        )

    pessoas: dict[
        str,
        dict[str, Any],
    ] = {}

    for caminho in arquivos_anuais:
        for registro in ler_jsonl(
            caminho
        ):
            _acumular_pessoa_historico(
                pessoas,
                registro,
            )

    if not pessoas:
        raise RuntimeError(
            "Os arquivos anuais não produziram "
            "nenhuma pessoa válida para o histórico."
        )

    nome_para_ids: dict[
        str,
        set[str],
    ] = defaultdict(set)

    for id_pessoa, pessoa in pessoas.items():
        for nome in pessoa["nomes"]:
            nome_para_ids[
                normalizar_texto(nome)
            ].add(id_pessoa)

    contagem_uf: dict[
        str,
        int,
    ] = defaultdict(int)

    contagem_regiao: dict[
        str,
        int,
    ] = defaultdict(int)

    with EscritorJsonlParticionado() as escritor:
        for pessoa in pessoas.values():
            registro = (
                _finalizar_pessoa_historico(
                    pessoa,
                    nome_para_ids,
                    inicio,
                    fim,
                )
            )

            if config.gerar_saida_brasil:
                escritor.escrever(
                    caminho_geral,
                    registro,
                )

            if config.gerar_saida_por_uf:
                for uf in registro[
                    "ufs_relacionadas"
                ]:
                    if uf == "NAO_INFORMADA":
                        continue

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

            if config.gerar_saida_por_regiao:
                for regiao in registro[
                    "regioes_relacionadas"
                ]:
                    slug = REGIOES_SLUG.get(
                        normalizar_texto(
                            regiao
                        ),
                        normalizar_cabecalho(
                            regiao
                        ).lower(),
                    )

                    caminho_regiao = (
                        pasta_saida
                        / "regioes"
                        / f"{slug}.jsonl"
                    )

                    escritor.escrever(
                        caminho_regiao,
                        registro,
                    )

                    contagem_regiao[
                        slug
                    ] += 1

    if (
        config.gerar_saida_brasil
        and (
            not caminho_geral.exists()
            or caminho_geral.stat().st_size == 0
        )
    ):
        raise RuntimeError(
            "O arquivo histórico geral não foi "
            "criado corretamente."
        )

    manifesto = {
        "status": "concluida",

        "periodo": {
            "inicio": inicio,
            "fim": fim,
        },

        "anos_processados": list(
            range(
                inicio,
                fim + 1,
            )
        ),

        "quantidade_pessoas": len(
            pessoas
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

        "arquivo_geral": str(
            caminho_geral.relative_to(
                config.raiz
            )
        ),

        "observacoes": [
            (
                "O histórico é construído somente "
                "com os registros aceitos nos arquivos anuais."
            ),
            (
                "Competências sem UF confirmada já foram "
                "descartadas durante a consolidação anual."
            ),
            (
                "A última aparição não equivale "
                "necessariamente ao desligamento real."
            ),
        ],
    }

    salvar_json_atomico(
        manifesto_path,
        manifesto,
    )

    return manifesto


def _acumular_pessoa_historico(
    pessoas: dict[
        str,
        dict[str, Any],
    ],
    registro: dict[str, Any],
) -> None:
    id_pessoa = registro["id_pessoa"]

    pessoa = pessoas.get(
        id_pessoa
    )

    if pessoa is None:
        pessoa = {
            "id_pessoa": id_pessoa,

            "id_servidor_portal": (
                registro.get(
                    "id_servidor_portal"
                )
            ),

            "nomes": set(),
            "cpfs": set(),
            "competencias": set(),
            "vinculos": {},
        }

        pessoas[id_pessoa] = pessoa

    pessoa["nomes"].update(
        registro.get(
            "nomes_observados",
            [],
        )
    )

    pessoa["cpfs"].update(
        registro.get(
            "cpfs_observados",
            [],
        )
    )

    pessoa["competencias"].update(
        registro.get(
            "competencias_observadas",
            [],
        )
    )

    id_vinculo = registro[
        "id_vinculo"
    ]

    vinculo = pessoa[
        "vinculos"
    ].get(id_vinculo)

    if vinculo is None:
        vinculo = {
            "id_vinculo": id_vinculo,
            "matriculas": set(),
            "cargos": set(),

            "universidade": (
                registro[
                    "universidade_vinculo"
                ]
            ),

            "competencias": set(),
            "ufs": set(),
            "situacoes": set(),
            "regimes": set(),
            "jornadas": set(),

            "datas_ingresso_cargo": set(),
            "datas_nomeacao_cargo": set(),
            "datas_ingresso_orgao": set(),
        }

        pessoa["vinculos"][
            id_vinculo
        ] = vinculo

    vinculo["matriculas"].update(
        registro.get(
            "matriculas_observadas",
            [],
        )
    )

    vinculo["cargos"].update(
        registro.get(
            "cargos_observados",
            [],
        )
    )

    vinculo["competencias"].update(
        registro.get(
            "competencias_observadas",
            [],
        )
    )

    vinculo["ufs"].update(
        registro.get(
            "ufs_exercicio_observadas",
            [],
        )
    )

    vinculo["situacoes"].update(
        registro.get(
            "situacoes_vinculo_observadas",
            [],
        )
    )

    vinculo["regimes"].update(
        registro.get(
            "regimes_juridicos_observados",
            [],
        )
    )

    vinculo["jornadas"].update(
        registro.get(
            "jornadas_observadas",
            [],
        )
    )

    vinculo[
        "datas_ingresso_cargo"
    ].update(
        registro.get(
            "datas_ingresso_cargo_observadas",
            [],
        )
    )

    vinculo[
        "datas_nomeacao_cargo"
    ].update(
        registro.get(
            "datas_nomeacao_cargo_observadas",
            [],
        )
    )

    vinculo[
        "datas_ingresso_orgao"
    ].update(
        registro.get(
            "datas_ingresso_orgao_observadas",
            [],
        )
    )


def _finalizar_pessoa_historico(
    pessoa: dict[str, Any],
    nome_para_ids: dict[
        str,
        set[str],
    ],
    inicio: int,
    fim: int,
) -> dict[str, Any]:
    vinculos: list[
        dict[str, Any]
    ] = []

    universidades_agregadas: dict[
        str,
        dict[str, Any],
    ] = {}

    ufs: set[str] = set()
    regioes: set[str] = set()

    for vinculo in pessoa[
        "vinculos"
    ].values():
        competencias = sorted(
            vinculo["competencias"],
            key=competencia_para_indice,
        )

        universidade = vinculo[
            "universidade"
        ]

        codigo = universidade[
            "codigo_orgao_siape"
        ]

        ufs.update(
            vinculo["ufs"]
        )

        regioes.add(
            universidade["regiao"]
        )

        vinculo_final = {
            "id_vinculo": (
                vinculo["id_vinculo"]
            ),

            "matriculas_observadas": sorted(
                vinculo["matriculas"]
            ),

            "cargos_observados": sorted(
                vinculo["cargos"]
            ),

            "universidade": universidade,

            "ufs_exercicio_observadas": sorted(
                vinculo["ufs"]
            ),

            "primeira_competencia_observada": (
                competencias[0]
            ),

            "ultima_competencia_observada": (
                competencias[-1]
            ),

            "quantidade_meses_observados": (
                len(competencias)
            ),

            "periodos_observados": (
                compactar_competencias(
                    competencias
                )
            ),

            "situacoes_vinculo_observadas": sorted(
                vinculo["situacoes"]
            ),

            "regimes_juridicos_observados": sorted(
                vinculo["regimes"]
            ),

            "jornadas_observadas": sorted(
                vinculo["jornadas"]
            ),

            "datas_ingresso_cargo_observadas": sorted(
                vinculo[
                    "datas_ingresso_cargo"
                ]
            ),

            "datas_nomeacao_cargo_observadas": sorted(
                vinculo[
                    "datas_nomeacao_cargo"
                ]
            ),

            "datas_ingresso_orgao_observadas": sorted(
                vinculo[
                    "datas_ingresso_orgao"
                ]
            ),

            "ultima_competencia_nao_comprova_desligamento": (
                True
            ),
        }

        vinculos.append(
            vinculo_final
        )

        uni = (
            universidades_agregadas
            .get(codigo)
        )

        if uni is None:
            uni = {
                "universidade": (
                    universidade
                ),
                "competencias": set(),
                "ids_vinculo": set(),
                "ufs": set(),
            }

            universidades_agregadas[
                codigo
            ] = uni

        uni["competencias"].update(
            competencias
        )

        uni["ids_vinculo"].add(
            vinculo["id_vinculo"]
        )

        uni["ufs"].update(
            vinculo["ufs"]
        )

    universidades: list[
        dict[str, Any]
    ] = []

    for uni in (
        universidades_agregadas
        .values()
    ):
        competencias = sorted(
            uni["competencias"],
            key=competencia_para_indice,
        )

        universidades.append(
            {
                **uni["universidade"],

                "ids_vinculo": sorted(
                    uni["ids_vinculo"]
                ),

                "ufs_exercicio_observadas": sorted(
                    uni["ufs"]
                ),

                "primeira_competencia_observada": (
                    competencias[0]
                ),

                "ultima_competencia_observada": (
                    competencias[-1]
                ),

                "quantidade_meses_observados": (
                    len(competencias)
                ),

                "periodos_observados": (
                    compactar_competencias(
                        competencias
                    )
                ),
            }
        )

    nomes = sorted(
        pessoa["nomes"]
    )

    competencias_pessoa = sorted(
        pessoa["competencias"],
        key=competencia_para_indice,
    )

    ids_homonimos: set[str] = set()

    for nome in nomes:
        ids_homonimos.update(
            nome_para_ids.get(
                normalizar_texto(
                    nome
                ),
                set(),
            )
        )

    ids_homonimos.discard(
        pessoa["id_pessoa"]
    )

    vinculos.sort(
        key=lambda item: (
            item[
                "primeira_competencia_observada"
            ],
            item["universidade"]["sigla"],
        )
    )

    universidades.sort(
        key=lambda item: item["sigla"]
    )

    return {
        "tipo_registro": (
            "pessoa_historico"
        ),

        "periodo_analisado": {
            "inicio": inicio,
            "fim": fim,
        },

        "id_pessoa": pessoa[
            "id_pessoa"
        ],

        "id_servidor_portal": pessoa[
            "id_servidor_portal"
        ],

        "nome_principal": _principal(
            pessoa["nomes"]
        ),

        "nomes_observados": nomes,

        "possui_variacao_de_nome": (
            len(nomes) > 1
        ),

        "nome_compartilhado_com_outros_ids": (
            bool(ids_homonimos)
        ),

        "quantidade_outros_ids_com_mesmo_nome": (
            len(ids_homonimos)
        ),

        "cpfs_observados": sorted(
            pessoa["cpfs"]
        ),

        "primeira_competencia_observada": (
            competencias_pessoa[0]
        ),

        "ultima_competencia_observada": (
            competencias_pessoa[-1]
        ),

        "quantidade_meses_unicos_observados": (
            len(competencias_pessoa)
        ),

        "periodos_gerais_observados": (
            compactar_competencias(
                competencias_pessoa
            )
        ),

        "quantidade_vinculos": len(
            vinculos
        ),

        "possui_multiplos_vinculos": (
            len(vinculos) > 1
        ),

        "quantidade_universidades": len(
            universidades
        ),

        "possui_vinculo_em_mais_de_uma_universidade": (
            len(universidades) > 1
        ),

        "universidades": universidades,
        "vinculos": vinculos,

        "ufs_relacionadas": sorted(
            ufs
        ),

        "regioes_relacionadas": sorted(
            regioes
        ),

        "ultima_competencia_nao_comprova_desligamento": (
            True
        ),
    }


def _adicionar_se_valido(
    destino: set[Any],
    valor: Any,
) -> None:
    if (
        valor is not None
        and str(valor).strip() != ""
    ):
        destino.add(valor)


def _principal(
    valores: set[str],
) -> str | None:
    if not valores:
        return None

    return sorted(
        valores,
        key=lambda valor: (
            -len(valor),
            valor,
        ),
    )[0]

