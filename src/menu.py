from __future__ import annotations

import os
from collections.abc import Callable

from .menu_professores import executar_menu_professores
from .menu_trabalhos import associar_professores, executar_menu_trabalhos


AcaoMenu = Callable[[], None]


OPCOES_MENU_PRINCIPAL: dict[str, tuple[str, AcaoMenu]] = {
    "1": (
        "Download e organização dos professores das universidades federais",
        executar_menu_professores,
    ),

    "2": (
        "Pré-processamento dos trabalhos e autores OpenAlex",
        executar_menu_trabalhos,
    ),
    "3": (
        "Associar professores a perfis OpenAlex",
        associar_professores,
    ),
}


def executar_menu() -> int:
    """
    Exibe o menu principal do projeto.

    Retorna:
        0 quando o programa for encerrado normalmente.
    """
    while True:
        limpar_tela()
        mostrar_cabecalho()

        for numero, item in OPCOES_MENU_PRINCIPAL.items():
            descricao, _ = item
            print(f"[{numero}] {descricao}")

        print("[0] Sair")
        print()

        try:
            opcao = input("Escolha uma opção: ").strip()

        except (EOFError, KeyboardInterrupt):
            print("\nEncerrando o programa...")
            return 0

        if opcao == "0":
            print("\nEncerrando o programa...")
            return 0

        item = OPCOES_MENU_PRINCIPAL.get(opcao)

        if item is None:
            print("\nOpção inválida.")
            pausar()
            continue

        _, acao = item

        try:
            acao()

        except KeyboardInterrupt:
            print("\nOperação interrompida pelo usuário.")
            pausar()

        except Exception as erro:
            print(
                "\nFalha ao executar a opção escolhida:\n"
                f"{type(erro).__name__}: {erro}"
            )
            pausar()


def mostrar_cabecalho() -> None:
    print("=" * 72)
    print("RC-UF — COLETA E ORGANIZAÇÃO DE DADOS")
    print("=" * 72)
    print()


def limpar_tela() -> None:
    """
    Limpa o terminal.

    No Windows usa cls.
    Em Linux/macOS usa clear somente quando o terminal
    informa suporte à variável TERM.
    """
    if os.name == "nt":
        os.system("cls")

    elif os.getenv("TERM"):
        os.system("clear")


def pausar() -> None:
    try:
        input("\nPressione Enter para continuar...")

    except (EOFError, KeyboardInterrupt):
        pass

    