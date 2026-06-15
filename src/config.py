from pathlib import Path


# Pasta raiz do projeto
BASE_DIR = Path(__file__).resolve().parents[1]

# Pastas principais
DATA_DIR = BASE_DIR / "data"
INPUT_DIR = DATA_DIR / "input"

# Arquivo de universidades
UNIVERSIDADES_PATH = INPUT_DIR / "universidades_sudeste.json"