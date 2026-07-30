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
    EscritorJsonlAtomico,
    normalizar_cabecalho,
    salvar_json_atomico,
)

from .esquema_trabalhos_openalex import (
    COLUNAS_OBRIGATORIAS,
    COLUNAS_RECOMENDADAS,
    atualizar_estatisticas,
    finalizar_estatisticas,
    pontuar_registro,
    transformar_trabalho,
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

        ausentes = sorted(
            COLUNAS_OBRIGATORIAS
            - cabecalho_normalizado
        )

        recomendadas_ausentes = sorted(
            COLUNAS_RECOMENDADAS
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

            "colunas_recomendadas_ausentes": (
                recomendadas_ausentes
            ),

            "estrutura_autor_instituicao_preservada": (
                False
            ),
        }

        if ausentes:
            resultado["status"] = "erro"

        elif (
            recomendadas_ausentes
            and resultado["status"] == "ok"
        ):
            resultado["status"] = "aviso"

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

    escritor_autorias: (
        EscritorJsonlAtomico | None
    ) = None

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
                        "versao_esquema": 2,

                        "observacao_regiao": (
                            "A região identifica o arquivo de "
                            "origem da exportação e não prova "
                            "a afiliação individual de cada autor."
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
                    transformar_trabalho(
                        linha
                    )
                )

                escritor.escrever(
                    registro
                )

                atualizar_estatisticas(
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
                            pontuar_registro(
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
                finalizar_estatisticas(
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
                    "versao_esquema": 2,

                    "limitacao_estrutural": (
                        "A exportação CSV não preserva o "
                        "vínculo individual entre cada autor "
                        "e suas instituições."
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

        escritor_autorias = (
            EscritorJsonlAtomico(
                pasta_publicacao
                / "autorias-geral.jsonl"
            )
        )

        escritor_autorias.abrir()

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
                "regioes_dos_arquivos_origem"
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

            for autoria_indice in (
                _iterar_autorias_indice(
                    registro
                )
            ):
                escritor_autorias.escrever(
                    autoria_indice
                )

            atualizar_estatisticas(
                estatisticas_geral,
                registro,
            )

        resumo_geral = (
            finalizar_estatisticas(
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

        escritor_autorias.concluir()

        conexao.close()

        shutil.rmtree(
            pasta_temporaria,
            ignore_errors=True,
        )

        manifesto = {
            "status": "concluida",

            "versao_esquema": 2,

            "vinculo_autor_instituicao_preservado_no_csv": (
                False
            ),

            "observacao_metodologica": (
                "Autores, Author IDs e ORCIDs foram "
                "alinhados por posição. Instituições "
                "permanecem como lista global do trabalho."
            ),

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

            "arquivo_indice_autorias": (
                "autorias-geral.jsonl"
            ),

            "quantidade_autorias_indexadas": (
                escritor_autorias.quantidade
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

        if escritor_autorias is not None:
            escritor_autorias.cancelar()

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


def _iterar_autorias_indice(
    registro: dict[str, Any],
) -> Iterator[dict[str, Any]]:
    instituicoes = registro.get(
        "instituicoes_do_trabalho",
        [],
    )

    ids_instituicoes = sorted(
        {
            item.get(
                "openalex_institution_id"
            )
            for item in instituicoes
            if item.get(
                "openalex_institution_id"
            )
        }
    )

    nomes_instituicoes = sorted(
        {
            item.get("nome")
            for item in instituicoes
            if item.get("nome")
        }
    )

    integridade = registro.get(
        "integridade_exportacao",
        {},
    )

    for autoria in registro.get(
        "autorias",
        [],
    ):
        yield {
            "openalex_work_id": (
                registro.get(
                    "openalex_work_id"
                )
            ),

            "titulo": registro.get(
                "titulo"
            ),

            "data_publicacao": (
                registro.get(
                    "data_publicacao"
                )
            ),

            "ano_publicacao": (
                registro.get(
                    "ano_publicacao"
                )
            ),

            "tipo": registro.get(
                "tipo"
            ),

            "doi": registro.get(
                "doi"
            ),

            "ordem_autoria": autoria.get(
                "ordem"
            ),

            "nome_autor": autoria.get(
                "nome"
            ),

            "nome_autor_normalizado": (
                autoria.get(
                    "nome_normalizado"
                )
            ),

            "openalex_author_id": (
                autoria.get(
                    "openalex_author_id"
                )
            ),

            "orcid": autoria.get(
                "orcid"
            ),

            "autor_correspondente": (
                autoria.get(
                    "autor_correspondente",
                    False,
                )
            ),

            "openalex_institution_ids_trabalho": (
                ids_instituicoes
            ),

            "nomes_instituicoes_trabalho": (
                nomes_instituicoes
            ),

            "quantidade_instituicoes_trabalho": (
                max(
                    len(ids_instituicoes),
                    len(nomes_instituicoes),
                )
            ),

            "openalex_ids_autores_correspondentes": (
                registro.get(
                    "openalex_ids_autores_correspondentes",
                    [],
                )
            ),

            "openalex_ids_instituicoes_correspondentes": (
                registro.get(
                    "openalex_ids_instituicoes_correspondentes",
                    [],
                )
            ),

            "autorias_possivelmente_truncadas": (
                integridade.get(
                    "autorias_possivelmente_truncadas",
                    False,
                )
            ),

            "instituicoes_possivelmente_truncadas": (
                integridade.get(
                    "instituicoes_possivelmente_truncadas",
                    False,
                )
            ),

            "lista_autor_id_alinhada": (
                integridade.get(
                    "lista_autor_id_alinhada",
                    False,
                )
            ),

            "lista_instituicao_id_alinhada": (
                integridade.get(
                    "lista_instituicao_id_alinhada",
                    False,
                )
            ),

            "regioes_dos_arquivos_origem": (
                registro.get(
                    "regioes_dos_arquivos_origem",
                    [],
                )
            ),
        }
        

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
            "autorias-geral.jsonl",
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
            COLUNAS_OBRIGATORIAS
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
        return (
            f"openalex:{work_id}"
        )

    nomes = [
        autoria.get(
            "nome_normalizado"
        )
        or ""

        for autoria in registro.get(
            "autorias",
            [],
        )
    ]

    conteudo = "|".join(
        [
            str(
                registro.get("titulo")
                or ""
            ),

            str(
                registro.get(
                    "data_publicacao"
                )
                or ""
            ),

            str(
                registro.get("doi")
                or ""
            ),

            "|".join(nomes),
        ]
    )

    digest = hashlib.sha256(
        conteudo.encode("utf-8")
    ).hexdigest()

    return f"hash:{digest}"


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
