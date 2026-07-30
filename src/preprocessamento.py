from __future__ import annotations

import json
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any, TextIO

from .configuracao import Configuracao
from .util import (
    EscritorJsonlAtomico,
    ler_jsonl,
    salvar_json_atomico,
)


class EscritorJsonFormatado:
    def __init__(
        self,
        caminho_final: Path,
        metadados: dict[str, Any],
    ) -> None:
        self.caminho_final = caminho_final

        self.caminho_temporario = (
            caminho_final.with_suffix(
                caminho_final.suffix + ".part"
            )
        )

        self.metadados = metadados

        self.arquivo: TextIO | None = None

        self.quantidade = 0

    def abrir(self) -> None:
        self.caminho_final.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.arquivo = (
            self.caminho_temporario.open(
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
            )

            self.arquivo.write(
                f"  {chave_json}: "
                f"{valor_json},\n"
            )

        self.arquivo.write(
            '  "professores": [\n'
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

        linhas = texto.splitlines()

        for indice, linha in enumerate(
            linhas
        ):
            if indice > 0:
                self.arquivo.write("\n")

            self.arquivo.write(
                "    " + linha
            )

        self.quantidade += 1

    def concluir(self) -> None:
        if self.arquivo is None:
            return

        self.arquivo.write("\n  ],\n")

        self.arquivo.write(
            '  "quantidade_registros": '
            f"{self.quantidade}\n"
        )

        self.arquivo.write("}\n")

        self.arquivo.close()

        self.arquivo = None

        self.caminho_temporario.replace(
            self.caminho_final
        )

    def cancelar(self) -> None:
        if self.arquivo is not None:
            self.arquivo.close()

            self.arquivo = None

        self.caminho_temporario.unlink(
            missing_ok=True
        )


def gerar_historico_preprocessado(
    config: Configuracao,
    *,
    forcar: bool = False,
) -> dict[str, Any]:
    inicio = config.ano_inicial
    fim = config.ano_final

    pasta_historico = (
        config.pasta_final
        / "historico"
        / f"{inicio:04d}-{fim:04d}"
    )

    caminho_origem = (
        pasta_historico
        / "geral.jsonl"
    )

    if (
        not caminho_origem.exists()
        or caminho_origem.stat().st_size == 0
    ):
        raise FileNotFoundError(
            "O histórico geral precisa ser "
            "gerado antes do pré-processamento: "
            f"{caminho_origem}"
        )

    pasta_saida = (
        config.pasta_final
        / "preprocessado"
        / f"{inicio:04d}-{fim:04d}"
    )

    manifesto_path = (
        pasta_saida
        / "manifest.json"
    )

    caminho_geral = (
        pasta_saida
        / "geral.json"
    )

    caminho_geral_jsonl = (
        pasta_saida
        / "geral.jsonl"
    )

    if (
        manifesto_path.exists()
        and not forcar
    ):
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
            manifesto.get("status")
            == "concluida"
            and caminho_geral.exists()
            and caminho_geral.stat().st_size > 0
            and caminho_geral_jsonl.exists()
            and caminho_geral_jsonl.stat().st_size > 0
        )

        if resultado_valido:
            return manifesto

    if pasta_saida.exists():
        shutil.rmtree(
            pasta_saida
        )

    metadados_gerais = {
        "tipo_arquivo": (
            "professores_historico_preprocessado"
        ),

        "periodo_analisado": {
            "inicio": inicio,
            "fim": fim,
        },

        "regra_nome_principal": (
            "Preenchido somente quando há um "
            "único nome observado e ele não é "
            "compartilhado com outro ID."
        ),
    }

    escritor_geral = (
        EscritorJsonFormatado(
            caminho_geral,
            metadados_gerais,
        )
    )

    escritor_geral_jsonl = (
        EscritorJsonlAtomico(
            caminho_geral_jsonl
        )
    )

    escritores_uf: dict[
        str,
        EscritorJsonFormatado,
    ] = {}

    nomes_omitidos_por_ambiguidade = 0

    try:
        escritor_geral.abrir()
        escritor_geral_jsonl.abrir()

        for registro in ler_jsonl(
            caminho_origem
        ):
            preprocessado = (
                _simplificar_registro_historico(
                    registro
                )
            )

            if (
                preprocessado[
                    "nome_principal"
                ]
                is None
            ):
                nomes_omitidos_por_ambiguidade += 1

            escritor_geral.escrever(
                preprocessado
            )

            escritor_geral_jsonl.escrever(
                preprocessado
            )

            ufs = sorted(
                set(
                    registro.get(
                        "ufs_relacionadas",
                        [],
                    )
                )
            )

            for uf in ufs:
                if uf == "NAO_INFORMADA":
                    continue

                escritor_uf = (
                    escritores_uf.get(
                        uf
                    )
                )

                if escritor_uf is None:
                    caminho_uf = (
                        pasta_saida
                        / "ufs"
                        / f"{uf}.json"
                    )

                    metadados_uf = {
                        "tipo_arquivo": (
                            "professores_historico_"
                            "preprocessado_uf"
                        ),

                        "uf": uf,

                        "periodo_analisado": {
                            "inicio": inicio,
                            "fim": fim,
                        },

                        "regra_nome_principal": (
                            "Preenchido somente "
                            "quando não há "
                            "ambiguidade de nome."
                        ),
                    }

                    escritor_uf = (
                        EscritorJsonFormatado(
                            caminho_uf,
                            metadados_uf,
                        )
                    )

                    escritor_uf.abrir()

                    escritores_uf[uf] = (
                        escritor_uf
                    )

                escritor_uf.escrever(
                    preprocessado
                )

        escritor_geral.concluir()
        escritor_geral_jsonl.concluir()

        for escritor in (
            escritores_uf.values()
        ):
            escritor.concluir()

    except Exception:
        escritor_geral.cancelar()
        escritor_geral_jsonl.cancelar()

        for escritor in (
            escritores_uf.values()
        ):
            escritor.cancelar()

        raise

    quantidade_por_uf = {
        uf: escritor.quantidade
        for uf, escritor
        in sorted(
            escritores_uf.items()
        )
    }

    manifesto = {
        "status": "concluida",

        "periodo": {
            "inicio": inicio,
            "fim": fim,
        },

        "arquivo_origem": str(
            caminho_origem.relative_to(
                config.raiz
            )
        ),

        "arquivo_geral": str(
            caminho_geral.relative_to(
                config.raiz
            )
        ),

        "arquivo_geral_jsonl": str(
            caminho_geral_jsonl.relative_to(
                config.raiz
            )
        ),

        "quantidade_professores": (
            escritor_geral.quantidade
        ),

        "nomes_omitidos_por_ambiguidade": (
            nomes_omitidos_por_ambiguidade
        ),

        "quantidade_por_uf": (
            quantidade_por_uf
        ),
    }

    salvar_json_atomico(
        manifesto_path,
        manifesto,
    )

    return manifesto


def _simplificar_registro_historico(
    registro: dict[str, Any],
) -> dict[str, Any]:
    nome_sem_ambiguidade = (
        not registro.get(
            "possui_variacao_de_nome",
            False,
        )
        and not registro.get(
            "nome_compartilhado_com_outros_ids",
            False,
        )
    )

    cargos_por_universidade: dict[
        str,
        set[str],
    ] = defaultdict(set)

    for vinculo in registro.get(
        "vinculos",
        [],
    ):
        universidade = vinculo.get(
            "universidade",
            {},
        )

        codigo = universidade.get(
            "codigo_orgao_siape"
        )

        if not codigo:
            continue

        cargos = vinculo.get(
            "cargos_observados",
            [],
        )

        cargos_por_universidade[
            codigo
        ].update(
            cargo
            for cargo in cargos
            if cargo
        )

    atuacoes: list[
        dict[str, Any]
    ] = []

    for universidade in registro.get(
        "universidades",
        [],
    ):
        codigo = universidade.get(
            "codigo_orgao_siape"
        )

        atuacao = {
            "cargos_observados": sorted(
                cargos_por_universidade.get(
                    codigo,
                    set(),
                )
            ),

            "universidade": {
                "sigla": universidade.get(
                    "sigla"
                ),

                "nome_oficial": (
                    universidade.get(
                        "nome_oficial"
                    )
                ),

                "ufs_atuacao": (
                    universidade.get(
                        "ufs_atuacao",
                        [],
                    )
                ),

                "regiao": universidade.get(
                    "regiao"
                ),

                "codigo_orgao_siape": (
                    codigo
                ),
            },

            "primeira_competencia_observada": (
                universidade.get(
                    "primeira_competencia_observada"
                )
            ),

            "ultima_competencia_observada": (
                universidade.get(
                    "ultima_competencia_observada"
                )
            ),

            "periodos_observados": (
                universidade.get(
                    "periodos_observados",
                    [],
                )
            ),
        }

        atuacoes.append(
            atuacao
        )

    atuacoes.sort(
        key=lambda item: (
            item[
                "primeira_competencia_observada"
            ]
            or "",
            item["universidade"]["sigla"]
            or "",
        )
    )

    return {
        "id_servidor_portal": (
            registro.get(
                "id_servidor_portal"
            )
        ),

        "nome_principal": (
            registro.get(
                "nome_principal"
            )
            if nome_sem_ambiguidade
            else None
        ),

        "cpfs_observados": sorted(
            set(
                registro.get(
                    "cpfs_observados",
                    [],
                )
            )
        ),

        "primeira_competencia_observada": (
            registro.get(
                "primeira_competencia_observada"
            )
        ),

        "ultima_competencia_observada": (
            registro.get(
                "ultima_competencia_observada"
            )
        ),

        "quantidade_meses_unicos_observados": (
            registro.get(
                "quantidade_meses_unicos_observados",
                0,
            )
        ),

        "periodos_observados": (
            registro.get(
                "periodos_gerais_observados",
                [],
            )
        ),

        "atuacoes": atuacoes,
    }