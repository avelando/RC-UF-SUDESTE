from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterator, TextIO

from .configuracao import Configuracao
from .util import (
    normalizar_cabecalho,
    salvar_json_atomico,
)


REGIOES_TRABALHOS: dict[str, dict[str, str]] = {
    "CO": {
        "nome": "Centro-Oeste",
        "entrada": "works-CO.csv",
        "saida": "works-CO.json",
    },
    "NE": {
        "nome": "Nordeste",
        "entrada": "works-NE.csv",
        "saida": "works-NE.json",
    },
    "N": {
        "nome": "Norte",
        "entrada": "works-N.csv",
        "saida": "works-N.json",
    },
    "SE": {
        "nome": "Sudeste",
        "entrada": "works-SE.csv",
        "saida": "works-SE.json",
    },
    "S": {
        "nome": "Sul",
        "entrada": "works-S.csv",
        "saida": "works-S.json",
    },
}


def _pasta_entrada_trabalhos(
    config: Configuracao,
) -> Path:
    return (
        config.raiz
        / "data"
        / "works"
        / "openalex"
    )


def _pasta_temporaria_trabalhos(
    config: Configuracao,
) -> Path:
    return (
        config.raiz
        / "data"
        / "works"
        / "trabalhos_openalex.tmp"
    )


def _pasta_publicacao_temporaria_trabalhos(
    config: Configuracao,
) -> Path:
    return (
        config.pasta_final
        / "trabalhos_openalex.part"
    )


def _pasta_saida_trabalhos(
    config: Configuracao,
) -> Path:
    return (
        config.pasta_final
        / "trabalhos_openalex"
    )


SEM_ID_AUTOR = (
    "não possui OpenAlex ID para este autor"
)

SEM_ID_INSTITUICAO = (
    "não possui OpenAlex ID para esta instituição"
)

AUTOR_NAO_INFORMADO = (
    "autor não informado"
)

INSTITUICAO_NAO_INFORMADA = (
    "instituição não informada"
)


class EscritorJsonFormatado:
    """
    Escreve um JSON formatado sem carregar todos
    os trabalhos simultaneamente na memória.
    """

    def __init__(
        self,
        caminho: Path,
        metadados: dict[str, Any],
    ) -> None:
        self.caminho = caminho

        self.temporario = (
            caminho.with_suffix(
                caminho.suffix + ".part"
            )
        )

        self.metadados = metadados

        self.arquivo: TextIO | None = None
        self.quantidade = 0

    def abrir(self) -> None:
        self.caminho.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.arquivo = (
            self.temporario.open(
                "w",
                encoding="utf-8",
                newline="\n",
            )
        )

        self.arquivo.write("{\n")

        for chave, valor in (
            self.metadados.items()
        ):
            chave_json = json.dumps(
                chave,
                ensure_ascii=False,
            )

            valor_json = json.dumps(
                valor,
                ensure_ascii=False,
                indent=2,
            )

            valor_json = (
                _indentar_depois_primeira_linha(
                    valor_json,
                    2,
                )
            )

            self.arquivo.write(
                f"  {chave_json}: "
                f"{valor_json},\n"
            )

        self.arquivo.write(
            '  "trabalhos": [\n'
        )

    def escrever(
        self,
        registro: dict[str, Any],
    ) -> None:
        if self.arquivo is None:
            raise RuntimeError(
                "O escritor JSON não foi aberto."
            )

        if self.quantidade > 0:
            self.arquivo.write(",\n")

        texto = json.dumps(
            registro,
            ensure_ascii=False,
            indent=2,
        )

        self.arquivo.write(
            _indentar_todas_linhas(
                texto,
                4,
            )
        )

        self.quantidade += 1

    def concluir(
        self,
        resumo: dict[str, Any],
    ) -> None:
        if self.arquivo is None:
            return

        resumo_json = json.dumps(
            resumo,
            ensure_ascii=False,
            indent=2,
        )

        resumo_json = (
            _indentar_depois_primeira_linha(
                resumo_json,
                2,
            )
        )

        self.arquivo.write("\n  ],\n")

        self.arquivo.write(
            '  "quantidade_registros": '
            f"{self.quantidade},\n"
        )

        self.arquivo.write(
            f'  "resumo": {resumo_json}\n'
        )

        self.arquivo.write("}\n")

        self.arquivo.close()
        self.arquivo = None

        self.temporario.replace(
            self.caminho
        )

    def cancelar(self) -> None:
        if self.arquivo is not None:
            self.arquivo.close()
            self.arquivo = None

        self.temporario.unlink(
            missing_ok=True
        )


