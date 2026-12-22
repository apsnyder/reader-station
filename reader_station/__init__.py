from pathlib import Path
from tomllib import loads

project_file = Path(__file__).resolve().parent.parent / "pyproject.toml"
try:
    __version__ = loads(project_file.read_text(encoding="utf-8"))["project"]["version"]
except FileNotFoundError:
    __version__ = "dev"
