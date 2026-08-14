from __future__ import annotations

import json
from typing import Any

from .configuracao import (
    Configuracao,
    carregar_configuracao,
)
from .consolidacao import (
    consolidar_ano,
    consolidar_historico,
)
from .mensal import processar_competencia
from .preprocessamento import (
    gerar_historico_preprocessado,
)
from .util import iterar_competencias


OPCOES_MENU_PROFESSORES = {
    "1": "Executar toda a primeira etapa",
    "2": "Processar uma competência mensal",
    "3": "Processar um intervalo de competências",
    "4": "Consolidar um ano",
    "5": "Consolidar todos os anos",
    "6": "Gerar o histórico completo",
    "7": "Validar as configurações",
    "8": "Gerar arquivos finais pré-processados",
    "0": "Voltar ao menu principal",
}


def executar_menu_professores() -> None:
    """
    Controla as operações da primeira etapa do projeto.

    A primeira etapa compreende:
    - download das competências mensais;
    - filtragem dos professores;
    - geração dos JSONL mensais;
    - consolidação anual;
    - consolidação histórica.
    """
    while True:
        mostrar_menu()

        try:
            opcao = input("Escolha uma opção: ").strip()

        except EOFError:
            return

        if opcao == "0":
            return

        try:
            if opcao == "1":
                executar_etapa_completa()

            elif opcao == "2":
                processar_uma_competencia()

            elif opcao == "3":
                processar_intervalo_informado()

            elif opcao == "4":
                consolidar_um_ano()

            elif opcao == "5":
                consolidar_todos_os_anos()

            elif opcao == "6":
                gerar_historico()

            elif opcao == "7":
                validar_configuracoes()

            elif opcao == "8":
                gerar_preprocessado()

            else:
                print("\nOpção inválida.")

        except KeyboardInterrupt:
            print("\nOperação interrompida pelo usuário.")

        except Exception as erro:
            print(
                "\nErro durante a execução:\n"
                f"{type(erro).__name__}: {erro}"
            )

        pausar()


def mostrar_menu() -> None:
    print("\n" + "=" * 72)
    print("ETAPA 1 — PROFESSORES DAS UNIVERSIDADES FEDERAIS")
    print("=" * 72)

    for numero, descricao in OPCOES_MENU_PROFESSORES.items():
        print(f"[{numero}] {descricao}")

    print()


def executar_etapa_completa() -> None:
    """
    Executa toda a primeira etapa, ano a ano:

    1. Para cada ano do período, processa as competências
       mensais e, em seguida, consolida o ano;
    2. Após cada consolidação anual bem-sucedida, os arquivos
       e pastas mensais daquele ano são removidos
       automaticamente para economizar armazenamento;
    3. Ao final de todos os anos, gera o histórico completo
       e os arquivos finais pré-processados.
    """
    config = carregar_configuracao()

    print(
        "\nEsta operação processará todas as competências de "
        f"{config.competencia_inicial} até "
        f"{config.competencia_final}, ano a ano."
    )

    print(
        "A cada ano concluído, os arquivos mensais desse ano "
        "serão removidos logo após a consolidação anual."
    )

    print(
        "No final, serão gerados o histórico completo "
        "e os arquivos pré-processados."
    )

    confirmou = confirmar(
        "Deseja iniciar toda a primeira etapa?"
    )

    if not confirmou:
        print("\nOperação cancelada.")
        return

    for ano in range(
        config.ano_inicial,
        config.ano_final + 1,
    ):
        mes_inicio_ano = (
            config.mes_inicial
            if ano == config.ano_inicial
            else 1
        )

        mes_fim_ano = (
            config.mes_final
            if ano == config.ano_final
            else 12
        )

        inicio_ano = f"{ano:04d}-{mes_inicio_ano:02d}"
        fim_ano = f"{ano:04d}-{mes_fim_ano:02d}"

        print(
            "\n"
            + "=" * 72
        )

        print(
            f"Ano {ano}: processando competências de "
            f"{inicio_ano} até {fim_ano}..."
        )

        falhas = processar_periodo(
            config=config,
            inicio=inicio_ano,
            fim=fim_ano,
        )

        if falhas:
            print(
                f"\nO ano {ano} terminou com competências "
                "pendentes."
            )

            print(
                "A consolidação deste ano e as etapas "
                "seguintes não serão executadas para evitar "
                "a criação de resultados incompletos."
            )

            print(
                "Competências com erro: "
                + ", ".join(falhas)
            )

            return

        print(f"\nConsolidando o ano {ano}...")

        resultado = consolidar_ano(
            config=config,
            ano=ano,
        )

        mostrar_resumo(resultado)

    print("\nGerando o histórico completo...")

    resultado_historico = consolidar_historico(
        config=config,
    )

    mostrar_resumo(
        resultado_historico
    )

    print(
        "\nGerando arquivos finais "
        "pré-processados..."
    )

    resultado_preprocessado = (
        gerar_historico_preprocessado(
            config=config,
            forcar=True,
        )
    )

    mostrar_resumo(
        resultado_preprocessado
    )

    print(
        "\nPrimeira etapa concluída com sucesso."
    )


def processar_uma_competencia() -> None:
    config = carregar_configuracao()

    ano = ler_inteiro(
        mensagem="Ano da competência: ",
        minimo=1900,
        maximo=2100,
    )

    mes = ler_inteiro(
        mensagem="Mês da competência [1-12]: ",
        minimo=1,
        maximo=12,
    )

    manter_temporarios = confirmar(
        "Deseja manter o ZIP e os CSVs temporários?"
    )

    forcar = confirmar(
        "Deseja refazer a competência caso ela já exista?"
    )

    competencia = f"{ano:04d}-{mes:02d}"

    print(f"\nProcessando {competencia}...")

    resultado = processar_competencia(
        config=config,
        ano=ano,
        mes=mes,
        forcar=forcar,
        manter_temporarios=manter_temporarios,
    )

    mostrar_resumo(resultado)