def validar_arquivos_trabalhos(
    config: Configuracao,
) -> dict[str, Any]:
    """
    Valida a presença dos cinco CSVs e seus
    cabeçalhos sem processar os arquivos completos.
    """
    _configurar_limite_csv()

    pasta = (
        _pasta_entrada_trabalhos(
            config
        )
    )

    resultado: dict[str, Any] = {
        "status": "ok",
        "pasta_entrada": str(
            pasta.relative_to(
                config.raiz
            )
        ),
        "arquivos": {},
    }

    faltando: list[str] = []

    for codigo, dados in (
        REGIOES_TRABALHOS.items()
    ):
        caminho = (
            pasta
            / dados["entrada"]
        )

        if not caminho.exists():
            faltando.append(
                dados["entrada"]
            )

            resultado["arquivos"][
                codigo
            ] = {
                "arquivo": dados["entrada"],
                "existe": False,
            }

            continue

        with caminho.open(
            "r",
            encoding="utf-8-sig",
            errors="replace",
            newline="",
        ) as arquivo:
            cabecalho = next(
                csv.reader(arquivo),
                [],
            )

        cabecalho_normalizado = {
            normalizar_cabecalho(
                coluna
            )
            for coluna in cabecalho
        }

        obrigatorias = {
            "AUTHOR",
            "TITLE",
        }

        ausentes = sorted(
            obrigatorias
            - cabecalho_normalizado
        )

        resultado["arquivos"][
            codigo
        ] = {
            "arquivo": dados["entrada"],
            "existe": True,
            "tamanho_bytes": (
                caminho.stat().st_size
            ),
            "quantidade_colunas": (
                len(cabecalho)
            ),
            "colunas": cabecalho,
            "colunas_obrigatorias_ausentes": (
                ausentes
            ),
        }

        if ausentes:
            resultado["status"] = "erro"

    if faltando:
        resultado["status"] = "incompleto"

        resultado[
            "arquivos_ausentes"
        ] = faltando

    return resultado


