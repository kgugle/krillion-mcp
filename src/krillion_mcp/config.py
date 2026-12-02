from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_path


@dataclass(frozen=True)
class Config:
    data_dir: Path
    auto_sync: bool = True
    sync_interval: int = 3600

    @classmethod
    def default(cls) -> "Config":
        return cls(user_data_path("krillion-mcp", appauthor=False))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "krillion.sqlite"