def processar_intervalo_informado() -> None:
    config = carregar_configuracao()

    inicio = ler_competencia(
        "Competência inicial [AAAA-MM]: "
    )

    fim = ler_competencia(
        "Competência final [AAAA-MM]: "
    )

    manter_temporarios = confirmar(
        "Deseja manter os arquivos temporários?"
    )

    forcar = confirmar(
        "Deseja refazer competências já concluídas?"
    )

    falhas = processar_periodo(
        config=config,
        inicio=inicio,
        fim=fim,
        forcar=forcar,
        manter_temporarios=manter_temporarios,
    )

    if falhas:
        print(
            "\nCompetências com erro: "
            + ", ".join(falhas)
        )

    else:
        print("\nIntervalo processado sem falhas.")


def processar_periodo(
    config: Configuracao,
    inicio: str,
    fim: str,
    *,
    forcar: bool = False,
    manter_temporarios: bool = False,
) -> list[str]:
    """
    Processa todas as competências de um intervalo.

    O processamento continua mesmo se uma competência falhar.
    Ao final, retorna a lista de competências com erro.
    """
    falhas: list[str] = []

    for ano, mes in iterar_competencias(
        inicio,
        fim,
    ):
        competencia = f"{ano:04d}-{mes:02d}"

        print(
            "\n"
            + "-" * 72
        )

        print(
            f"Processando competência {competencia}..."
        )

        try:
            resultado = processar_competencia(
                config=config,
                ano=ano,
                mes=mes,
                forcar=forcar,
                manter_temporarios=manter_temporarios,
            )

            quantidade = resultado.get(
                "quantidade_registros_brasil",
                0,
            )

            print(
                f"Competência {competencia} concluída: "
                f"{quantidade} registros."
            )

        except Exception as erro:
            falhas.append(competencia)

            print(
                f"Falha em {competencia}: "
                f"{type(erro).__name__}: {erro}"
            )

    return falhas


def consolidar_um_ano() -> None:
    config = carregar_configuracao()

    ano = ler_inteiro(
        mensagem="Ano que será consolidado: ",
        minimo=config.ano_inicial,
        maximo=config.ano_final,
    )

    forcar = confirmar(
        "Deseja substituir uma consolidação existente?"
    )

    resultado = consolidar_ano(
        config=config,
        ano=ano,
        forcar=forcar,
    )

    mostrar_resumo(resultado)


def consolidar_todos_os_anos() -> None:
    config = carregar_configuracao()

    forcar = confirmar(
        "Deseja substituir consolidações anuais existentes?"
    )

    for ano in range(
        config.ano_inicial,
        config.ano_final + 1,
    ):
        print(f"\nConsolidando o ano {ano}...")

        resultado = consolidar_ano(
            config=config,
            ano=ano,
            forcar=forcar,
        )

        mostrar_resumo(resultado)


def gerar_historico() -> None:
    config = carregar_configuracao()

    forcar = confirmar(
        "Deseja substituir o histórico existente?"
    )

    resultado = consolidar_historico(
        config=config,
        forcar=forcar,
    )

    mostrar_resumo(
        resultado
    )

    print(
        "\nGerando os arquivos finais "
        "pré-processados..."
    )

    resultado_preprocessado = (
        gerar_historico_preprocessado(
            config=config,
            forcar=forcar,
        )
    )

    mostrar_resumo(
        resultado_preprocessado
    )


def gerar_preprocessado() -> None:
    config = carregar_configuracao()

    forcar = confirmar(
        "Deseja substituir os arquivos "
        "pré-processados existentes?"
    )

    resultado = (
        gerar_historico_preprocessado(
            config=config,
            forcar=forcar,
        )
    )

    mostrar_resumo(
        resultado
    )


def validar_configuracoes() -> None:
    config = carregar_configuracao()

    resultado = {
        "status": "ok",
        "competencia_inicial": (
            config.competencia_inicial
        ),
        "competencia_final": (
            config.competencia_final
        ),
        "quantidade_universidades": len(
            config.universidades
        ),
        "quantidade_cargos_alvo": len(
            config.cargos_alvo
        ),
        "arquivo_universidades": str(
            config.raiz
            / "config"
            / "universidades_federais.json"
        ),
    }

    mostrar_resumo(resultado)


def ler_competencia(
    mensagem: str,
) -> str:
    while True:
        valor = input(mensagem).strip()

        try:
            partes = valor.split("-")

            if len(partes) != 2:
                raise ValueError

            ano_texto, mes_texto = partes

            if len(ano_texto) != 4:
                raise ValueError

            ano = int(ano_texto)
            mes = int(mes_texto)

            if not 1 <= mes <= 12:
                raise ValueError

            return f"{ano:04d}-{mes:02d}"

        except ValueError:
            print(
                "Formato inválido. Use AAAA-MM. "
                "Exemplo: 2014-01."
            )


def ler_inteiro(
    mensagem: str,
    *,
    minimo: int,
    maximo: int,
) -> int:
    while True:
        valor = input(mensagem).strip()

        try:
            numero = int(valor)

        except ValueError:
            print("Informe um número inteiro.")
            continue

        if not minimo <= numero <= maximo:
            print(
                f"Informe um valor entre "
                f"{minimo} e {maximo}."
            )
            continue

        return numero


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
            "Resposta inválida. "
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

    except (EOFError, KeyboardInterrupt):
        pass

    