def processar_trabalhos_openalex(
    config: Configuracao,
    *,
    forcar: bool = False,
) -> dict[str, Any]:
    """
    Gera um JSON formatado por região e um
    JSON geral sem trabalhos repetidos.
    """
    _configurar_limite_csv()

    pasta_entrada = (
        _pasta_entrada_trabalhos(
            config
        )
    )

    pasta_saida = (
        _pasta_saida_trabalhos(
            config
        )
    )

    pasta_temporaria = (
        _pasta_temporaria_trabalhos(
            config
        )
    )

    pasta_publicacao = (
        _pasta_publicacao_temporaria_trabalhos(
            config
        )
    )

    arquivos = {
        codigo: (
            pasta_entrada
            / dados["entrada"]
        )
        for codigo, dados
        in REGIOES_TRABALHOS.items()
    }

    ausentes = [
        str(
            caminho.relative_to(
                config.raiz
            )
        )
        for caminho in arquivos.values()
        if not caminho.exists()
    ]

    if ausentes:
        raise FileNotFoundError(
            "Arquivos de trabalhos ausentes:\n- "
            + "\n- ".join(ausentes)
        )

    manifesto_final = (
        _carregar_publicacao_concluida(
            pasta_saida
        )
    )

    manifesto_pendente = (
        _carregar_publicacao_concluida(
            pasta_publicacao
        )
    )

    if manifesto_pendente is not None:
        print(
            "\nFoi encontrada uma publicação "
            "completa pendente."
        )

        print(
            "Tentando publicar sem reprocessar "
            "os CSVs..."
        )

        _publicar_resultado(
            pasta_publicacao=pasta_publicacao,
            pasta_saida=pasta_saida,
        )

        return manifesto_pendente

    if (
        manifesto_final is not None
        and not forcar
    ):
        return manifesto_final

    if pasta_temporaria.exists():
        shutil.rmtree(
            pasta_temporaria
        )

    if pasta_publicacao.exists():
        shutil.rmtree(
            pasta_publicacao
        )

    if pasta_saida.exists() and not forcar:
        raise FileExistsError(
            "A saída existente está incompleta. "
            "Execute novamente escolhendo "
            "substituir os arquivos."
        )

    pasta_temporaria.mkdir(
        parents=True,
        exist_ok=True,
    )

    pasta_publicacao.mkdir(
        parents=True,
        exist_ok=True,
    )

    banco_path = (
        pasta_temporaria
        / "indice_geral.sqlite3"
    )

    conexao = sqlite3.connect(
        banco_path
    )

    escritores_abertos: list[
        EscritorJsonFormatado
    ] = []

    processamento_concluido = False

    try:
        _preparar_banco(
            conexao
        )

        resumos_regioes: dict[
            str,
            Any,
        ] = {}

        total_ocorrencias = 0

        for codigo, dados in (
            REGIOES_TRABALHOS.items()
        ):
            caminho_csv = arquivos[
                codigo
            ]

            caminho_json = (
                pasta_publicacao
                / dados["saida"]
            )

            escritor = (
                EscritorJsonFormatado(
                    caminho_json,
                    {
                        "tipo_arquivo": (
                            "trabalhos_openalex_regiao"
                        ),
                        "regiao": dados["nome"],
                        "codigo_regiao": codigo,
                        "arquivo_origem": (
                            dados["entrada"]
                        ),
                    },
                )
            )

            escritor.abrir()

            escritores_abertos.append(
                escritor
            )

            estatisticas = Counter()

            lote: list[
                tuple[Any, ...]
            ] = []

            for linha in (
                _iterar_csv_normalizado(
                    caminho_csv
                )
            ):
                registro = (
                    _transformar_trabalho(
                        linha
                    )
                )

                escritor.escrever(
                    registro
                )

                _atualizar_estatisticas(
                    estatisticas,
                    registro,
                )

                lote.append(
                    _linha_banco(
                        chave=(
                            _chave_trabalho(
                                registro
                            )
                        ),
                        registro=registro,
                        score=(
                            _pontuar_registro(
                                registro
                            )
                        ),
                        codigo_regiao=codigo,
                    )
                )

                if len(lote) >= 5000:
                    _salvar_lote_banco(
                        conexao,
                        lote,
                    )

                    lote.clear()

                if (
                    estatisticas[
                        "trabalhos"
                    ]
                    % 10000
                    == 0
                ):
                    quantidade = (
                        f"{estatisticas['trabalhos']:,}"
                        .replace(",", ".")
                    )

                    print(
                        f"[{codigo}] "
                        f"{quantidade} trabalhos "
                        "processados..."
                    )

            if lote:
                _salvar_lote_banco(
                    conexao,
                    lote,
                )

            resumo = (
                _finalizar_estatisticas(
                    estatisticas
                )
            )

            escritor.concluir(
                resumo
            )

            escritores_abertos.remove(
                escritor
            )

            resumos_regioes[
                codigo
            ] = {
                "regiao": dados["nome"],
                "arquivo_origem": (
                    dados["entrada"]
                ),
                "arquivo_saida": (
                    dados["saida"]
                ),
                **resumo,
            }

            total_ocorrencias += (
                estatisticas["trabalhos"]
            )

        quantidade_unicos = (
            conexao.execute(
                "SELECT COUNT(*) FROM trabalhos"
            ).fetchone()[0]
        )

        escritor_geral = (
            EscritorJsonFormatado(
                (
                    pasta_publicacao
                    / "works-geral.json"
                ),
                {
                    "tipo_arquivo": (
                        "trabalhos_openalex_geral"
                    ),
                    "regioes_processadas": [
                        dados["nome"]
                        for dados in (
                            REGIOES_TRABALHOS
                            .values()
                        )
                    ],
                    "criterio_duplicidade": (
                        "OpenAlex Work ID; "
                        "quando ausente, hash "
                        "de título e autores."
                    ),
                },
            )
        )

        escritor_geral.abrir()

        escritores_abertos.append(
            escritor_geral
        )

        estatisticas_geral = Counter()

        consulta = conexao.execute(
            """
            SELECT
                registro_json,
                co,
                ne,
                n,
                se,
                s
            FROM trabalhos
            ORDER BY chave
            """
        )

        for (
            registro_json,
            co,
            ne,
            norte,
            se,
            sul,
        ) in consulta:
            registro = json.loads(
                registro_json
            )

            flags = {
                "CO": co,
                "NE": ne,
                "N": norte,
                "SE": se,
                "S": sul,
            }

            registro[
                "regioes_origem"
            ] = [
                REGIOES_TRABALHOS[
                    codigo
                ]["nome"]
                for codigo, presente
                in flags.items()
                if presente
            ]

            escritor_geral.escrever(
                registro
            )

            _atualizar_estatisticas(
                estatisticas_geral,
                registro,
            )

        resumo_geral = (
            _finalizar_estatisticas(
                estatisticas_geral
            )
        )

        resumo_geral.update(
            {
                "ocorrencias_regionais": (
                    total_ocorrencias
                ),
                "trabalhos_unicos": (
                    quantidade_unicos
                ),
                "duplicacoes_entre_regioes_removidas": (
                    total_ocorrencias
                    - quantidade_unicos
                ),
            }
        )

        escritor_geral.concluir(
            resumo_geral
        )

        escritores_abertos.remove(
            escritor_geral
        )

        conexao.close()

        shutil.rmtree(
            pasta_temporaria,
            ignore_errors=True,
        )

        manifesto = {
            "status": "concluida",

            "pasta_entrada": str(
                pasta_entrada.relative_to(
                    config.raiz
                )
            ),

            "pasta_saida": str(
                pasta_saida.relative_to(
                    config.raiz
                )
            ),

            "arquivo_geral": (
                "works-geral.json"
            ),

            "quantidade_ocorrencias_regionais": (
                total_ocorrencias
            ),

            "quantidade_trabalhos_unicos": (
                quantidade_unicos
            ),

            "duplicacoes_entre_regioes_removidas": (
                total_ocorrencias
                - quantidade_unicos
            ),

            "regioes": (
                resumos_regioes
            ),

            "resumo_geral": (
                resumo_geral
            ),
        }

        salvar_json_atomico(
            (
                pasta_publicacao
                / "manifest.json"
            ),
            manifesto,
        )

        processamento_concluido = True

        _publicar_resultado(
            pasta_publicacao=pasta_publicacao,
            pasta_saida=pasta_saida,
        )

        return manifesto

    except Exception:
        for escritor in (
            escritores_abertos
        ):
            escritor.cancelar()

        try:
            conexao.close()
        except sqlite3.Error:
            pass

        shutil.rmtree(
            pasta_temporaria,
            ignore_errors=True,
        )

        if not processamento_concluido:
            shutil.rmtree(
                pasta_publicacao,
                ignore_errors=True,
            )

        else:
            print(
                "\nOs JSONs concluídos foram preservados em: "
                f"{pasta_publicacao}"
            )

        raise


