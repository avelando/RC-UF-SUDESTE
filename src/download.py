from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path, PurePosixPath

import requests

from .configuracao import Configuracao


class ErroDownload(RuntimeError):
    pass


def baixar_competencia(
    config: Configuracao,
    ano: int,
    mes: int,
    forcar: bool = False,
) -> Path:
    competencia = f"{ano:04d}{mes:02d}"

    pasta = (
        config.pasta_trabalho
        / f"competencia={ano:04d}-{mes:02d}"
        / "download"
    )

    pasta.mkdir(
        parents=True,
        exist_ok=True,
    )

    destino = (
        pasta
        / f"{competencia}_Servidores_SIAPE.zip"
    )

    if destino.exists() and not forcar:
        _validar_zip(destino)
        return destino

    url = config.url_download.format(
        competencia=competencia
    )

    temporario = destino.with_suffix(
        destino.suffix + ".part"
    )

    temporario.unlink(missing_ok=True)

    ultimo_erro: Exception | None = None

    cabecalhos = {
        "User-Agent": (
            "Mozilla/5.0 "
            "(compatible; "
            "PesquisaProfessoresUniversidadesFederais/1.0; "
            "+dados-abertos)"
        ),
        "Accept": (
            "application/zip,"
            "application/octet-stream,"
            "*/*"
        ),
    }

    for tentativa in range(
        1,
        config.tentativas_download + 1,
    ):
        try:
            with requests.get(
                url,
                stream=True,
                timeout=(
                    30,
                    config.timeout_segundos,
                ),
                allow_redirects=True,
                headers=cabecalhos,
            ) as resposta:
                resposta.raise_for_status()

                with temporario.open("wb") as arquivo:
                    for bloco in resposta.iter_content(
                        chunk_size=(
                            config.chunk_download_bytes
                        )
                    ):
                        if bloco:
                            arquivo.write(bloco)

            _validar_zip(temporario)

            temporario.replace(destino)

            return destino

        except (
            requests.RequestException,
            OSError,
            zipfile.BadZipFile,
            ErroDownload,
        ) as erro:
            ultimo_erro = erro

            temporario.unlink(missing_ok=True)

            if tentativa < config.tentativas_download:
                time.sleep(
                    min(2 ** tentativa, 30)
                )

    raise ErroDownload(
        f"Falha ao baixar a competência "
        f"{ano:04d}-{mes:02d} após "
        f"{config.tentativas_download} tentativas. "
        f"URL: {url}. "
        f"Erro: {ultimo_erro}"
    )


def _validar_zip(
    caminho: Path,
) -> None:
    if (
        not caminho.exists()
        or caminho.stat().st_size < 100
    ):
        raise ErroDownload(
            f"Arquivo inexistente ou pequeno demais: "
            f"{caminho}"
        )

    if not zipfile.is_zipfile(caminho):
        inicio = caminho.read_bytes()[:200]

        raise ErroDownload(
            "A resposta recebida não é um ZIP válido. "
            "O Portal pode ter alterado a URL ou "
            "retornado uma página de erro. "
            f"Início do conteúdo: {inicio!r}"
        )

    with zipfile.ZipFile(caminho) as zip_ref:
        nomes = [
            nome
            for nome in zip_ref.namelist()
            if not nome.endswith("/")
        ]

        if not nomes:
            raise ErroDownload(
                f"O ZIP está vazio: {caminho}"
            )

        arquivo_ruim = zip_ref.testzip()

        if arquivo_ruim:
            raise ErroDownload(
                "Arquivo corrompido dentro do ZIP: "
                f"{arquivo_ruim}"
            )


def extrair_arquivos_necessarios(
    config: Configuracao,
    zip_path: Path,
    ano: int,
    mes: int,
    forcar: bool = False,
) -> dict[str, object]:
    pasta = (
        config.pasta_trabalho
        / f"competencia={ano:04d}-{mes:02d}"
        / "extraido"
    )

    if forcar and pasta.exists():
        shutil.rmtree(pasta)

    pasta.mkdir(
        parents=True,
        exist_ok=True,
    )

    with zipfile.ZipFile(zip_path) as zip_ref:
        nomes = [
            nome
            for nome in zip_ref.namelist()
            if not nome.endswith("/")
        ]

        cadastro_nome = _escolher_csv(
            nomes,
            tipo="cadastro",
        )

        remuneracao_nome = (
            _escolher_csv(
                nomes,
                tipo="remuneracao",
                obrigatorio=False,
            )
            if config.incluir_remuneracao
            else None
        )

        resultado: dict[str, object] = {
            "cadastro": _extrair_seguro(
                zip_ref,
                cadastro_nome,
                pasta,
            ),
            "remuneracao": None,
            "complementares": [],
        }

        if remuneracao_nome:
            resultado["remuneracao"] = (
                _extrair_seguro(
                    zip_ref,
                    remuneracao_nome,
                    pasta,
                )
            )

        if config.incluir_arquivos_complementares:
            ignorados = {
                cadastro_nome,
                remuneracao_nome,
            }

            complementares: list[Path] = []

            for nome in nomes:
                base = PurePosixPath(
                    nome
                ).name.lower()

                if nome in ignorados:
                    continue

                if not base.endswith(".csv"):
                    continue

                if any(
                    termo in base
                    for termo in (
                        "pension",
                        "aposent",
                        "militar",
                        "bacen",
                    )
                ):
                    continue

                complementares.append(
                    _extrair_seguro(
                        zip_ref,
                        nome,
                        pasta,
                    )
                )

            resultado["complementares"] = (
                complementares
            )

        return resultado


def _escolher_csv(
    nomes: list[str],
    tipo: str,
    obrigatorio: bool = True,
) -> str | None:
    candidatos: list[str] = []

    for nome in nomes:
        base = PurePosixPath(
            nome
        ).name.lower()

        if not base.endswith(".csv"):
            continue

        encontrou_tipo = tipo in base

        if (
            tipo == "remuneracao"
            and "remunera" in base
        ):
            encontrou_tipo = True

        if not encontrou_tipo:
            continue

        if any(
            termo in base
            for termo in (
                "pension",
                "aposent",
                "militar",
                "bacen",
            )
        ):
            continue

        candidatos.append(nome)

    if not candidatos:
        if obrigatorio:
            raise FileNotFoundError(
                f"Nenhum CSV de {tipo} de servidores "
                "ativos foi encontrado no ZIP. "
                f"Arquivos disponíveis: {nomes}"
            )

        return None

    candidatos.sort(
        key=lambda nome: (
            len(PurePosixPath(nome).name),
            nome,
        )
    )

    return candidatos[0]


def _extrair_seguro(
    zip_ref: zipfile.ZipFile,
    nome: str,
    pasta: Path,
) -> Path:
    nome_base = PurePosixPath(nome).name
    destino = pasta / nome_base

    if (
        destino.exists()
        and destino.stat().st_size > 0
    ):
        return destino

    with (
        zip_ref.open(nome) as origem,
        destino.open("wb") as saida,
    ):
        shutil.copyfileobj(
            origem,
            saida,
            length=1024 * 1024,
        )

    return destino


def limpar_temporarios_competencia(
    config: Configuracao,
    ano: int,
    mes: int,
) -> None:
    pasta = (
        config.pasta_trabalho
        / f"competencia={ano:04d}-{mes:02d}"
    )

    if pasta.exists():
        shutil.rmtree(pasta)

        