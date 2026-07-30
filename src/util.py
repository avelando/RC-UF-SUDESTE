from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO


REGIOES_SLUG = {
    "CENTRO-OESTE": "centro_oeste",
    "NORDESTE": "nordeste",
    "NORTE": "norte",
    "SUDESTE": "sudeste",
    "SUL": "sul",
}


def sem_acentos(valor: str) -> str:
    return "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", valor)
        if not unicodedata.combining(caractere)
    )


def normalizar_texto(valor: Any) -> str:
    if valor is None:
        return ""

    texto = sem_acentos(str(valor)).upper().strip()
    return re.sub(r"\s+", " ", texto)


def normalizar_cabecalho(valor: str) -> str:
    texto = normalizar_texto(valor.replace("\ufeff", ""))
    texto = texto.replace("R$", " RS ").replace("US$", " US ")
    texto = re.sub(r"[^A-Z0-9]+", "_", texto)
    return texto.strip("_")


def normalizar_codigo_orgao(valor: Any) -> str:
    texto = str(valor or "").strip()

    if texto.endswith(".0"):
        texto = texto[:-2]

    digitos = re.sub(
        r"\D",
        "",
        texto,
    )

    return (
        digitos.lstrip("0")
        or ("0" if digitos else "")
    )


def normalizar_id_servidor(valor: Any) -> str:
    """
    Normaliza o ID do servidor para permitir o
    cruzamento entre Cadastro, Remuneração e
    arquivos complementares.

    Exemplos:
        123456   -> 123456
        123456.0 -> 123456
        00123456 -> 123456
    """
    texto = str(valor or "").strip()

    if not texto:
        return ""

    numero = re.fullmatch(
        r"(\d+)(?:[.,]0+)?",
        texto,
    )

    if numero:
        return str(
            int(numero.group(1))
        )

    return texto


def normalizar_uf(valor: Any) -> str:
    uf = normalizar_texto(valor)
    return uf if re.fullmatch(r"[A-Z]{2}", uf) else ""


def valor_primeiro(row: dict[str, Any], *nomes: str) -> str:
    for nome in nomes:
        chave = normalizar_cabecalho(nome)
        valor = row.get(chave)

        if valor is not None and str(valor).strip() != "":
            return str(valor).strip()

    return ""


def limpar_valor(valor: Any) -> Any:
    if valor is None:
        return None

    if not isinstance(valor, str):
        return valor

    texto = valor.strip()
    return texto if texto != "" else None


def normalizar_data(valor: Any) -> str | None:
    texto = str(valor or "").strip()

    if not texto:
        return None

    formatos = (
        "%d/%m/%Y",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%Y%m%d",
        "%d/%m/%y",
    )

    for formato in formatos:
        try:
            return datetime.strptime(texto, formato).date().isoformat()
        except ValueError:
            continue

    return texto


def numero_brasileiro(valor: Any) -> float | None:
    texto = str(valor or "").strip()

    if not texto or texto in {"-", "--"}:
        return None

    texto = (
        texto
        .replace("R$", "")
        .replace("US$", "")
        .replace(" ", "")
    )

    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")

    try:
        return float(texto)
    except ValueError:
        return None


def hash_estavel(*partes: Any, tamanho: int = 24) -> str:
    conteudo = "|".join(normalizar_texto(parte) for parte in partes)

    return hashlib.sha256(
        conteudo.encode("utf-8")
    ).hexdigest()[:tamanho]


def competencia_para_indice(competencia: str) -> int:
    ano, mes = map(int, competencia.split("-"))
    return ano * 12 + mes - 1


def indice_para_competencia(indice: int) -> str:
    ano, resto = divmod(indice, 12)
    return f"{ano:04d}-{resto + 1:02d}"


def iterar_competencias(
    inicio: str,
    fim: str,
) -> Iterator[tuple[int, int]]:
    atual = competencia_para_indice(inicio)
    ultimo = competencia_para_indice(fim)

    if atual > ultimo:
        raise ValueError(
            "A competência inicial não pode ser posterior à final."
        )

    while atual <= ultimo:
        competencia = indice_para_competencia(atual)
        ano, mes = map(int, competencia.split("-"))

        yield ano, mes
        atual += 1