def _arquivos_saida_esperados() -> set[str]:
    arquivos = {
        dados["saida"]
        for dados in (
            REGIOES_TRABALHOS.values()
        )
    }

    arquivos.update(
        {
            "works-geral.json",
            "manifest.json",
        }
    )

    return arquivos


def _carregar_publicacao_concluida(
    pasta_publicacao: Path,
) -> dict[str, Any] | None:
    """
    Verifica se a pasta temporária de publicação
    contém todos os JSONs concluídos.
    """
    if not pasta_publicacao.exists():
        return None

    manifesto_path = (
        pasta_publicacao
        / "manifest.json"
    )

    if not manifesto_path.exists():
        return None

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
        return None

    if (
        manifesto.get("status")
        != "concluida"
    ):
        return None

    for nome in (
        _arquivos_saida_esperados()
    ):
        caminho = (
            pasta_publicacao
            / nome
        )

        if (
            not caminho.exists()
            or caminho.stat().st_size == 0
        ):
            return None

    return manifesto


def _publicar_resultado(
    *,
    pasta_publicacao: Path,
    pasta_saida: Path,
) -> None:
    manifesto = (
        _carregar_publicacao_concluida(
            pasta_publicacao
        )
    )

    if manifesto is None:
        raise RuntimeError(
            "A pasta de publicação não contém "
            "todos os JSONs concluídos."
        )

    pasta_saida.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    pasta_backup = (
        pasta_saida.with_name(
            pasta_saida.name
            + ".anterior"
        )
    )

    if pasta_backup.exists():
        shutil.rmtree(
            pasta_backup,
            ignore_errors=True,
        )

    if pasta_backup.exists():
        raise PermissionError(
            "Não foi possível remover uma pasta "
            "de backup antiga. Feche arquivos e "
            "janelas que estejam usando: "
            f"{pasta_backup}"
        )

    backup_criado = False

    try:
        if pasta_saida.exists():
            pasta_saida.replace(
                pasta_backup
            )

            backup_criado = True

        pasta_publicacao.replace(
            pasta_saida
        )

    except OSError as erro:
        restaurado = False

        if (
            backup_criado
            and pasta_backup.exists()
            and not pasta_saida.exists()
        ):
            try:
                pasta_backup.replace(
                    pasta_saida
                )

                restaurado = True

            except OSError:
                restaurado = False

        mensagem = (
            "Não foi possível publicar os JSONs "
            "no diretório final. Os arquivos novos "
            "foram preservados em "
            f"{pasta_publicacao}."
        )

        if (
            backup_criado
            and not restaurado
        ):
            mensagem += (
                " A versão anterior permanece em "
                f"{pasta_backup}."
            )

        raise PermissionError(
            mensagem
        ) from erro

    if pasta_backup.exists():
        shutil.rmtree(
            pasta_backup,
            ignore_errors=True,
        )


