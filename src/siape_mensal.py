import gc
import io
import json
import shutil
import time
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from tqdm import tqdm

from .config import BASE_DIR, UNIVERSIDADES_PATH
from .text_utils import normalizar_texto


# ============================================================
# CONFIGURAÇÕES GERAIS
# ============================================================

BASE_DOWNLOAD_URL = "https://portaldatransparencia.gov.br/download-de-dados/servidores"

DADOS_PORTAL_DIR = BASE_DIR / "dados_portal_transparencia"
ZIPS_DIR = DADOS_PORTAL_DIR / "servidores_siape_zips"
CSV_UTF8_DIR = DADOS_PORTAL_DIR / "servidores_siape_csv_utf8"
PROFESSORES_MENSAIS_DIR = DADOS_PORTAL_DIR / "professores_magisterio_superior_mensal"
LOGS_DIR = DADOS_PORTAL_DIR / "logs"

# ============================================================
# LIMPEZA DE ARQUIVOS INTERMEDIÁRIOS
# ============================================================

# Mantém apenas os CSVs finais de professores por mês/universidade.
LIMPAR_INTERMEDIARIOS_APOS_COMPETENCIA = True

# Se False, não salva log em CSV e remove a pasta logs ao final.
MANTER_LOGS_PIPELINE = False

CSV_ORIGEM_ENCODING = "latin1"
CSV_SAIDA_ENCODING = "utf-8-sig"
CSV_SEP = ";"
CHUNKSIZE = 100_000

TIMEOUT_DOWNLOAD = 120
MAX_TENTATIVAS_DOWNLOAD = 3
TEMPO_ENTRE_DOWNLOADS = 2