def compactar_competencias(
    competencias: Iterable[str],
) -> list[dict[str, Any]]:
    indices = sorted({
        competencia_para_indice(competencia)
        for competencia in competencias
    })

    if not indices:
        return []

    periodos: list[dict[str, Any]] = []

    inicio = indices[0]
    anterior = indices[0]

    for indice in indices[1:]:
        if indice == anterior + 1:
            anterior = indice
            continue

        periodos.append(
            {
                "inicio": indice_para_competencia(inicio),
                "fim": indice_para_competencia(anterior),
                "quantidade_meses": anterior - inicio + 1,
            }
        )

        inicio = indice
        anterior = indice

    periodos.append(
        {
            "inicio": indice_para_competencia(inicio),
            "fim": indice_para_competencia(anterior),
            "quantidade_meses": anterior - inicio + 1,
        }
    )

    return periodos


def ler_json(caminho: Path) -> Any:
    with caminho.open("r", encoding="utf-8") as arquivo:
        return json.load(arquivo)


def salvar_json_atomico(
    caminho: Path,
    conteudo: Any,
) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)

    temporario = caminho.with_suffix(
        caminho.suffix + ".part"
    )

    with temporario.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as arquivo:
        json.dump(
            conteudo,
            arquivo,
            ensure_ascii=False,
            indent=2,
        )
        arquivo.write("\n")

    temporario.replace(caminho)


def anexar_jsonl(
    caminho: Path,
    registro: dict[str, Any],
) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)

    with caminho.open(
        "a",
        encoding="utf-8",
        newline="\n",
    ) as arquivo:
        arquivo.write(
            json.dumps(
                registro,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        arquivo.write("\n")


def ler_jsonl(
    caminho: Path,
) -> Iterator[dict[str, Any]]:
    with caminho.open("r", encoding="utf-8") as arquivo:
        for numero_linha, linha in enumerate(
            arquivo,
            start=1,
        ):
            linha = linha.strip()

            if not linha:
                continue

            try:
                yield json.loads(linha)

            except json.JSONDecodeError as erro:
                raise ValueError(
                    f"JSON inválido em {caminho}, "
                    f"linha {numero_linha}: {erro}"
                ) from erro


class EscritorJsonlAtomico:
    """
    Escreve um arquivo JSONL usando um arquivo
    temporário .part.

    O arquivo final somente é publicado depois
    que toda a escrita termina corretamente.
    """

    def __init__(
        self,
        caminho_final: Path,
    ) -> None:
        self.caminho_final = caminho_final

        self.caminho_temporario = (
            caminho_final.with_suffix(
                caminho_final.suffix
                + ".part"
            )
        )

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

    def escrever(
        self,
        registro: dict[str, Any],
    ) -> None:
        if self.arquivo is None:
            raise RuntimeError(
                "O escritor JSONL não foi aberto."
            )

        self.arquivo.write(
            json.dumps(
                registro,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )

        self.arquivo.write("\n")
        self.quantidade += 1

    def concluir(self) -> None:
        if self.arquivo is not None:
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

        
class EscritorJsonlParticionado(
    AbstractContextManager["EscritorJsonlParticionado"]
):
    def __init__(self) -> None:
        self._arquivos: dict[Path, TextIO] = {}
        self._temporarios: dict[Path, Path] = {}
        self.contagens: dict[str, int] = {}

    def escrever(
        self,
        caminho_final: Path,
        registro: dict[str, Any],
    ) -> None:
        arquivo = self._arquivos.get(caminho_final)

        if arquivo is None:
            caminho_final.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            temporario = caminho_final.with_suffix(
                caminho_final.suffix + ".part"
            )

            arquivo = temporario.open(
                "w",
                encoding="utf-8",
                newline="\n",
            )

            self._arquivos[caminho_final] = arquivo
            self._temporarios[caminho_final] = temporario

        arquivo.write(
            json.dumps(
                registro,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        arquivo.write("\n")

        chave = str(caminho_final)
        self.contagens[chave] = (
            self.contagens.get(chave, 0) + 1
        )

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback,
    ) -> bool:
        for arquivo in self._arquivos.values():
            arquivo.close()

        if exc_type is None:
            for final, temporario in self._temporarios.items():
                temporario.replace(final)
        else:
            for temporario in self._temporarios.values():
                temporario.unlink(missing_ok=True)

        return False

    