def _iterar_csv_normalizado(
    caminho: Path,
) -> Iterator[dict[str, str]]:
    with caminho.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
        newline="",
    ) as arquivo:
        leitor = csv.DictReader(
            arquivo
        )

        if leitor.fieldnames is None:
            raise ValueError(
                "O CSV não possui cabeçalho: "
                f"{caminho}"
            )

        mapa = {
            nome: normalizar_cabecalho(
                nome
            )
            for nome in leitor.fieldnames
            if nome is not None
        }

        existentes = set(
            mapa.values()
        )

        ausentes = sorted(
            {
                "AUTHOR",
                "TITLE",
            }
            - existentes
        )

        if ausentes:
            raise ValueError(
                f"{caminho.name} não possui "
                "as colunas obrigatórias: "
                + ", ".join(ausentes)
            )

        for linha in leitor:
            normalizada: dict[
                str,
                str,
            ] = {}

            for (
                chave_original,
                valor,
            ) in linha.items():
                if chave_original is None:
                    continue

                chave = mapa[
                    chave_original
                ]

                normalizada[
                    chave
                ] = (
                    valor.strip()
                    if isinstance(
                        valor,
                        str,
                    )
                    else ""
                )

            yield normalizada


def _transformar_trabalho(
    linha: dict[str, str],
) -> dict[str, Any]:
    autores, ids_autores = (
        _alinhar_autores(
            _dividir_pipe(
                _valor(
                    linha,
                    "AUTHOR",
                    "AUTHORS",
                )
            ),
            _dividir_pipe(
                _valor(
                    linha,
                    "AUTHOR_IDS",
                    "AUTHORS_IDS",
                    "AUTHOR_ID",
                )
            ),
        )
    )

    instituicoes = (
        _alinhar_instituicoes(
            _dividir_pipe(
                _valor(
                    linha,
                    "INSTITUTION",
                    "INSTITUTIONS",
                )
            ),
            _dividir_pipe(
                _valor(
                    linha,
                    "INSTITUTION_IDS",
                    "INSTITUTIONS_IDS",
                    "INSTITUTION_ID",
                )
            ),
        )
    )

    quantidade_com_id = sum(
        identificador != SEM_ID_AUTOR
        for identificador in ids_autores
    )

    quantidade_sem_id = (
        len(ids_autores)
        - quantidade_com_id
    )

    work_id = (
        _normalizar_openalex_id(
            _valor(
                linha,
                "WORK_ID",
                "OPENALEX_WORK_ID",
            ),
            prefixo="W",
        )
    )

    return {
        "openalex_work_id": (
            work_id or None
        ),

        "titulo": (
            _valor(
                linha,
                "TITLE",
                "WORK_TITLE",
            )
            or None
        ),

        "autores": autores,

        "ids_autores_openalex": (
            ids_autores
        ),

        "instituicoes": (
            instituicoes
        ),

        "situacao_ids_autores": (
            _situacao_ids_autores(
                quantidade_autores=(
                    len(autores)
                ),
                quantidade_com_id=(
                    quantidade_com_id
                ),
                quantidade_sem_id=(
                    quantidade_sem_id
                ),
            )
        ),
    }


