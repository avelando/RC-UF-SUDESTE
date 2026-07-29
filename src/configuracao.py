from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .util import (
    ler_json,
    normalizar_codigo_orgao,
    normalizar_texto,
)


@dataclass(frozen=True)
class Universidade:
    sigla: str
    nome_oficial: str
    estado_sede: str
    ufs_atuacao: tuple[str, ...]
    regiao: str
    codigo_orgao_siape: str

    def como_dict(self) -> dict[str, Any]:
        return {
            "sigla": self.sigla,
            "nome_oficial": self.nome_oficial,
            "estado_sede": self.estado_sede,
            "ufs_atuacao": list(self.ufs_atuacao),
            "regiao": self.regiao,
            "codigo_orgao_siape": self.codigo_orgao_siape,
        }


@dataclass(frozen=True)
class Configuracao:
    raiz: Path

    ano_inicial: int
    mes_inicial: int
    ano_final: int
    mes_final: int

    cargos_alvo: frozenset[str]
    situacoes_vinculo_alvo: frozenset[str]

    exigir_remuneracao_na_competencia: bool
    falhar_se_competencia_sem_resultados: bool
    excluir_uf_nao_confirmada_dos_consolidados: bool

    url_download: str

    timeout_segundos: int
    tentativas_download: int
    chunk_download_bytes: int

    excluir_temporarios_apos_sucesso: bool

    incluir_remuneracao: bool
    incluir_arquivos_complementares: bool

    gerar_saida_brasil: bool
    gerar_saida_por_uf: bool
    gerar_saida_por_regiao: bool

    falhar_se_ano_incompleto: bool

    universidades: tuple[Universidade, ...]
    universidades_por_codigo: dict[str, Universidade]

    @property
    def pasta_trabalho(self) -> Path:
        return self.raiz / "data" / "trabalho"

    @property
    def pasta_final(self) -> Path:
        return self.raiz / "data" / "final"

    @property
    def pasta_controle(self) -> Path:
        return self.raiz / "data" / "controle"

    @property
    def pasta_rejeitados(self) -> Path:
        return self.raiz / "data" / "rejeitados"

    @property
    def pasta_logs(self) -> Path:
        return self.raiz / "logs"

    @property
    def competencia_inicial(self) -> str:
        return (
            f"{self.ano_inicial:04d}-"
            f"{self.mes_inicial:02d}"
        )

    @property
    def competencia_final(self) -> str:
        return (
            f"{self.ano_final:04d}-"
            f"{self.mes_final:02d}"
        )


def descobrir_raiz() -> Path:
    return Path(__file__).resolve().parents[1]


