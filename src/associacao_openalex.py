from __future__ import annotations

import json
import re
import shutil
import sqlite3
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from .configuracao import Configuracao
from .util import ler_json, ler_jsonl, salvar_json_atomico

ARQUIVOS_SAIDA = {
    "associacoes_professores_openalex.json",
    "manifest.json",
}

PARAMETROS_PADRAO: dict[str, Any] = {
    "minimo_trabalhos_ancora": 2,
    "minimo_anos_distintos_ancora": 2,
    "amplitude_minima_anos_sem_autoria_correspondente": 3,
    "exigir_author_id_exclusivo": True,
    "rejeitar_multiplos_orcids_por_author_id": True,
    "rejeitar_author_id_nulo_openalex": True,
}


class MapeamentoUniversidades:
    def __init__(self) -> None:
        self.codigo_por_id: dict[str, str] = {}
        self.codigo_por_nome: dict[str, str] = {}

    def adicionar_id(self, valor: Any, codigo: str) -> None:
        identificador = _normalizar_openalex_id(valor, "I")
        if not identificador:
            return
        anterior = self.codigo_por_id.get(identificador)
        if anterior and anterior != codigo:
            raise ValueError(
                f"OpenAlex Institution ID {identificador} associado a "
                f"duas universidades SIAPE: {anterior} e {codigo}."
            )
        self.codigo_por_id[identificador] = codigo

    def adicionar_nome(self, valor: Any, codigo: str) -> None:
        nome = _normalizar_nome(valor)
        if not nome:
            return
        anterior = self.codigo_por_nome.get(nome)
        if anterior and anterior != codigo:
            raise ValueError(
                f"Alias institucional {valor!r} associado a duas "
                f"universidades SIAPE: {anterior} e {codigo}."
            )
        self.codigo_por_nome[nome] = codigo

    def resolver(self, ids: Iterable[Any], nomes: Iterable[Any]) -> set[str]:
        codigos: set[str] = set()
        for valor in ids:
            identificador = _normalizar_openalex_id(valor, "I")
            codigo = self.codigo_por_id.get(identificador or "")
            if codigo:
                codigos.add(codigo)
        for valor in nomes:
            codigo = self.codigo_por_nome.get(_normalizar_nome(valor))
            if codigo:
                codigos.add(codigo)
        return codigos