HEADERS_DOWNLOAD = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/zip,application/octet-stream,*/*",
}


# Regra conservadora:
# mantém professores permanentes do Magistério Superior.
# Substitutos, visitantes e temporários ficam fora.
CARGOS_MAGISTERIO_SUPERIOR = {
    "PROFESSOR DO MAGISTERIO SUPERIOR",
    "PROFESSOR TITULAR-LIVRE MAG SUPERIOR",
}


# Regra conservadora de vínculo ativo.
# Depois, se houver justificativa, você pode ampliar.
SITUACOES_VINCULO_ATIVAS = {
    "ATIVO PERMANENTE",
}


COLUNAS_CADASTRO_USADAS = [
    "Id_SERVIDOR_PORTAL",
    "NOME",
    "CPF",
    "MATRICULA",
    "DESCRICAO_CARGO",
    "CLASSE_CARGO",
    "REFERENCIA_CARGO",
    "PADRAO_CARGO",
    "NIVEL_CARGO",
    "COD_UORG_LOTACAO",
    "UORG_LOTACAO",
    "COD_ORG_LOTACAO",
    "ORG_LOTACAO",
    "COD_ORGSUP_LOTACAO",
    "ORGSUP_LOTACAO",
    "COD_UORG_EXERCICIO",
    "UORG_EXERCICIO",
    "COD_ORG_EXERCICIO",
    "ORG_EXERCICIO",
    "COD_ORGSUP_EXERCICIO",
    "ORGSUP_EXERCICIO",
    "COD_TIPO_VINCULO",
    "TIPO_VINCULO",
    "SITUACAO_VINCULO",
    "DATA_INICIO_AFASTAMENTO",
    "DATA_TERMINO_AFASTAMENTO",
    "REGIME_JURIDICO",
    "JORNADA_DE_TRABALHO",
    "DATA_INGRESSO_CARGOFUNCAO",
    "DATA_NOMEACAO_CARGOFUNCAO",
    "DATA_INGRESSO_ORGAO",
    "DOCUMENTO_INGRESSO_SERVICOPUBLICO",
    "DATA_DIPLOMA_INGRESSO_SERVICOPUBLICO",
    "DIPLOMA_INGRESSO_CARGOFUNCAO",
    "DIPLOMA_INGRESSO_ORGAO",
    "DIPLOMA_INGRESSO_SERVICOPUBLICO",
    "UF_EXERCICIO",
]


COLUNAS_REMUNERACAO_USADAS = [
    "ANO",
    "MES",
    "Id_SERVIDOR_PORTAL",
]


ORDEM_COLUNAS_SAIDA = [
    "ano",
    "mes",
    "competencia",
    "_sigla_universidade",
    "_nome_universidade",
    "_estado",
    "_codigo_universidade_detectado",
    "_tipo_match_universidade",
    "tem_remuneracao_mes",
    "Id_SERVIDOR_PORTAL",
    "NOME",
    "CPF",
    "MATRICULA",
    "DESCRICAO_CARGO",
    "SITUACAO_VINCULO",
    "TIPO_VINCULO",
    "JORNADA_DE_TRABALHO",
    "REGIME_JURIDICO",
    "COD_ORG_EXERCICIO",
    "ORG_EXERCICIO",
    "COD_ORGSUP_EXERCICIO",
    "ORGSUP_EXERCICIO",
    "COD_ORG_LOTACAO",
    "ORG_LOTACAO",
    "COD_ORGSUP_LOTACAO",
    "ORGSUP_LOTACAO",
    "COD_UORG_EXERCICIO",
    "UORG_EXERCICIO",
    "COD_UORG_LOTACAO",
    "UORG_LOTACAO",
    "DATA_INGRESSO_CARGOFUNCAO",
    "DATA_NOMEACAO_CARGOFUNCAO",
    "DATA_INGRESSO_ORGAO",
    "DATA_INICIO_AFASTAMENTO",
    "DATA_TERMINO_AFASTAMENTO",
    "UF_EXERCICIO",
    "_chave_mensal",
    "_schema",
]


def garantir_pastas(criar_logs=False):
    pastas = [
        ZIPS_DIR,
        CSV_UTF8_DIR,
        PROFESSORES_MENSAIS_DIR,
    ]

    if criar_logs or MANTER_LOGS_PIPELINE:
        pastas.append(LOGS_DIR)

    for pasta in pastas:
        pasta.mkdir(parents=True, exist_ok=True)


def gerar_competencias(ano_inicial, mes_inicial, ano_final, mes_final):
    competencias = []
    ano = ano_inicial
    mes = mes_inicial

    while (ano < ano_final) or (ano == ano_final and mes <= mes_final):
        competencias.append(f"{ano}{mes:02d}")

        mes += 1
        if mes == 13:
            mes = 1
            ano += 1

    return competencias


def ano_mes_de_competencia(competencia):
    competencia = str(competencia)
    return competencia[:4], competencia[4:6]


def caminho_zip_competencia(competencia):
    return ZIPS_DIR / f"{competencia}_Servidores_SIAPE.zip"


def zip_valido(caminho_zip: Path) -> bool:
    return (
        caminho_zip.exists()
        and caminho_zip.stat().st_size > 0
        and zipfile.is_zipfile(caminho_zip)
    )


def apagar_arquivo_permanente(caminho):
    """
    Remove arquivo diretamente do sistema.
    Não envia para a lixeira.
    """

    caminho = Path(caminho)

    if caminho.exists() and caminho.is_file():
        tamanho = caminho.stat().st_size
        caminho.unlink()

        return {
            "arquivo": str(caminho),
            "tipo": "arquivo",
            "tamanho_bytes_removido": tamanho,
            "status": "removido",
        }

    return {
        "arquivo": str(caminho),
        "tipo": "arquivo",
        "tamanho_bytes_removido": 0,
        "status": "nao_existia",
    }


def apagar_pasta_permanente(caminho):
    """
    Remove pasta e todo seu conteúdo diretamente.
    Não envia para a lixeira.
    """

    caminho = Path(caminho)

    if caminho.exists() and caminho.is_dir():
        shutil.rmtree(caminho)

        return {
            "arquivo": str(caminho),
            "tipo": "pasta",
            "tamanho_bytes_removido": "",
            "status": "pasta_removida",
        }

    return {
        "arquivo": str(caminho),
        "tipo": "pasta",
        "tamanho_bytes_removido": "",
        "status": "pasta_nao_existia",
    }


def remover_pasta_se_vazia(caminho):
    caminho = Path(caminho)

    if caminho.exists() and caminho.is_dir():
        try:
            caminho.rmdir()

            return {
                "arquivo": str(caminho),
                "tipo": "pasta",
                "tamanho_bytes_removido": "",
                "status": "pasta_vazia_removida",
            }

        except OSError:
            return {
                "arquivo": str(caminho),
                "tipo": "pasta",
                "tamanho_bytes_removido": "",
                "status": "pasta_nao_estava_vazia",
            }

    return {
        "arquivo": str(caminho),
        "tipo": "pasta",
        "tamanho_bytes_removido": "",
        "status": "pasta_nao_existia",
    }


def limpar_intermediarios_competencia(competencia):
    """
    Remove os arquivos intermediários de uma competência mensal.

    Remove:
    - ZIP baixado;
    - ZIP .part, se existir;
    - Cadastro UTF-8 temporário;
    - Remuneração UTF-8 temporária;
    - arquivos .part desses CSVs, se existirem;
    - pastas vazias de ano/mês.
    """

    ano, mes = ano_mes_de_competencia(competencia)

    caminhos = [
        caminho_zip_competencia(competencia),
        ZIPS_DIR / f"{competencia}_Servidores_SIAPE.zip.part",

        caminho_csv_utf8(competencia, "Cadastro"),
        caminho_csv_utf8(competencia, "Cadastro").with_suffix(".csv.part"),

        caminho_csv_utf8(competencia, "Remuneracao"),
        caminho_csv_utf8(competencia, "Remuneracao").with_suffix(".csv.part"),
    ]

    resultados = []

    for caminho in caminhos:
        resultados.append(apagar_arquivo_permanente(caminho))

    # Remove pastas intermediárias vazias.
    resultados.append(remover_pasta_se_vazia(CSV_UTF8_DIR / ano / mes))
    resultados.append(remover_pasta_se_vazia(CSV_UTF8_DIR / ano))
    resultados.append(remover_pasta_se_vazia(CSV_UTF8_DIR))
    resultados.append(remover_pasta_se_vazia(ZIPS_DIR))

    return resultados


def limpar_pastas_intermediarias_finais():
    """
    Limpeza final após processar todas as competências.
    Mantém apenas a pasta professores_magisterio_superior_mensal.
    """

    resultados = []

    resultados.append(apagar_pasta_permanente(ZIPS_DIR))
    resultados.append(apagar_pasta_permanente(CSV_UTF8_DIR))

    if not MANTER_LOGS_PIPELINE:
        resultados.append(apagar_pasta_permanente(LOGS_DIR))

    return resultados


def baixar_zip_competencia(competencia):
    garantir_pastas()

    caminho_final = caminho_zip_competencia(competencia)
    caminho_temp = ZIPS_DIR / f"{competencia}_Servidores_SIAPE.zip.part"
    url = f"{BASE_DOWNLOAD_URL}/{competencia}_Servidores_SIAPE"

    if zip_valido(caminho_final):
        return {
            "competencia": competencia,
            "etapa": "download",
            "status": "ja_existe_zip_valido",
            "arquivo": str(caminho_final),
            "tamanho_bytes": caminho_final.stat().st_size,
            "erro": "",
        }

    if caminho_temp.exists():
        caminho_temp.unlink()

    for tentativa in range(1, MAX_TENTATIVAS_DOWNLOAD + 1):
        try:
            with requests.get(
                url,
                headers=HEADERS_DOWNLOAD,
                stream=True,
                timeout=TIMEOUT_DOWNLOAD,
            ) as resposta:
                if resposta.status_code != 200:
                    raise RuntimeError(
                        f"HTTP {resposta.status_code} | "
                        f"{resposta.headers.get('Content-Type', '')}"
                    )

                total = int(resposta.headers.get("Content-Length", 0))

                with open(caminho_temp, "wb") as f:
                    barra = tqdm(
                        total=total,
                        unit="B",
                        unit_scale=True,
                        desc=f"Baixando {competencia}",
                        dynamic_ncols=True,
                    )

                    for bloco in resposta.iter_content(chunk_size=1024 * 1024):
                        if bloco:
                            f.write(bloco)
                            barra.update(len(bloco))

                    barra.close()

            if not zip_valido(caminho_temp):
                raise RuntimeError("arquivo baixado não é ZIP válido")

            caminho_temp.replace(caminho_final)

            return {
                "competencia": competencia,
                "etapa": "download",
                "status": "baixado_com_sucesso",
                "arquivo": str(caminho_final),
                "tamanho_bytes": caminho_final.stat().st_size,
                "erro": "",
            }

        except Exception as erro:
            if caminho_temp.exists():
                caminho_temp.unlink()

            if tentativa < MAX_TENTATIVAS_DOWNLOAD:
                print(
                    f"[AVISO] Falha ao baixar {competencia}. "
                    f"Tentativa {tentativa}/{MAX_TENTATIVAS_DOWNLOAD}: {erro}"
                )
                time.sleep(5)
            else:
                return {
                    "competencia": competencia,
                    "etapa": "download",
                    "status": "erro",
                    "arquivo": str(caminho_final),
                    "tamanho_bytes": 0,
                    "erro": repr(erro),
                }


def caminho_csv_utf8(competencia, tipo_csv):
    ano, mes = ano_mes_de_competencia(competencia)
    pasta = CSV_UTF8_DIR / ano / mes
    return pasta / f"{competencia}_{tipo_csv}_utf8.csv"


def converter_csv_do_zip_para_utf8(competencia, tipo_csv, forcar=False):
    """
    Extrai um CSV do ZIP mensal e grava uma versão descompactada em UTF-8.

    Atenção:
    - não usa pandas para converter;
    - apenas recodifica latin1 -> utf-8-sig;
    - isso consome menos memória e é mais rápido.

    tipo_csv esperado:
    - Cadastro
    - Remuneracao
    """

    garantir_pastas()

    caminho_zip = caminho_zip_competencia(competencia)

    if not zip_valido(caminho_zip):
        raise FileNotFoundError(f"ZIP ausente ou inválido: {caminho_zip}")

    arquivo_interno = f"{competencia}_{tipo_csv}.csv"
    saida = caminho_csv_utf8(competencia, tipo_csv)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida_temp = saida.with_suffix(saida.suffix + ".part")

    if saida.exists() and saida.stat().st_size > 0 and not forcar:
        return {
            "competencia": competencia,
            "etapa": f"converter_{tipo_csv}",
            "status": "ja_existe_csv_utf8",
            "arquivo": str(saida),
            "tamanho_bytes": saida.stat().st_size,
            "erro": "",
        }

    if saida_temp.exists():
        saida_temp.unlink()

    try:
        with zipfile.ZipFile(caminho_zip) as z:
            nomes = set(z.namelist())

            if arquivo_interno not in nomes:
                raise FileNotFoundError(
                    f"{arquivo_interno} não encontrado dentro de {caminho_zip.name}"
                )

            with z.open(arquivo_interno, "r") as origem_binaria, open(
                saida_temp,
                "w",
                encoding=CSV_SAIDA_ENCODING,
                newline="",
            ) as destino:
                origem_texto = io.TextIOWrapper(
                    origem_binaria,
                    encoding=CSV_ORIGEM_ENCODING,
                    errors="replace",
                    newline="",
                )

                shutil.copyfileobj(
                    origem_texto,
                    destino,
                    length=1024 * 1024,
                )

        saida_temp.replace(saida)

        return {
            "competencia": competencia,
            "etapa": f"converter_{tipo_csv}",
            "status": "convertido_com_sucesso",
            "arquivo": str(saida),
            "tamanho_bytes": saida.stat().st_size,
            "erro": "",
        }

    except Exception as erro:
        if saida_temp.exists():
            saida_temp.unlink()

        return {
            "competencia": competencia,
            "etapa": f"converter_{tipo_csv}",
            "status": "erro",
            "arquivo": str(saida),
            "tamanho_bytes": 0,
            "erro": repr(erro),
        }


def carregar_universidades_sudeste():
    with open(UNIVERSIDADES_PATH, "r", encoding="utf-8") as f:
        universidades = json.load(f)

    universidades_validas = []

    for universidade in universidades:
        if universidade.get("incluir", True) is False:
            continue

        if not universidade.get("codigo_orgao_siape"):
            continue

        universidades_validas.append(universidade)

    return universidades_validas


def normalizar_codigo(valor):
    if pd.isna(valor):
        return ""

    texto = str(valor).strip()

    if texto.endswith(".0"):
        texto = texto[:-2]

    return texto


def montar_mapa_universidades(universidades):
    return {
        normalizar_codigo(u["codigo_orgao_siape"]): u
        for u in universidades
    }


def obter_ids_com_remuneracao(competencia):
    caminho_remuneracao = caminho_csv_utf8(competencia, "Remuneracao")

    if not caminho_remuneracao.exists():
        raise FileNotFoundError(
            f"CSV de remuneração não encontrado: {caminho_remuneracao}"
        )

    ano, mes = ano_mes_de_competencia(competencia)
    ids = set()

    for chunk in pd.read_csv(
        caminho_remuneracao,
        sep=CSV_SEP,
        encoding=CSV_SAIDA_ENCODING,
        dtype=str,
        usecols=COLUNAS_REMUNERACAO_USADAS,
        chunksize=CHUNKSIZE,
        low_memory=False,
    ):
        mask = (
            chunk["ANO"].astype(str).str.strip().eq(ano)
            & chunk["MES"].astype(str).str.zfill(2).eq(mes)
        )

        ids.update(
            chunk.loc[mask, "Id_SERVIDOR_PORTAL"]
            .dropna()
            .astype(str)
            .str.strip()
            .tolist()
        )

    return ids


def selecionar_colunas_existentes(chunk, colunas_desejadas):
    colunas = [c for c in colunas_desejadas if c in chunk.columns]
    return chunk[colunas].copy()


def filtrar_professores_cadastro(competencia, ids_com_remuneracao, universidades):
    caminho_cadastro = caminho_csv_utf8(competencia, "Cadastro")

    if not caminho_cadastro.exists():
        raise FileNotFoundError(
            f"CSV de cadastro não encontrado: {caminho_cadastro}"
        )

    ano, mes = ano_mes_de_competencia(competencia)
    mapa_universidades = montar_mapa_universidades(universidades)
    codigos_universidades = set(mapa_universidades.keys())

    cargos_alvo_norm = {
        normalizar_texto(c)
        for c in CARGOS_MAGISTERIO_SUPERIOR
    }

    situacoes_ativas_norm = {
        normalizar_texto(s)
        for s in SITUACOES_VINCULO_ATIVAS
    }

    partes = []

    for chunk in pd.read_csv(
        caminho_cadastro,
        sep=CSV_SEP,
        encoding=CSV_SAIDA_ENCODING,
        dtype=str,
        usecols=lambda c: c in COLUNAS_CADASTRO_USADAS,
        chunksize=CHUNKSIZE,
        low_memory=False,
    ):
        chunk = selecionar_colunas_existentes(
            chunk,
            COLUNAS_CADASTRO_USADAS,
        )

        for coluna in COLUNAS_CADASTRO_USADAS:
            if coluna not in chunk.columns:
                chunk[coluna] = None

        ids_cadastro = chunk["Id_SERVIDOR_PORTAL"].astype(str).str.strip()
        cargos = chunk["DESCRICAO_CARGO"].map(normalizar_texto)
        situacoes = chunk["SITUACAO_VINCULO"].map(normalizar_texto)
        cod_exercicio = chunk["COD_ORG_EXERCICIO"].map(normalizar_codigo)
        cod_lotacao = chunk["COD_ORG_LOTACAO"].map(normalizar_codigo)

        mask_cargo = cargos.isin(cargos_alvo_norm)
        mask_situacao = situacoes.isin(situacoes_ativas_norm)
        mask_remuneracao = ids_cadastro.isin(ids_com_remuneracao)

        mask_exercicio = cod_exercicio.isin(codigos_universidades)
        mask_lotacao = cod_lotacao.isin(codigos_universidades)
        mask_universidade = mask_exercicio | mask_lotacao

        mask_final = (
            mask_cargo
            & mask_situacao
            & mask_remuneracao
            & mask_universidade
        )

        if not mask_final.any():
            continue

        selecionado = chunk.loc[mask_final].copy()

        cod_exercicio_sel = cod_exercicio.loc[mask_final]
        cod_lotacao_sel = cod_lotacao.loc[mask_final]
        mask_exercicio_sel = cod_exercicio_sel.isin(codigos_universidades)

        codigo_detectado = cod_exercicio_sel.where(
            mask_exercicio_sel,
            cod_lotacao_sel,
        )

        tipo_match = pd.Series(
            [
                "exercicio" if valor else "lotacao"
                for valor in mask_exercicio_sel.tolist()
            ],
            index=selecionado.index,
        )

        selecionado["ano"] = ano
        selecionado["mes"] = mes
        selecionado["competencia"] = competencia
        selecionado["tem_remuneracao_mes"] = True
        selecionado["_codigo_universidade_detectado"] = codigo_detectado.values
        selecionado["_tipo_match_universidade"] = tipo_match.values

        selecionado["_sigla_universidade"] = selecionado[
            "_codigo_universidade_detectado"
        ].map(
            lambda c: mapa_universidades
            .get(normalizar_codigo(c), {})
            .get("sigla")
        )

        selecionado["_nome_universidade"] = selecionado[
            "_codigo_universidade_detectado"
        ].map(
            lambda c: mapa_universidades
            .get(normalizar_codigo(c), {})
            .get("nome_oficial")
        )

        selecionado["_estado"] = selecionado[
            "_codigo_universidade_detectado"
        ].map(
            lambda c: mapa_universidades
            .get(normalizar_codigo(c), {})
            .get("estado")
        )

        selecionado["_chave_mensal"] = (
            selecionado["competencia"].astype(str)
            + "|"
            + selecionado["_codigo_universidade_detectado"].astype(str)
            + "|"
            + selecionado["Id_SERVIDOR_PORTAL"].astype(str).str.strip()
            + "|"
            + selecionado["MATRICULA"].fillna("").astype(str).str.strip()
        )

        selecionado["_schema"] = "professores_magisterio_superior_mensal_v1"

        partes.append(selecionado)

    if not partes:
        return pd.DataFrame(columns=ORDEM_COLUNAS_SAIDA)

    df = pd.concat(partes, ignore_index=True)

    df = df.drop_duplicates(
        subset=["_chave_mensal"]
    )

    colunas_ordenadas = [
        coluna
        for coluna in ORDEM_COLUNAS_SAIDA
        if coluna in df.columns
    ]

    colunas_restantes = [
        coluna
        for coluna in df.columns
        if coluna not in colunas_ordenadas
    ]

    df = df[colunas_ordenadas + colunas_restantes]

    return df


def caminho_saida_universidade(competencia, sigla):
    ano, mes = ano_mes_de_competencia(competencia)
    pasta = PROFESSORES_MENSAIS_DIR / ano / mes
    return pasta / f"{sigla}_professores_magisterio_superior_{ano}_{mes}.csv"


def salvar_professores_por_universidade(df_professores, competencia, universidades):
    ano, mes = ano_mes_de_competencia(competencia)
    pasta = PROFESSORES_MENSAIS_DIR / ano / mes
    pasta.mkdir(parents=True, exist_ok=True)

    caminhos = []

    for universidade in universidades:
        sigla = universidade["sigla"]
        caminho = caminho_saida_universidade(competencia, sigla)

        if df_professores.empty:
            df_uni = pd.DataFrame(columns=ORDEM_COLUNAS_SAIDA)
        else:
            df_uni = df_professores[
                df_professores["_sigla_universidade"]
                .astype(str)
                .str.upper()
                .eq(sigla.upper())
            ].copy()

        df_uni.to_csv(
            caminho,
            sep=CSV_SEP,
            index=False,
            encoding=CSV_SAIDA_ENCODING,
            lineterminator="\n",
        )

        caminhos.append({
            "sigla": sigla,
            "arquivo": str(caminho),
            "linhas": len(df_uni),
        })

    caminho_geral = pasta / f"professores_magisterio_superior_{competencia}_geral.csv"

    df_professores.to_csv(
        caminho_geral,
        sep=CSV_SEP,
        index=False,
        encoding=CSV_SAIDA_ENCODING,
        lineterminator="\n",
    )

    caminhos.append({
        "sigla": "GERAL",
        "arquivo": str(caminho_geral),
        "linhas": len(df_professores),
    })

    return caminhos


def processar_competencia(
    competencia,
    baixar=True,
    forcar_conversao=False,
    limpar_intermediarios=LIMPAR_INTERMEDIARIOS_APOS_COMPETENCIA,
):
    garantir_pastas()

    universidades = carregar_universidades_sudeste()
    resultados = []

    print("\n" + "=" * 80)
    print(f"Processando competência {competencia}")
    print("=" * 80)

    if baixar:
        resultado_download = baixar_zip_competencia(competencia)
        resultados.append(resultado_download)

        if resultado_download["status"] == "erro":
            return resultados

        time.sleep(TEMPO_ENTRE_DOWNLOADS)

    for tipo_csv in ["Cadastro", "Remuneracao"]:
        resultado_conversao = converter_csv_do_zip_para_utf8(
            competencia=competencia,
            tipo_csv=tipo_csv,
            forcar=forcar_conversao,
        )

        resultados.append(resultado_conversao)

        if resultado_conversao["status"] == "erro":
            return resultados

    ids_com_remuneracao = obter_ids_com_remuneracao(competencia)

    df_professores = filtrar_professores_cadastro(
        competencia=competencia,
        ids_com_remuneracao=ids_com_remuneracao,
        universidades=universidades,
    )

    arquivos = salvar_professores_por_universidade(
        df_professores=df_professores,
        competencia=competencia,
        universidades=universidades,
    )

    for item in arquivos:
        caminho_arquivo = Path(item["arquivo"])

        resultados.append({
            "competencia": competencia,
            "etapa": "salvar_professores",
            "status": "salvo" if caminho_arquivo.exists() else "erro",
            "arquivo": item["arquivo"],
            "tamanho_bytes": caminho_arquivo.stat().st_size if caminho_arquivo.exists() else 0,
            "linhas": item["linhas"],
            "sigla": item["sigla"],
            "erro": "" if caminho_arquivo.exists() else "arquivo_final_nao_foi_criado",
        })

    print(f"Professores filtrados na competência {competencia}: {len(df_professores)}")

    if not df_professores.empty:
        print(
            df_professores["_sigla_universidade"]
            .value_counts(dropna=False)
            .sort_index()
        )

    # Só limpa se o arquivo geral mensal tiver sido salvo.
    ano, mes = ano_mes_de_competencia(competencia)
    caminho_geral = (
        PROFESSORES_MENSAIS_DIR
        / ano
        / mes
        / f"professores_magisterio_superior_{competencia}_geral.csv"
    )

    processamento_ok = caminho_geral.exists() and caminho_geral.stat().st_size > 0

    # Libera referências grandes antes de tentar apagar arquivos no Windows.
    del ids_com_remuneracao
    del df_professores
    gc.collect()

    if limpar_intermediarios and processamento_ok:
        print(f"Limpando arquivos intermediários da competência {competencia}...")

        resultados_limpeza = limpar_intermediarios_competencia(competencia)

        for item in resultados_limpeza:
            resultados.append({
                "competencia": competencia,
                "etapa": "limpeza_intermediarios",
                "status": item["status"],
                "arquivo": item["arquivo"],
                "tamanho_bytes": item["tamanho_bytes_removido"],
                "linhas": "",
                "sigla": "",
                "erro": "",
            })

    elif limpar_intermediarios and not processamento_ok:
        print(
            f"[AVISO] Intermediários de {competencia} não foram apagados, "
            "porque o CSV geral final não foi validado."
        )

    return resultados


def salvar_log_pipeline(resultados):
    garantir_pastas()

    agora = datetime.now().strftime("%Y%m%d_%H%M%S")
    caminho_log = LOGS_DIR / f"log_pipeline_siape_mensal_{agora}.csv"

    df_log = pd.DataFrame(resultados)

    df_log.to_csv(
        caminho_log,
        sep=CSV_SEP,
        index=False,
        encoding=CSV_SAIDA_ENCODING,
        lineterminator="\n",
    )

    return caminho_log


def executar_pipeline_siape_mensal(
    ano_inicial=2015,
    mes_inicial=1,
    ano_final=2025,
    mes_final=12,
    baixar=True,
    forcar_conversao=False,
    limpar_intermediarios=LIMPAR_INTERMEDIARIOS_APOS_COMPETENCIA,
):
    garantir_pastas()

    competencias = gerar_competencias(
        ano_inicial=ano_inicial,
        mes_inicial=mes_inicial,
        ano_final=ano_final,
        mes_final=mes_final,
    )

    print("=" * 80)
    print("Pipeline mensal SIAPE | Cadastro + Remuneração")
    print("=" * 80)
    print(f"Competências: {competencias[0]} até {competencias[-1]}")
    print(f"Total de competências: {len(competencias)}")
    print(f"Zips temporários: {ZIPS_DIR}")
    print(f"CSVs UTF-8 temporários: {CSV_UTF8_DIR}")
    print(f"Saída final mensal por universidade: {PROFESSORES_MENSAIS_DIR}")
    print(f"Limpeza automática: {limpar_intermediarios}")
    print("=" * 80)

    resultados = []

    for competencia in competencias:
        resultados_competencia = processar_competencia(
            competencia=competencia,
            baixar=baixar,
            forcar_conversao=forcar_conversao,
            limpar_intermediarios=limpar_intermediarios,
        )

        resultados.extend(resultados_competencia)

    df_log = pd.DataFrame(resultados)

    caminho_log = None

    if MANTER_LOGS_PIPELINE:
        caminho_log = salvar_log_pipeline(resultados)

    if limpar_intermediarios:
        print("\nExecutando limpeza final das pastas intermediárias...")

        resultados_limpeza_final = limpar_pastas_intermediarias_finais()

        for item in resultados_limpeza_final:
            print(f"{item['status']} | {item['arquivo']}")

    print("\n" + "=" * 80)
    print("Resumo final do pipeline")
    print("=" * 80)

    if not df_log.empty and {"etapa", "status"}.issubset(df_log.columns):
        print(df_log.groupby(["etapa", "status"]).size())

    if caminho_log:
        print(f"Log salvo em: {caminho_log}")
    else:
        print("Log em CSV não foi salvo, conforme configuração MANTER_LOGS_PIPELINE=False.")

    print(f"Arquivos finais preservados em: {PROFESSORES_MENSAIS_DIR}")
    print("=" * 80)

    return df_log


if __name__ == "__main__":
    executar_pipeline_siape_mensal()