def _alinhar_autores(
    nomes: list[str],
    ids: list[str],
) -> tuple[
    list[str],
    list[str],
]:
    autores: list[str] = []
    ids_saida: list[str] = []

    quantidade = max(
        len(nomes),
        len(ids),
    )

    for indice in range(
        quantidade
    ):
        nome = (
            nomes[indice].strip()
            if indice < len(nomes)
            else ""
        )

        id_bruto = (
            ids[indice].strip()
            if indice < len(ids)
            else ""
        )

        identificador = (
            _normalizar_openalex_id(
                id_bruto,
                prefixo="A",
            )
        )

        if not nome and not identificador:
            continue

        autores.append(
            nome
            or AUTOR_NAO_INFORMADO
        )

        ids_saida.append(
            identificador
            or SEM_ID_AUTOR
        )

    return autores, ids_saida


def _alinhar_instituicoes(
    nomes: list[str],
    ids: list[str],
) -> list[dict[str, str]]:
    resultado: list[
        dict[str, str]
    ] = []

    quantidade = max(
        len(nomes),
        len(ids),
    )

    for indice in range(
        quantidade
    ):
        nome = (
            nomes[indice].strip()
            if indice < len(nomes)
            else ""
        )

        id_bruto = (
            ids[indice].strip()
            if indice < len(ids)
            else ""
        )

        identificador = (
            _normalizar_openalex_id(
                id_bruto,
                prefixo="I",
            )
        )

        if not nome and not identificador:
            continue

        resultado.append(
            {
                "nome": (
                    nome
                    or INSTITUICAO_NAO_INFORMADA
                ),

                "openalex_id": (
                    identificador
                    or SEM_ID_INSTITUICAO
                ),
            }
        )

    return resultado