def associar_professores_openalex(
    config: Configuracao,
    *,
    forcar: bool = False,
) -> dict[str, Any]:
    periodo = f"{config.ano_inicial:04d}-{config.ano_final:04d}"
    caminho_professores = (
        config.pasta_final / "preprocessado" / periodo / "geral.jsonl"
    )
    caminho_autorias = (
        config.pasta_final / "trabalhos_openalex" / "autorias-geral.jsonl"
    )

    if not caminho_professores.exists():
        raise FileNotFoundError(
            "Gere novamente os arquivos finais pré-processados dos "
            f"professores. Ausente: {caminho_professores}"
        )
    if not caminho_autorias.exists():
        raise FileNotFoundError(
            "Reprocesse os trabalhos para gerar o índice de autorias. "
            f"Ausente: {caminho_autorias}"
        )

    pasta_saida = config.pasta_final / "associacao_openalex" / periodo
    pasta_publicacao = pasta_saida.with_name(pasta_saida.name + ".part")
    pasta_temporaria = config.raiz / "data" / "works" / "associacao_openalex.tmp"

    pendente = _carregar_manifesto_valido(pasta_publicacao)
    if pendente is not None:
        _publicar_resultado(pasta_publicacao, pasta_saida)
        return pendente

    final = _carregar_manifesto_valido(pasta_saida)
    if final is not None and not forcar:
        return final

    shutil.rmtree(pasta_temporaria, ignore_errors=True)
    shutil.rmtree(pasta_publicacao, ignore_errors=True)
    pasta_temporaria.mkdir(parents=True, exist_ok=True)
    pasta_publicacao.mkdir(parents=True, exist_ok=True)

    parametros = _carregar_parametros(config)
    mapeamento = _carregar_mapeamento_universidades(config)
    conexao = sqlite3.connect(pasta_temporaria / "associacao.sqlite3")

    try:

        _preparar_banco(conexao)
        quantidade_professores = _carregar_professores(
            conexao, caminho_professores
        )
        nomes_elegiveis = {
            linha[0]
            for linha in conexao.execute(
                "SELECT nome_normalizado FROM professores WHERE elegivel = 1"
            )
        }
        quantidade_autorias = _indexar_autorias_candidatas(
            conexao, caminho_autorias, nomes_elegiveis
        )
        ids_candidatos = {
            linha[0]
            for linha in conexao.execute(
                "SELECT DISTINCT openalex_author_id FROM autorias_candidatas"
            )
        }
        quantidade_perfis = _indexar_perfis_candidatos(
            conexao, caminho_autorias, ids_candidatos
        )

        aceitas_por_author_id: dict[str, dict[str, Any]] = {}
        orcid_para_professor: dict[str, str] = {}
        contagens = defaultdict(int)

        for professor in _iterar_professores(conexao):
            avaliacao = _avaliar_professor(
                conexao, professor, mapeamento, parametros
            )
            status = avaliacao["status"]
            contagens[status] += 1

            if status == "associacao_conservadora":
                author_id = avaliacao[
                    "openalex_author_id"
                ]

                aceitas_por_author_id[
                    author_id
                ] = avaliacao

                conexao.execute(
                    """
                    INSERT OR REPLACE INTO
                    associacoes_aceitas (
                        id_servidor_portal,
                        openalex_author_id,
                        avaliacao_json
                    )
                    VALUES (?, ?, ?)
                    """,
                    (
                        professor[
                            "id_servidor_portal"
                        ],
                        author_id,
                        json.dumps(
                            avaliacao,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    ),
                )

                orcid = avaliacao.get(
                    "orcid"
                )

                if orcid:
                    anterior = (
                        orcid_para_professor.get(
                            orcid
                        )
                    )

                    if (
                        anterior
                        and anterior
                        != professor[
                            "id_servidor_portal"
                        ]
                    ):
                        raise RuntimeError(
                            f"ORCID {orcid} apareceu em "
                            "duas associações conservadoras."
                        )

                    orcid_para_professor[
                        orcid
                    ] = professor[
                        "id_servidor_portal"
                    ]

        conexao.commit()

        quantidade_trabalhos = (
            _expandir_trabalhos_por_author_id(
                caminho_autorias,
                aceitas_por_author_id,
                conexao,
            )
        )

        quantidade_orcids = (
            _localizar_perfis_fragmentados_orcid(
                caminho_autorias,
                aceitas_por_author_id,
                orcid_para_professor,
                conexao,
            )
        )

        caminho_associacoes = (
            pasta_publicacao
            / "associacoes_professores_openalex.json"
        )

        quantidade_professores_exportados = (
            _gerar_json_final_associacoes(
                conexao,
                caminho_associacoes,
            )
        )

        manifesto = {
            "status": "concluida",
            "periodo": periodo,
            "metodo": (
                "Associação determinística conservadora por nome completo "
                "exato, exclusividade bidirecional do OpenAlex Author ID, "
                "trabalhos-âncora institucionais e compatibilidade temporal SIAPE."
            ),
            "arquivo_professores": str(caminho_professores.relative_to(config.raiz)),
            "arquivo_autorias": str(caminho_autorias.relative_to(config.raiz)),
            "arquivo_final": (
                "associacoes_professores_openalex.json"
            ),

            "parametros": parametros,
            "quantidade_professores_lidos": quantidade_professores,
            "quantidade_autorias_candidatas": quantidade_autorias,
            "quantidade_linhas_perfis_candidatos": quantidade_perfis,
            "quantidade_associacoes_conservadoras": contagens[
                "associacao_conservadora"
            ],
            "quantidade_candidatos_evidencia_insuficiente": contagens[
                "candidato_evidencia_insuficiente"
            ],
            "quantidade_rejeitados_ambiguos": contagens["rejeitado_ambiguo"],
            "quantidade_professores_sem_candidato": contagens[
                "sem_candidato_openalex"
            ],
            "quantidade_professores_exportados": (
                quantidade_professores_exportados
            ),
            "quantidade_trabalhos_associados": quantidade_trabalhos,
            "quantidade_perfis_orcid_candidatos": quantidade_orcids,
            "observacao_orcid": (
                "ORCID não cria associação automaticamente; apenas sinaliza "
                "possíveis perfis OpenAlex fragmentados após uma associação aceita."
            ),
        }
        salvar_json_atomico(pasta_publicacao / "manifest.json", manifesto)
        conexao.close()
        shutil.rmtree(pasta_temporaria, ignore_errors=True)
        _publicar_resultado(pasta_publicacao, pasta_saida)
        return manifesto

    except Exception:
        try:
            conexao.close()

        except sqlite3.Error:
            pass

        shutil.rmtree(
            pasta_temporaria,
            ignore_errors=True,
        )

        if (
            _carregar_manifesto_valido(
                pasta_publicacao
            )
            is None
        ):
            shutil.rmtree(
                pasta_publicacao,
                ignore_errors=True,
            )

        raise


def _carregar_parametros(config: Configuracao) -> dict[str, Any]:
    pipeline = ler_json(config.raiz / "config" / "pipeline.json")
    parametros = dict(PARAMETROS_PADRAO)
    parametros.update(pipeline.get("associacao_openalex", {}))
    for chave in (
        "minimo_trabalhos_ancora",
        "minimo_anos_distintos_ancora",
        "amplitude_minima_anos_sem_autoria_correspondente",
    ):
        parametros[chave] = int(parametros[chave])
    return parametros


def _carregar_mapeamento_universidades(
    config: Configuracao,
) -> MapeamentoUniversidades:
    mapeamento = MapeamentoUniversidades()
    for universidade in config.universidades:
        codigo = universidade.codigo_orgao_siape
        mapeamento.adicionar_nome(universidade.nome_oficial, codigo)
        mapeamento.adicionar_nome(universidade.sigla, codigo)

    caminho = config.raiz / "config" / "universidades_openalex.json"
    if not caminho.exists():
        return mapeamento

    complemento = ler_json(caminho)
    if not isinstance(complemento, dict):
        raise ValueError(
            "universidades_openalex.json deve ser um objeto indexado "
            "pelo código SIAPE."
        )

    codigos_validos = {
        universidade.codigo_orgao_siape for universidade in config.universidades
    }
    for codigo_bruto, dados in complemento.items():
        codigo = re.sub(r"\D", "", str(codigo_bruto)).lstrip("0")
        if codigo not in codigos_validos:
            raise ValueError(
                f"Código SIAPE desconhecido em universidades_openalex.json: {codigo}."
            )
        if not isinstance(dados, dict):
            raise ValueError(f"Configuração inválida para a universidade {codigo}.")
        for identificador in dados.get("openalex_institution_ids", []):
            mapeamento.adicionar_id(identificador, codigo)
        for alias in dados.get("aliases", []):
            mapeamento.adicionar_nome(alias, codigo)
    return mapeamento


def _preparar_banco(conexao: sqlite3.Connection) -> None:
    conexao.execute("PRAGMA journal_mode = WAL")
    conexao.execute("PRAGMA synchronous = NORMAL")
    conexao.executescript(
        """
        CREATE TABLE professores (
            id_servidor_portal TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            nome_normalizado TEXT NOT NULL,
            elegivel INTEGER NOT NULL DEFAULT 1,
            registro_json TEXT NOT NULL
        );
        CREATE INDEX idx_professores_nome ON professores(nome_normalizado);

        CREATE TABLE atuacoes (
            id_servidor_portal TEXT NOT NULL,
            codigo_orgao_siape TEXT NOT NULL,
            sigla TEXT,
            nome_universidade TEXT,
            regiao TEXT,
            inicio TEXT NOT NULL,
            fim TEXT NOT NULL
        );
        CREATE INDEX idx_atuacoes_professor ON atuacoes(id_servidor_portal);

        CREATE TABLE autorias_candidatas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_normalizado TEXT NOT NULL,
            openalex_author_id TEXT NOT NULL,
            orcid TEXT,
            openalex_work_id TEXT,
            titulo TEXT,
            data_publicacao TEXT,
            ano_publicacao INTEGER,
            autor_correspondente INTEGER NOT NULL,
            instituicao_ids_json TEXT NOT NULL,
            instituicao_nomes_json TEXT NOT NULL,
            quantidade_instituicoes INTEGER NOT NULL,
            correspondentes_instituicao_ids_json TEXT NOT NULL,
            autorias_truncadas INTEGER NOT NULL,
            instituicoes_truncadas INTEGER NOT NULL,
            lista_autor_id_alinhada INTEGER NOT NULL,
            lista_instituicao_id_alinhada INTEGER NOT NULL
        );
        CREATE INDEX idx_autorias_nome ON autorias_candidatas(nome_normalizado);
        CREATE INDEX idx_autorias_author_id
            ON autorias_candidatas(openalex_author_id);

        CREATE TABLE perfil_author_id (
            openalex_author_id TEXT NOT NULL,
            nome_normalizado TEXT NOT NULL,
            orcid TEXT,
            PRIMARY KEY (openalex_author_id, nome_normalizado, orcid)
        );
        CREATE INDEX idx_perfil_author_id
            ON perfil_author_id(openalex_author_id);
        CREATE TABLE associacoes_aceitas (
            id_servidor_portal TEXT PRIMARY KEY,
            openalex_author_id TEXT NOT NULL UNIQUE,
            avaliacao_json TEXT NOT NULL
        );

        CREATE TABLE trabalhos_associados (
            id_servidor_portal TEXT NOT NULL,
            openalex_work_id TEXT NOT NULL,
            data_publicacao TEXT,
            registro_json TEXT NOT NULL,

            PRIMARY KEY (
                id_servidor_portal,
                openalex_work_id
            )
        );

        CREATE INDEX idx_trabalhos_associados_professor
            ON trabalhos_associados(
                id_servidor_portal,
                data_publicacao
            );

        CREATE TABLE perfis_orcid_candidatos (
            id_servidor_portal TEXT NOT NULL,
            openalex_author_id_candidato TEXT NOT NULL,
            registro_json TEXT NOT NULL,

            PRIMARY KEY (
                id_servidor_portal,
                openalex_author_id_candidato
            )
        );
        """
    )


def _carregar_professores(conexao: sqlite3.Connection, caminho: Path) -> int:
    quantidade = 0
    professores: list[tuple[Any, ...]] = []
    atuacoes: list[tuple[Any, ...]] = []

    for registro in ler_jsonl(caminho):
        quantidade += 1
        id_servidor = str(registro.get("id_servidor_portal") or "").strip()
        nome = str(registro.get("nome_principal") or "").strip()
        if not id_servidor:
            continue
        nome_normalizado = _normalizar_nome(
            nome
        )

        atuacoes_registro = registro.get(
            "atuacoes",
            [],
        )

        elegivel_inicial = (
            bool(
                nome
                and nome_normalizado
            )
            and not bool(
                registro.get(
                    "possui_variacao_de_nome",
                    False,
                )
            )
            and not bool(
                registro.get(
                    "nome_compartilhado_com_outros_ids",
                    False,
                )
            )
            and bool(
                atuacoes_registro
            )
        )

        professores.append(
            (
                id_servidor,
                nome,
                nome_normalizado,
                int(elegivel_inicial),
                json.dumps(
                    registro,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
        )

        for atuacao in registro.get("atuacoes", []):
            universidade = atuacao.get("universidade", {})
            codigo = str(universidade.get("codigo_orgao_siape") or "").strip()
            if not codigo:
                continue
            for periodo in atuacao.get("periodos_observados", []):
                inicio = str(periodo.get("inicio") or "")
                fim = str(periodo.get("fim") or "")
                if inicio and fim:
                    atuacoes.append(
                        (
                            id_servidor,
                            codigo,
                            universidade.get("sigla"),
                            universidade.get("nome_oficial"),
                            universidade.get("regiao"),
                            inicio,
                            fim,
                        )
                    )

        if len(professores) >= 5000:
            conexao.executemany(
                "INSERT OR REPLACE INTO professores VALUES (?, ?, ?, ?, ?)",
                professores,
            )
            professores.clear()
        if len(atuacoes) >= 10000:
            conexao.executemany(
                "INSERT INTO atuacoes VALUES (?, ?, ?, ?, ?, ?, ?)", atuacoes
            )
            atuacoes.clear()

    if professores:
        conexao.executemany(
            "INSERT OR REPLACE INTO professores VALUES (?, ?, ?, ?, ?)",
            professores,
        )
    if atuacoes:
        conexao.executemany(
            "INSERT INTO atuacoes VALUES (?, ?, ?, ?, ?, ?, ?)", atuacoes
        )

    conexao.execute(
        """
        UPDATE professores SET elegivel = 0
        WHERE nome_normalizado IN (
            SELECT nome_normalizado
            FROM professores
            WHERE nome_normalizado <> ''
            GROUP BY nome_normalizado
            HAVING COUNT(DISTINCT id_servidor_portal) > 1
        )
        """
    )
    conexao.commit()
    return quantidade


def _indexar_autorias_candidatas(
    conexao: sqlite3.Connection,
    caminho: Path,
    nomes_elegiveis: set[str],
) -> int:
    quantidade = 0
    lote: list[tuple[Any, ...]] = []
    sql = """
        INSERT INTO autorias_candidatas (
            nome_normalizado, openalex_author_id, orcid, openalex_work_id,
            titulo, data_publicacao, ano_publicacao, autor_correspondente,
            instituicao_ids_json, instituicao_nomes_json,
            quantidade_instituicoes, correspondentes_instituicao_ids_json,
            autorias_truncadas, instituicoes_truncadas,
            lista_autor_id_alinhada, lista_instituicao_id_alinhada
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    for autoria in ler_jsonl(caminho):
        nome = str(autoria.get("nome_autor_normalizado") or "")
        if nome not in nomes_elegiveis:
            continue
        author_id = _normalizar_openalex_id(
            autoria.get("openalex_author_id"), "A"
        )
        if not author_id:
            continue

        quantidade += 1
        lote.append(
            (
                nome,
                author_id,
                _normalizar_orcid(autoria.get("orcid")),
                autoria.get("openalex_work_id"),
                autoria.get("titulo"),
                autoria.get("data_publicacao"),
                autoria.get("ano_publicacao"),
                int(bool(autoria.get("autor_correspondente"))),
                json.dumps(
                    autoria.get("openalex_institution_ids_trabalho", []),
                    separators=(",", ":"),
                ),
                json.dumps(
                    autoria.get("nomes_instituicoes_trabalho", []),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                int(autoria.get("quantidade_instituicoes_trabalho", 0) or 0),
                json.dumps(
                    autoria.get(
                        "openalex_ids_instituicoes_correspondentes", []
                    ),
                    separators=(",", ":"),
                ),
                int(bool(autoria.get("autorias_possivelmente_truncadas"))),
                int(bool(autoria.get("instituicoes_possivelmente_truncadas"))),
                int(bool(autoria.get("lista_autor_id_alinhada"))),
                int(bool(autoria.get("lista_instituicao_id_alinhada"))),
            )
        )
        if len(lote) >= 5000:
            conexao.executemany(sql, lote)
            lote.clear()

    if lote:
        conexao.executemany(sql, lote)
    conexao.commit()
    return quantidade


def _indexar_perfis_candidatos(
    conexao: sqlite3.Connection,
    caminho: Path,
    ids_candidatos: set[str],
) -> int:
    if not ids_candidatos:
        return 0

    quantidade = 0
    lote: list[tuple[Any, ...]] = []
    for autoria in ler_jsonl(caminho):
        author_id = _normalizar_openalex_id(
            autoria.get("openalex_author_id"), "A"
        )
        if author_id not in ids_candidatos:
            continue
        quantidade += 1
        lote.append(
            (
                author_id,
                str(autoria.get("nome_autor_normalizado") or ""),
                _normalizar_orcid(autoria.get("orcid")),
            )
        )
        if len(lote) >= 5000:
            conexao.executemany(
                "INSERT OR IGNORE INTO perfil_author_id VALUES (?, ?, ?)", lote
            )
            lote.clear()

    if lote:
        conexao.executemany(
            "INSERT OR IGNORE INTO perfil_author_id VALUES (?, ?, ?)", lote
        )
    conexao.commit()
    return quantidade


def _iterar_professores(conexao: sqlite3.Connection) -> Iterable[dict[str, Any]]:
    for id_servidor, nome, nome_normalizado, registro_json in conexao.execute(
        """
        SELECT id_servidor_portal, nome, nome_normalizado, registro_json
        FROM professores
        WHERE elegivel = 1
        ORDER BY nome_normalizado, id_servidor_portal
        """
    ):
        yield {
            "id_servidor_portal": id_servidor,
            "nome": nome,
            "nome_normalizado": nome_normalizado,
            "registro": json.loads(registro_json),
        }


def _avaliar_professor(
    conexao: sqlite3.Connection,
    professor: dict[str, Any],
    mapeamento: MapeamentoUniversidades,
    parametros: dict[str, Any],
) -> dict[str, Any]:
    nome_normalizado = professor["nome_normalizado"]
    base = {
        "id_servidor_portal": professor["id_servidor_portal"],
        "nome_professor": professor["nome"],
        "nome_normalizado": nome_normalizado,
    }
    ids = [
        linha[0]
        for linha in conexao.execute(
            """
            SELECT DISTINCT openalex_author_id
            FROM autorias_candidatas
            WHERE nome_normalizado = ?
            ORDER BY openalex_author_id
            """,
            (nome_normalizado,),
        )
    ]
    if not ids:
        return {
            **base,
            "status": "sem_candidato_openalex",
            "motivos": ["nome_exato_nao_encontrado_nas_autorias"],
        }
    if len(ids) != 1:
        return {
            **base,
            "status": "rejeitado_ambiguo",
            "motivos": ["nome_associado_a_multiplos_openalex_author_ids"],
            "openalex_author_ids_encontrados": ids,
        }

    author_id = ids[0]
    if parametros["rejeitar_author_id_nulo_openalex"] and author_id == "A9999999999":
        return {
            **base,
            "status": "rejeitado_ambiguo",
            "motivos": ["openalex_null_author_id"],
            "openalex_author_id": author_id,
        }

    professores_do_id = {
        linha[0]
        for linha in conexao.execute(
            """
            SELECT DISTINCT p.id_servidor_portal
            FROM autorias_candidatas a
            JOIN professores p ON p.nome_normalizado = a.nome_normalizado
            WHERE a.openalex_author_id = ? AND p.elegivel = 1
            """,
            (author_id,),
        )
    }
    if parametros["exigir_author_id_exclusivo"] and len(professores_do_id) != 1:
        return {
            **base,
            "status": "rejeitado_ambiguo",
            "motivos": ["openalex_author_id_associado_a_multiplos_professores"],
            "openalex_author_id": author_id,
            "ids_servidores_conflitantes": sorted(professores_do_id),
        }

    orcids = {
        linha[0]
        for linha in conexao.execute(
            """
            SELECT DISTINCT orcid
            FROM perfil_author_id
            WHERE openalex_author_id = ? AND orcid IS NOT NULL AND orcid <> ''
            """,
            (author_id,),
        )
    }
    if parametros["rejeitar_multiplos_orcids_por_author_id"] and len(orcids) > 1:
        return {
            **base,
            "status": "rejeitado_ambiguo",
            "motivos": ["openalex_author_id_com_multiplos_orcids"],
            "openalex_author_id": author_id,
            "orcids_encontrados": sorted(orcids),
        }

    atuacoes = _carregar_atuacoes(conexao, professor["id_servidor_portal"])
    trabalhos_ancora: dict[str, dict[str, Any]] = {}
    consulta = conexao.execute(
        """
        SELECT openalex_work_id, titulo, data_publicacao, ano_publicacao,
               autor_correspondente, instituicao_ids_json,
               instituicao_nomes_json, quantidade_instituicoes,
               correspondentes_instituicao_ids_json, autorias_truncadas,
               instituicoes_truncadas, lista_autor_id_alinhada,
               lista_instituicao_id_alinhada
        FROM autorias_candidatas
        WHERE nome_normalizado = ? AND openalex_author_id = ?
        ORDER BY data_publicacao, openalex_work_id
        """,
        (nome_normalizado, author_id),
    )
    for linha in consulta:
        ancora = _avaliar_trabalho_ancora(linha, atuacoes, mapeamento)
        if ancora is None:
            continue
        chave = ancora.get("openalex_work_id") or ancora.get("titulo") or ""
        anterior = trabalhos_ancora.get(chave)
        if anterior is None or ancora["forca"] > anterior["forca"]:
            trabalhos_ancora[chave] = ancora

    ancoras = sorted(
        trabalhos_ancora.values(),
        key=lambda item: (
            item.get("data_publicacao") or "",
            item.get("openalex_work_id") or "",
        ),
    )
    anos = sorted(
        {
            item["ano_publicacao"]
            for item in ancoras
            if item.get("ano_publicacao") is not None
        }
    )
    possui_correspondente = any(
        item["tipo_ancora"] == "autor_correspondente_instituicao_unica"
        for item in ancoras
    )
    amplitude = anos[-1] - anos[0] if len(anos) >= 2 else 0

    quantidade_suficiente = (
        len(ancoras) >= parametros["minimo_trabalhos_ancora"]
        and len(anos) >= parametros["minimo_anos_distintos_ancora"]
    )
    reforco_suficiente = (
        possui_correspondente
        or amplitude
        >= parametros["amplitude_minima_anos_sem_autoria_correspondente"]
    )
    status = (
        "associacao_conservadora"
        if quantidade_suficiente and reforco_suficiente
        else "candidato_evidencia_insuficiente"
    )

    motivos: list[str] = []
    if len(ancoras) < parametros["minimo_trabalhos_ancora"]:
        motivos.append("quantidade_insuficiente_de_trabalhos_ancora")
    if len(anos) < parametros["minimo_anos_distintos_ancora"]:
        motivos.append("quantidade_insuficiente_de_anos_distintos")
    if not reforco_suficiente:
        motivos.append(
            "sem_autoria_correspondente_e_sem_amplitude_temporal_minima"
        )

    return {
        **base,
        "status": status,
        "openalex_author_id": author_id,
        "orcid": next(iter(orcids)) if len(orcids) == 1 else None,
        "criterios": {
            "nome_completo_exato": True,
            "nome_nacionalmente_unico": True,
            "openalex_author_id_unico_para_nome": True,
            "openalex_author_id_exclusivo_para_professor": (
                len(professores_do_id) == 1
            ),
            "orcids_sem_conflito": len(orcids) <= 1,
            "quantidade_trabalhos_ancora": len(ancoras),
            "quantidade_anos_distintos_ancora": len(anos),
            "possui_ancora_autor_correspondente": possui_correspondente,
            "amplitude_anos_ancora": amplitude,
        },
        "motivos": motivos,
        "trabalhos_ancora": ancoras,
        "atuacoes_siape": atuacoes,
    }


def _carregar_atuacoes(
    conexao: sqlite3.Connection,
    id_servidor: str,
) -> list[dict[str, Any]]:
    return [
        {
            "codigo_orgao_siape": linha[0],
            "sigla": linha[1],
            "universidade": linha[2],
            "regiao": linha[3],
            "inicio": linha[4],
            "fim": linha[5],
        }
        for linha in conexao.execute(
            """
            SELECT codigo_orgao_siape, sigla, nome_universidade,
                   regiao, inicio, fim
            FROM atuacoes
            WHERE id_servidor_portal = ?
            ORDER BY inicio, codigo_orgao_siape
            """,
            (id_servidor,),
        )
    ]


def _avaliar_trabalho_ancora(
    linha: tuple[Any, ...],
    atuacoes: list[dict[str, Any]],
    mapeamento: MapeamentoUniversidades,
) -> dict[str, Any] | None:
    (
        work_id,
        titulo,
        data_publicacao,
        ano_publicacao,
        autor_correspondente,
        ids_json,
        nomes_json,
        quantidade_instituicoes,
        correspondentes_json,
        autorias_truncadas,
        instituicoes_truncadas,
        lista_autor_id_alinhada,
        lista_instituicao_id_alinhada,
    ) = linha

    if (
        not data_publicacao
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(data_publicacao))
        or not lista_autor_id_alinhada
        or autorias_truncadas
    ):
        return None

    competencia = str(data_publicacao)[:7]
    atuacoes_ativas = [
        atuacao
        for atuacao in atuacoes
        if atuacao["inicio"] <= competencia <= atuacao["fim"]
    ]
    codigos_ativos = {
        atuacao["codigo_orgao_siape"] for atuacao in atuacoes_ativas
    }
    if not codigos_ativos:
        return None

    ids_correspondentes = json.loads(correspondentes_json)
    codigos_correspondentes = mapeamento.resolver(ids_correspondentes, [])
    correspondencias = codigos_correspondentes & codigos_ativos
    if (
        autor_correspondente
        and len(ids_correspondentes) == 1
        and len(codigos_correspondentes) == 1
        and len(correspondencias) == 1
    ):
        codigo = next(iter(correspondencias))
        return {
            "openalex_work_id": work_id,
            "titulo": titulo,
            "data_publicacao": data_publicacao,
            "ano_publicacao": ano_publicacao,
            "tipo_ancora": "autor_correspondente_instituicao_unica",
            "forca": 2,
            "universidade": _atuacao_por_codigo(atuacoes_ativas, codigo),
        }

    ids = json.loads(ids_json)
    nomes = json.loads(nomes_json)
    codigos_trabalho = mapeamento.resolver(ids, nomes)
    correspondencias = codigos_trabalho & codigos_ativos
    if (
        quantidade_instituicoes == 1
        and not instituicoes_truncadas
        and lista_instituicao_id_alinhada
        and len(codigos_trabalho) == 1
        and len(correspondencias) == 1
    ):
        codigo = next(iter(correspondencias))
        return {
            "openalex_work_id": work_id,
            "titulo": titulo,
            "data_publicacao": data_publicacao,
            "ano_publicacao": ano_publicacao,
            "tipo_ancora": "instituicao_unica_no_trabalho",
            "forca": 1,
            "universidade": _atuacao_por_codigo(atuacoes_ativas, codigo),
        }
    return None


def _atuacao_por_codigo(
    atuacoes: list[dict[str, Any]],
    codigo: str,
) -> dict[str, Any]:
    correspondentes = [
        atuacao for atuacao in atuacoes if atuacao["codigo_orgao_siape"] == codigo
    ]
    if len(correspondentes) != 1:
        raise RuntimeError(
            f"Mais de uma atuação SIAPE ativa para a universidade {codigo}."
        )
    return correspondentes[0]


def _expandir_trabalhos_por_author_id(
    caminho_autorias: Path,
    aceitas_por_author_id: dict[
        str,
        dict[str, Any],
    ],
    conexao: sqlite3.Connection,
) -> int:
    lote: list[
        tuple[Any, ...]
    ] = []

    sql = """
        INSERT OR REPLACE INTO
        trabalhos_associados (
            id_servidor_portal,
            openalex_work_id,
            data_publicacao,
            registro_json
        )
        VALUES (?, ?, ?, ?)
    """

    for autoria in ler_jsonl(
        caminho_autorias
    ):
        author_id = (
            _normalizar_openalex_id(
                autoria.get(
                    "openalex_author_id"
                ),
                "A",
            )
        )

        associacao = (
            aceitas_por_author_id.get(
                author_id or ""
            )
        )

        if associacao is None:
            continue

        work_id = str(
            autoria.get(
                "openalex_work_id"
            )
            or ""
        ).strip()

        # Para o arquivo final conservador,
        # trabalho sem OpenAlex Work ID
        # não é incluído.
        if not work_id:
            continue

        data_publicacao = (
            autoria.get(
                "data_publicacao"
            )
        )

        competencia = (
            str(
                data_publicacao
            )[:7]
            if data_publicacao
            else None
        )

        atuacoes_ativas = [
            atuacao
            for atuacao in associacao[
                "atuacoes_siape"
            ]
            if (
                competencia
                and atuacao["inicio"]
                <= competencia
                <= atuacao["fim"]
            )
        ]

        regioes = sorted(
            {
                item["regiao"]
                for item in atuacoes_ativas
                if item.get(
                    "regiao"
                )
            }
        )

        registro = {
            "openalex_work_id": (
                work_id
            ),

            "titulo": autoria.get(
                "titulo"
            ),

            "data_publicacao": (
                data_publicacao
            ),

            "ano_publicacao": (
                autoria.get(
                    "ano_publicacao"
                )
            ),

            "tipo": autoria.get(
                "tipo"
            ),

            "doi": autoria.get(
                "doi"
            ),

            "autoria": {
                "nome_no_trabalho": (
                    autoria.get(
                        "nome_autor"
                    )
                ),

                "orcid_no_trabalho": (
                    autoria.get(
                        "orcid"
                    )
                ),

                "autor_correspondente": (
                    bool(
                        autoria.get(
                            "autor_correspondente",
                            False,
                        )
                    )
                ),
            },

            "regioes_atribuidas": (
                regioes
            ),

            "vinculos_siape_na_data_publicacao": (
                atuacoes_ativas
            ),

            "criterio_autoria": (
                "openalex_author_id_"
                "previamente_aceito"
            ),
        }

        lote.append(
            (
                associacao[
                    "id_servidor_portal"
                ],
                work_id,
                data_publicacao,
                json.dumps(
                    registro,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
        )

        if len(lote) >= 5000:
            conexao.executemany(
                sql,
                lote,
            )

            conexao.commit()
            lote.clear()

    if lote:
        conexao.executemany(
            sql,
            lote,
        )

        conexao.commit()

    return conexao.execute(
        """
        SELECT COUNT(*)
        FROM trabalhos_associados
        """
    ).fetchone()[0]


def _localizar_perfis_fragmentados_orcid(
    caminho_autorias: Path,
    aceitas_por_author_id: dict[
        str,
        dict[str, Any],
    ],
    orcid_para_professor: dict[
        str,
        str,
    ],
    conexao: sqlite3.Connection,
) -> int:
    candidatos: dict[
        tuple[str, str],
        dict[str, Any],
    ] = {}

    associacao_por_professor = {
        item[
            "id_servidor_portal"
        ]: item

        for item in (
            aceitas_por_author_id.values()
        )
    }

    for autoria in ler_jsonl(
        caminho_autorias
    ):
        orcid = _normalizar_orcid(
            autoria.get(
                "orcid"
            )
        )

        id_servidor = (
            orcid_para_professor.get(
                orcid or ""
            )
        )

        if not id_servidor:
            continue

        associacao = (
            associacao_por_professor[
                id_servidor
            ]
        )

        author_id = (
            _normalizar_openalex_id(
                autoria.get(
                    "openalex_author_id"
                ),
                "A",
            )
        )

        if (
            not author_id
            or author_id
            == associacao[
                "openalex_author_id"
            ]
        ):
            continue

        chave = (
            id_servidor,
            author_id,
        )

        candidato = (
            candidatos.setdefault(
                chave,
                {
                    "id_servidor_portal": (
                        id_servidor
                    ),

                    "orcid": orcid,

                    "openalex_author_id_aceito": (
                        associacao[
                            "openalex_author_id"
                        ]
                    ),

                    "openalex_author_id_candidato": (
                        author_id
                    ),

                    "nomes_observados": set(),

                    "trabalhos": set(),

                    "anos": set(),
                },
            )
        )

        nome = autoria.get(
            "nome_autor"
        )

        if nome:
            candidato[
                "nomes_observados"
            ].add(nome)

        work_id = autoria.get(
            "openalex_work_id"
        )

        if work_id:
            candidato[
                "trabalhos"
            ].add(work_id)

        ano = autoria.get(
            "ano_publicacao"
        )

        if ano is not None:
            candidato[
                "anos"
            ].add(ano)

    for candidato in (
        candidatos.values()
    ):
        registro = {
            "orcid": candidato[
                "orcid"
            ],

            "openalex_author_id_aceito": (
                candidato[
                    "openalex_author_id_aceito"
                ]
            ),

            "openalex_author_id_candidato": (
                candidato[
                    "openalex_author_id_candidato"
                ]
            ),

            "nomes_observados": sorted(
                candidato[
                    "nomes_observados"
                ]
            ),

            "quantidade_trabalhos": len(
                candidato[
                    "trabalhos"
                ]
            ),

            "openalex_work_ids_amostra": (
                sorted(
                    candidato[
                        "trabalhos"
                    ]
                )[:20]
            ),

            "anos_observados": sorted(
                candidato[
                    "anos"
                ]
            ),

            "status": (
                "possivel_perfil_openalex_"
                "fragmentado"
            ),

            "acao": (
                "nao_mesclar_automaticamente"
            ),
        }

        conexao.execute(
            """
            INSERT OR REPLACE INTO
            perfis_orcid_candidatos (
                id_servidor_portal,
                openalex_author_id_candidato,
                registro_json
            )
            VALUES (?, ?, ?)
            """,
            (
                candidato[
                    "id_servidor_portal"
                ],

                candidato[
                    "openalex_author_id_candidato"
                ],

                json.dumps(
                    registro,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            ),
        )

    conexao.commit()

    return len(
        candidatos
    )


def _gerar_json_final_associacoes(
    conexao: sqlite3.Connection,
    caminho_saida: Path,
) -> int:
    temporario = (
        caminho_saida.with_suffix(
            caminho_saida.suffix
            + ".part"
        )
    )

    quantidade_professores = 0

    with temporario.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as arquivo:
        arquivo.write("[\n")

        primeiro = True

        consulta = conexao.execute(
            """
            SELECT
                p.id_servidor_portal,
                p.nome,
                p.nome_normalizado,
                p.registro_json,
                a.avaliacao_json

            FROM associacoes_aceitas a

            JOIN professores p
              ON p.id_servidor_portal
                 = a.id_servidor_portal

            ORDER BY
                p.nome_normalizado,
                p.id_servidor_portal
            """
        )

        for (
            id_servidor,
            nome,
            nome_normalizado,
            professor_json,
            avaliacao_json,
        ) in consulta:
            professor_original = (
                json.loads(
                    professor_json
                )
            )

            avaliacao = json.loads(
                avaliacao_json
            )

            ancoras_por_id = {
                item[
                    "openalex_work_id"
                ]: item

                for item in avaliacao.get(
                    "trabalhos_ancora",
                    [],
                )

                if item.get(
                    "openalex_work_id"
                )
            }

            trabalhos: list[
                dict[str, Any]
            ] = []

            anos: set[int] = set()
            regioes: set[str] = set()

            consulta_trabalhos = (
                conexao.execute(
                    """
                    SELECT registro_json

                    FROM trabalhos_associados

                    WHERE
                        id_servidor_portal = ?

                    ORDER BY
                        data_publicacao,
                        openalex_work_id
                    """,
                    (
                        id_servidor,
                    ),
                )
            )

            for (
                trabalho_json,
            ) in consulta_trabalhos:
                trabalho = json.loads(
                    trabalho_json
                )

                work_id = trabalho[
                    "openalex_work_id"
                ]

                ancora = (
                    ancoras_por_id.get(
                        work_id
                    )
                )

                trabalho[
                    "trabalho_ancora"
                ] = (
                    ancora is not None
                )

                if ancora is not None:
                    trabalho[
                        "tipo_ancora"
                    ] = ancora.get(
                        "tipo_ancora"
                    )

                    trabalho[
                        "universidade_ancora"
                    ] = ancora.get(
                        "universidade"
                    )

                ano = trabalho.get(
                    "ano_publicacao"
                )

                if isinstance(
                    ano,
                    int,
                ):
                    anos.add(
                        ano
                    )

                for regiao in trabalho.get(
                    "regioes_atribuidas",
                    [],
                ):
                    if regiao:
                        regioes.add(
                            regiao
                        )

                trabalhos.append(
                    trabalho
                )

            perfis_fragmentados = [
                json.loads(
                    linha[0]
                )

                for linha in (
                    conexao.execute(
                        """
                        SELECT registro_json

                        FROM perfis_orcid_candidatos

                        WHERE
                            id_servidor_portal = ?

                        ORDER BY
                            openalex_author_id_candidato
                        """,
                        (
                            id_servidor,
                        ),
                    )
                )
            ]

            registro_final = {
                "id_servidor_portal": (
                    id_servidor
                ),

                "id_pessoa": (
                    professor_original.get(
                        "id_pessoa"
                    )
                ),

                "nome": nome,

                "nome_normalizado": (
                    nome_normalizado
                ),

                "nomes_observados": (
                    professor_original.get(
                        "nomes_observados",
                        [],
                    )
                ),

                "openalex": {
                    "author_id": (
                        avaliacao[
                            "openalex_author_id"
                        ]
                    ),

                    "orcid": (
                        avaliacao.get(
                            "orcid"
                        )
                    ),
                },

                "vinculos_siape": (
                    avaliacao.get(
                        "atuacoes_siape",
                        [],
                    )
                ),

                "validacao_associacao": {
                    "status": (
                        "associacao_conservadora"
                    ),

                    "criterios": (
                        avaliacao.get(
                            "criterios",
                            {},
                        )
                    ),

                    "quantidade_trabalhos_ancora": (
                        len(
                            ancoras_por_id
                        )
                    ),

                    "openalex_work_ids_ancora": (
                        sorted(
                            ancoras_por_id
                        )
                    ),
                },

                "resumo_trabalhos": {
                    "quantidade": (
                        len(
                            trabalhos
                        )
                    ),

                    "primeiro_ano": (
                        min(anos)
                        if anos
                        else None
                    ),

                    "ultimo_ano": (
                        max(anos)
                        if anos
                        else None
                    ),

                    "anos_com_publicacao": (
                        sorted(
                            anos
                        )
                    ),

                    "regioes_atribuidas": (
                        sorted(
                            regioes
                        )
                    ),
                },

                "trabalhos": (
                    trabalhos
                ),

                "possiveis_perfis_openalex_fragmentados": (
                    perfis_fragmentados
                ),
            }

            if not primeiro:
                arquivo.write(
                    ",\n"
                )

            texto = json.dumps(
                registro_final,
                ensure_ascii=False,
                indent=2,
            )

            arquivo.write(
                "\n".join(
                    "  " + linha

                    for linha
                    in texto.splitlines()
                )
            )

            primeiro = False
            quantidade_professores += 1

        arquivo.write(
            "\n]\n"
        )

    temporario.replace(
        caminho_saida
    )

    return quantidade_professores


def _carregar_manifesto_valido(pasta: Path) -> dict[str, Any] | None:
    manifesto_path = pasta / "manifest.json"
    if not manifesto_path.exists():
        return None
    try:
        manifesto = ler_json(manifesto_path)
    except (OSError, json.JSONDecodeError):
        return None
    if manifesto.get("status") != "concluida":
        return None
    for nome in ARQUIVOS_SAIDA:
        caminho = pasta / nome
        if not caminho.exists():
            return None
        if nome == "manifest.json" and caminho.stat().st_size == 0:
            return None
    return manifesto


def _publicar_resultado(pasta_publicacao: Path, pasta_saida: Path) -> None:
    if _carregar_manifesto_valido(pasta_publicacao) is None:
        raise RuntimeError("A publicação da associação está incompleta.")

    pasta_saida.parent.mkdir(parents=True, exist_ok=True)
    backup = pasta_saida.with_name(pasta_saida.name + ".anterior")
    shutil.rmtree(backup, ignore_errors=True)
    if backup.exists():
        raise PermissionError(f"Não foi possível remover o backup antigo: {backup}")

    backup_criado = False
    try:
        if pasta_saida.exists():
            pasta_saida.replace(backup)
            backup_criado = True
        pasta_publicacao.replace(pasta_saida)
    except OSError as erro:
        if backup_criado and backup.exists() and not pasta_saida.exists():
            try:
                backup.replace(pasta_saida)
            except OSError:
                pass
        raise PermissionError(
            "Não foi possível publicar a associação. Os arquivos completos "
            f"permanecem em: {pasta_publicacao}"
        ) from erro
    shutil.rmtree(backup, ignore_errors=True)


def _normalizar_nome(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(
        caractere
        for caractere in texto
        if not unicodedata.combining(caractere)
    ).upper()
    texto = re.sub(r"[^A-Z0-9]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def _normalizar_openalex_id(valor: Any, prefixo: str) -> str | None:
    texto = str(valor or "").strip().rstrip("/").split("/")[-1].upper()
    return texto if re.fullmatch(rf"{re.escape(prefixo)}\d+", texto) else None


def _normalizar_orcid(valor: Any) -> str | None:
    achado = re.search(r"\d{4}-\d{4}-\d{4}-[\dXx]{4}", str(valor or ""))
    return achado.group(0).upper() if achado else None
