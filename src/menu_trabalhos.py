from __future__ import annotations

import json
from typing import Any

from .configuracao import (
    carregar_configuracao,
)

from .trabalhos_openalex import (
    processar_trabalhos_openalex,
    validar_arquivos_trabalhos,
)

from .associacao_openalex import (
    associar_professores_openalex,
)


OPCOES_MENU_TRABALHOS = {
    "1": (
        "Validar arquivos de trabalhos"
    ),
    "2": (
        "Processar trabalhos de todas as regiões"
    ),
    "3": (
        "Associar professores a perfis OpenAlex"
    ),
    "0": (
        "Voltar ao menu principal"
    ),
}


def executar_menu_trabalhos() -> None:
    while True:
        mostrar_menu()

        try:
            opcao = input(
                "Escolha uma opção: "
            ).strip()

        except (
            EOFError,
            KeyboardInterrupt,
        ):
            return

        if opcao == "0":
            return

        try:
            if opcao == "1":
                validar_arquivos()

            elif opcao == "2":
                processar_arquivos()

            elif opcao == "3":
                associar_professores()

            else:
                print(
                    "\nOpção inválida."
                )

        except KeyboardInterrupt:
            print(
                "\nOperação interrompida."
            )

        except Exception as erro:
            print(
                "\nErro durante a execução:\n"
                f"{type(erro).__name__}: "
                f"{erro}"
            )

        pausar()


def mostrar_menu() -> None:
    print(
        "\n"
        + "=" * 72
    )

    print(
        "ETAPA 2 — TRABALHOS E AUTORES OPENALEX"
    )

    print(
        "=" * 72
    )

    for numero, descricao in (
        OPCOES_MENU_TRABALHOS.items()
    ):
        print(
            f"[{numero}] {descricao}"
        )

    print()


def validar_arquivos() -> None:
    config = carregar_configuracao()

    resultado = (
        validar_arquivos_trabalhos(
            config
        )
    )

    mostrar_resumo(
        resultado
    )


def processar_arquivos() -> None:
    config = carregar_configuracao()

    forcar = confirmar(
        "Deseja substituir os JSONs "
        "de trabalhos existentes?"
    )

    print(
        "\nProcessando trabalhos OpenAlex..."
    )

    resultado = (
        processar_trabalhos_openalex(
            config=config,
            forcar=forcar,
        )
    )

    mostrar_resumo(
        resultado
    )


def associar_professores() -> None:
    config = carregar_configuracao()

    forcar = confirmar(
        "Deseja substituir as associações "
        "OpenAlex existentes?"
    )

    print(
        "\nAssociando professores "
        "a perfis OpenAlex..."
    )

    resultado = (
        associar_professores_openalex(
            config=config,
            forcar=forcar,
        )
    )

    mostrar_resumo(
        resultado
    )
    

def confirmar(
    mensagem: str,
) -> bool:
    while True:
        resposta = input(
            f"{mensagem} [s/N]: "
        ).strip().lower()

        if resposta in {
            "",
            "n",
            "nao",
            "não",
        }:
            return False

        if resposta in {
            "s",
            "sim",
        }:
            return True

        print(
            "Digite S para sim ou N para não."
        )


def mostrar_resumo(
    conteudo: dict[str, Any],
) -> None:
    print(
        json.dumps(
            conteudo,
            ensure_ascii=False,
            indent=2,
        )
    )


def pausar() -> None:
    try:
        input(
            "\nPressione Enter para continuar..."
        )

    except (
        EOFError,
        KeyboardInterrupt,
    ):
        pass

    