def _situacao_ids_autores(
    *,
    quantidade_autores: int,
    quantidade_com_id: int,
    quantidade_sem_id: int,
) -> dict[str, Any]:
    if quantidade_autores == 0:
        status = "sem_autores"

        mensagem = (
            "O trabalho não possui "
            "autores informados."
        )

    elif quantidade_com_id == 0:
        status = "nenhum_id"

        mensagem = (
            "Nenhum autor deste trabalho "
            "possui OpenAlex ID."
        )

    elif quantidade_sem_id > 0:
        status = "ids_parciais"

        mensagem = (
            "Faltam OpenAlex IDs para "
            f"{quantidade_sem_id} de "
            f"{quantidade_autores} autores."
        )

    else:
        status = "ids_completos"

        mensagem = (
            "Todos os autores possuem "
            "OpenAlex ID."
        )

    return {
        "status": status,

        "mensagem": mensagem,

        "quantidade_autores": (
            quantidade_autores
        ),

        "quantidade_com_openalex_id": (
            quantidade_com_id
        ),

        "quantidade_sem_openalex_id": (
            quantidade_sem_id
        ),
    }


def _atualizar_estatisticas(
    estatisticas: Counter,
    registro: dict[str, Any],
) -> None:
    estatisticas["trabalhos"] += 1

    status = (
        registro[
            "situacao_ids_autores"
        ]["status"]
    )

    estatisticas[
        f"status_{status}"
    ] += 1

    if not registro.get("titulo"):
        estatisticas[
            "sem_titulo"
        ] += 1

    if not registro.get(
        "openalex_work_id"
    ):
        estatisticas[
            "sem_openalex_work_id"
        ] += 1

    estatisticas["autores"] += (
        registro[
            "situacao_ids_autores"
        ]["quantidade_autores"]
    )

    estatisticas[
        "autores_sem_openalex_id"
    ] += (
        registro[
            "situacao_ids_autores"
        ]["quantidade_sem_openalex_id"]
    )


def _finalizar_estatisticas(
    estatisticas: Counter,
) -> dict[str, int]:
    return {
        "trabalhos": (
            estatisticas["trabalhos"]
        ),

        "trabalhos_com_ids_completos": (
            estatisticas[
                "status_ids_completos"
            ]
        ),

        "trabalhos_com_ids_parciais": (
            estatisticas[
                "status_ids_parciais"
            ]
        ),

        "trabalhos_sem_nenhum_id_autor": (
            estatisticas[
                "status_nenhum_id"
            ]
        ),

        "trabalhos_sem_autores": (
            estatisticas[
                "status_sem_autores"
            ]
        ),

        "trabalhos_sem_titulo": (
            estatisticas[
                "sem_titulo"
            ]
        ),

        "trabalhos_sem_openalex_work_id": (
            estatisticas[
                "sem_openalex_work_id"
            ]
        ),

        "quantidade_autores": (
            estatisticas["autores"]
        ),

        "autores_sem_openalex_id": (
            estatisticas[
                "autores_sem_openalex_id"
            ]
        ),
    }


def _preparar_banco(
    conexao: sqlite3.Connection,
) -> None:
    conexao.execute(
        "PRAGMA journal_mode = WAL"
    )

    conexao.execute(
        "PRAGMA synchronous = NORMAL"
    )

    conexao.execute(
        """
        CREATE TABLE trabalhos (
            chave TEXT PRIMARY KEY,
            registro_json TEXT NOT NULL,
            score INTEGER NOT NULL,
            co INTEGER NOT NULL DEFAULT 0,
            ne INTEGER NOT NULL DEFAULT 0,
            n INTEGER NOT NULL DEFAULT 0,
            se INTEGER NOT NULL DEFAULT 0,
            s INTEGER NOT NULL DEFAULT 0
        )
        """
    )


def _linha_banco(
    *,
    chave: str,
    registro: dict[str, Any],
    score: int,
    codigo_regiao: str,
) -> tuple[Any, ...]:
    flags = {
        "CO": 0,
        "NE": 0,
        "N": 0,
        "SE": 0,
        "S": 0,
    }

    flags[codigo_regiao] = 1

    return (
        chave,

        json.dumps(
            registro,
            ensure_ascii=False,
            separators=(",", ":"),
        ),

        score,

        flags["CO"],
        flags["NE"],
        flags["N"],
        flags["SE"],
        flags["S"],
    )


