from pathlib import Path


# Pasta raiz do projeto
BASE_DIR = Path(__file__).resolve().parents[1]

# Pastas principais
DATA_DIR = BASE_DIR / "data"
INPUT_DIR = DATA_DIR / "input"
PROCESSED_DIR = DATA_DIR / "processed"

# Arquivo de universidades
UNIVERSIDADES_PATH = INPUT_DIR / "universidades_sudeste.json"

# Arquivo bruto de trabalhos do OpenAlex
UF_WORKS_PATH = INPUT_DIR / "UF_works.csv"

# Saídas organizadas do OpenAlex
OPENALEX_PROCESSED_DIR = PROCESSED_DIR / "openalex"

OPENALEX_WORKS_DIR = OPENALEX_PROCESSED_DIR / "trabalhos"
OPENALEX_PROFESSORES_DIR = OPENALEX_PROCESSED_DIR / "professores"
OPENALEX_AUDITORIA_DIR = OPENALEX_PROCESSED_DIR / "auditoria"


# Arquivos da opção 5: separação dos trabalhos
UF_WORKS_COM_AUTHOR_IDS_PATH = (
    OPENALEX_WORKS_DIR / "UF_works_com_author_ids.csv"
)

UF_WORKS_SEM_AUTHOR_IDS_PATH = (
    OPENALEX_WORKS_DIR / "UF_works_sem_author_ids.csv"
)


# Base consolidada de professores por períodos ativos
PROFESSORES_PERIODOS_ATIVOS_GERAL_PATH = (
    BASE_DIR
    / "dados_portal_transparencia"
    / "professores_periodos_ativos"
    / "professores_magisterio_superior_periodos_ativos_geral.csv"
)


# Arquivos finais da opção 6: professores
OPENALEX_MATCH_DIR = OPENALEX_PROFESSORES_DIR

OPENALEX_MATCH_COM_AUTHOR_ID_PATH = (
    OPENALEX_PROFESSORES_DIR
    / "professores_openalex_rodada1_com_author_id.csv"
)

OPENALEX_MATCH_ACEITOS_CONSERVADOR_PATH = (
    OPENALEX_PROFESSORES_DIR
    / "professores_openalex_rodada1_aceitos_conservador.csv"
)

OPENALEX_MATCH_PENDENTES_REVISAO_PATH = (
    OPENALEX_PROFESSORES_DIR
    / "professores_openalex_rodada1_pendentes_revisao.csv"
)


# Arquivos de auditoria da opção 6
OPENALEX_MATCH_TODOS_ELEGIVEIS_PATH = (
    OPENALEX_AUDITORIA_DIR
    / "professores_openalex_rodada1_todos_elegiveis_auditoria.csv"
)

OPENALEX_MATCH_OCORRENCIAS_PATH = (
    OPENALEX_AUDITORIA_DIR
    / "openalex_ocorrencias_professores_rodada1.csv"
)

OPENALEX_MATCH_NOMES_NAO_ELEGIVEIS_PATH = (
    OPENALEX_AUDITORIA_DIR
    / "professores_openalex_rodada1_nomes_nao_elegiveis.csv"
)