def carregar_configuracao(
    raiz: Path | None = None,
) -> Configuracao:
    raiz = (
        raiz or descobrir_raiz()
    ).resolve()

    caminho_pipeline = (
        raiz
        / "config"
        / "pipeline.json"
    )

    caminho_universidades = (
        raiz
        / "config"
        / "universidades_federais.json"
    )

    if not caminho_pipeline.exists():
        raise FileNotFoundError(
            f"Configuração não encontrada: "
            f"{caminho_pipeline}"
        )

    if not caminho_universidades.exists():
        raise FileNotFoundError(
            "O arquivo das universidades é obrigatório "
            "e deve estar em "
            f"{caminho_universidades}"
        )

    pipeline = ler_json(caminho_pipeline)
    dados_universidades = ler_json(
        caminho_universidades
    )

    if not isinstance(dados_universidades, list):
        raise ValueError(
            "universidades_federais.json "
            "deve conter uma lista JSON."
        )

    universidades: list[Universidade] = []
    por_codigo: dict[str, Universidade] = {}

    for indice, item in enumerate(
        dados_universidades,
        start=1,
    ):
        if not item.get("incluir", True):
            continue

        obrigatorios = {
            "sigla",
            "nome_oficial",
            "estado_sede",
            "ufs_atuacao",
            "regiao",
            "codigo_orgao_siape",
        }

        ausentes = sorted(
            obrigatorios - set(item)
        )

        if ausentes:
            raise ValueError(
                f"Universidade #{indice} sem campos "
                f"obrigatórios: {', '.join(ausentes)}"
            )

        codigo = normalizar_codigo_orgao(
            item["codigo_orgao_siape"]
        )

        if not codigo:
            raise ValueError(
                f"Código SIAPE inválido na "
                f"universidade #{indice}."
            )

        universidade = Universidade(
            sigla=str(item["sigla"]).strip(),
            nome_oficial=str(
                item["nome_oficial"]
            ).strip(),
            estado_sede=str(
                item["estado_sede"]
            ).strip().upper(),
            ufs_atuacao=tuple(
                str(uf).strip().upper()
                for uf in item["ufs_atuacao"]
            ),
            regiao=str(item["regiao"]).strip(),
            codigo_orgao_siape=codigo,
        )

        if codigo in por_codigo:
            raise ValueError(
                f"Código SIAPE duplicado {codigo}: "
                f"{por_codigo[codigo].sigla} e "
                f"{universidade.sigla}."
            )

        universidades.append(universidade)
        por_codigo[codigo] = universidade

    cargos = frozenset(
        normalizar_texto(cargo)
        for cargo in pipeline["cargos_alvo"]
    )

    if not cargos:
        raise ValueError(
            "A lista cargos_alvo não pode estar vazia."
        )

    situacoes_vinculo = frozenset(
        normalizar_texto(situacao)
        for situacao in pipeline.get(
            "situacoes_vinculo_alvo",
            ["ATIVO PERMANENTE"],
        )
    )

    if not situacoes_vinculo:
        raise ValueError(
            "A lista situacoes_vinculo_alvo "
            "não pode estar vazia."
        )

    config = Configuracao(
        raiz=raiz,

        ano_inicial=int(
            pipeline["ano_inicial"]
        ),
        mes_inicial=int(
            pipeline.get("mes_inicial", 1)
        ),
        ano_final=int(
            pipeline["ano_final"]
        ),
        mes_final=int(
            pipeline.get("mes_final", 12)
        ),

        cargos_alvo=cargos,
        situacoes_vinculo_alvo=situacoes_vinculo,

        exigir_remuneracao_na_competencia=bool(
            pipeline.get(
                "exigir_remuneracao_na_competencia",
                True,
            )
        ),

        falhar_se_competencia_sem_resultados=bool(
            pipeline.get(
                "falhar_se_competencia_sem_resultados",
                True,
            )
        ),

        excluir_uf_nao_confirmada_dos_consolidados=bool(
            pipeline.get(
                "excluir_uf_nao_confirmada_dos_consolidados",
                True,
            )
        ),

        url_download=str(
            pipeline["url_download"]
        ),

        timeout_segundos=int(
            pipeline.get(
                "timeout_segundos",
                300,
            )
        ),
        tentativas_download=int(
            pipeline.get(
                "tentativas_download",
                5,
            )
        ),
        chunk_download_bytes=int(
            pipeline.get(
                "chunk_download_bytes",
                1024 * 1024,
            )
        ),

        excluir_temporarios_apos_sucesso=bool(
            pipeline.get(
                "excluir_temporarios_apos_sucesso",
                True,
            )
        ),

        incluir_remuneracao=bool(
            pipeline.get(
                "incluir_remuneracao",
                True,
            )
        ),

        incluir_arquivos_complementares=bool(
            pipeline.get(
                "incluir_arquivos_complementares",
                True,
            )
        ),

        gerar_saida_brasil=bool(
            pipeline.get(
                "gerar_saida_brasil",
                True,
            )
        ),
        gerar_saida_por_uf=bool(
            pipeline.get(
                "gerar_saida_por_uf",
                True,
            )
        ),
        gerar_saida_por_regiao=bool(
            pipeline.get(
                "gerar_saida_por_regiao",
                True,
            )
        ),

        falhar_se_ano_incompleto=bool(
            pipeline.get(
                "falhar_se_ano_incompleto",
                True,
            )
        ),

        universidades=tuple(universidades),
        universidades_por_codigo=por_codigo,
    )

    _validar_periodo(config)

    return config


def _validar_periodo(
    config: Configuracao,
) -> None:
    if not 1 <= config.mes_inicial <= 12:
        raise ValueError(
            "O mês inicial deve estar entre 1 e 12."
        )

    if not 1 <= config.mes_final <= 12:
        raise ValueError(
            "O mês final deve estar entre 1 e 12."
        )

    if (
        config.ano_inicial,
        config.mes_inicial,
    ) > (
        config.ano_final,
        config.mes_final,
    ):
        raise ValueError(
            "O início do período não pode "
            "ser posterior ao fim."
        )

    if "{competencia}" not in config.url_download:
        raise ValueError(
            "url_download deve conter "
            "o marcador {competencia}."
        )

    if (
        config.exigir_remuneracao_na_competencia
        and not config.incluir_remuneracao
    ):
        raise ValueError(
            "exigir_remuneracao_na_competencia está ativo, "
            "mas incluir_remuneracao está desativado."
        )

    