def _salvar_lote_banco(
    conexao: sqlite3.Connection,
    lote: list[tuple[Any, ...]],
) -> None:
    conexao.executemany(
        """
        INSERT INTO trabalhos (
            chave,
            registro_json,
            score,
            co,
            ne,
            n,
            se,
            s
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)

        ON CONFLICT(chave) DO UPDATE SET
            registro_json = CASE
                WHEN excluded.score > trabalhos.score
                THEN excluded.registro_json
                ELSE trabalhos.registro_json
            END,

            score = MAX(
                trabalhos.score,
                excluded.score
            ),

            co = MAX(
                trabalhos.co,
                excluded.co
            ),

            ne = MAX(
                trabalhos.ne,
                excluded.ne
            ),

            n = MAX(
                trabalhos.n,
                excluded.n
            ),

            se = MAX(
                trabalhos.se,
                excluded.se
            ),

            s = MAX(
                trabalhos.s,
                excluded.s
            )
        """,
        lote,
    )

    conexao.commit()


def _chave_trabalho(
    registro: dict[str, Any],
) -> str:
    work_id = registro.get(
        "openalex_work_id"
    )

    if work_id:
        return f"openalex:{work_id}"

    conteudo = "|".join(
        [
            str(
                registro.get("titulo")
                or ""
            ),

            "|".join(
                registro.get(
                    "autores",
                    [],
                )
            ),
        ]
    )

    digest = hashlib.sha256(
        conteudo.encode("utf-8")
    ).hexdigest()

    return f"hash:{digest}"


def _pontuar_registro(
    registro: dict[str, Any],
) -> int:
    ids_autores = sum(
        identificador != SEM_ID_AUTOR
        for identificador in (
            registro.get(
                "ids_autores_openalex",
                [],
            )
        )
    )

    ids_instituicoes = sum(
        instituicao.get(
            "openalex_id"
        )
        != SEM_ID_INSTITUICAO

        for instituicao in (
            registro.get(
                "instituicoes",
                [],
            )
        )
    )

    return (
        ids_autores * 100
        + ids_instituicoes * 10
        + int(
            bool(
                registro.get("titulo")
            )
        )
        + int(
            bool(
                registro.get(
                    "openalex_work_id"
                )
            )
        )
    )


def _normalizar_openalex_id(
    valor: str,
    *,
    prefixo: str,
) -> str:
    texto = str(
        valor or ""
    ).strip()

    if not texto:
        return ""

    texto = (
        texto.rstrip("/")
        .split("/")[-1]
        .strip()
    )

    if (
        len(texto) >= 2
        and texto[0].upper()
        == prefixo.upper()
        and texto[1:].isdigit()
    ):
        return (
            prefixo.upper()
            + texto[1:]
        )

    return texto


def _dividir_pipe(
    valor: str,
) -> list[str]:
    if valor is None or valor == "":
        return []

    return [
        parte.strip()
        for parte in valor.split("|")
    ]


def _valor(
    linha: dict[str, str],
    *nomes: str,
) -> str:
    for nome in nomes:
        valor = linha.get(
            normalizar_cabecalho(
                nome
            ),
            "",
        )

        if valor:
            return valor

    return ""


def _configurar_limite_csv() -> None:
    limite = sys.maxsize

    while True:
        try:
            csv.field_size_limit(
                limite
            )

            return

        except OverflowError:
            limite //= 10


def _indentar_todas_linhas(
    texto: str,
    espacos: int,
) -> str:
    prefixo = " " * espacos

    return "\n".join(
        prefixo + linha
        for linha in texto.splitlines()
    )


def _indentar_depois_primeira_linha(
    texto: str,
    espacos: int,
) -> str:
    linhas = texto.splitlines()

    if len(linhas) <= 1:
        return texto

    prefixo = " " * espacos

    return (
        linhas[0]
        + "\n"
        + "\n".join(
            prefixo + linha
            for linha in linhas[1:]
        )
    )
