from src.io_utils import carregar_universidades

from src.siape_mensal import (
    executar_pipeline_siape_mensal,
    processar_competencia,
)

from src.periodos_ativos import executar_pipeline_periodos_ativos


def listar_universidades():
    universidades = carregar_universidades()

    print("\nUniversidades disponíveis:")
    print("-" * 80)

    for i, universidade in enumerate(universidades, start=1):
        print(
            f"{i:02d} - {universidade['sigla']} | "
            f"{universidade['nome_oficial']} | "
            f"{universidade['estado']} | "
            f"SIAPE: {universidade['codigo_orgao_siape']}"
        )

    print("-" * 80)

    return universidades


def pedir_competencia():
    competencia = input(
        "Digite a competência no formato AAAAMM. Exemplo: 201501: "
    ).strip()

    if len(competencia) != 6 or not competencia.isdigit():
        print("Competência inválida.")
        return None

    mes = int(competencia[4:6])

    if mes < 1 or mes > 12:
        print("Mês inválido.")
        return None

    return competencia


def menu():
    while True:
        print("\n" + "=" * 80)
        print("RC-UF-SUDESTE | Pipeline SIAPE mensal")
        print("=" * 80)
        print("1 - Listar universidades disponíveis")
        print("2 - Processar UMA competência SIAPE")
        print("3 - Processar SIAPE mensal de 2015/01 até 2025/12")
        print("4 - Gerar períodos ativos por professor e universidade")
        print("0 - Sair")
        print("=" * 80)

        opcao = input("Escolha uma opção: ").strip()

        if opcao == "1":
            listar_universidades()

        elif opcao == "2":
            competencia = pedir_competencia()

            if competencia is None:
                continue

            processar_competencia(
                competencia=competencia,
                baixar=True,
                forcar_conversao=False,
                limpar_intermediarios=True,
            )

        elif opcao == "3":
            executar_pipeline_siape_mensal(
                ano_inicial=2015,
                mes_inicial=1,
                ano_final=2025,
                mes_final=12,
                baixar=True,
                forcar_conversao=False,
                limpar_intermediarios=True,
            )
        
        elif opcao == "4":
            executar_pipeline_periodos_ativos()

        elif opcao == "0":
            print("Encerrando.")
            break

        else:
            print("Opção inválida.")


if __name__ == "__main__":
    menu()