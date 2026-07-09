"""Application configuration. All values overridable via environment variables."""
import os
from pathlib import Path


class Settings:
    def __init__(self) -> None:
        self.db_path: str = os.environ.get(
            "TOKENCALC_DB_PATH", str(Path(__file__).resolve().parent.parent / "tokencalc.db")
        )
        self.currency: str = os.environ.get("TOKENCALC_CURRENCY", "USD")
        self.currency_symbol: str = os.environ.get("TOKENCALC_CURRENCY_SYMBOL", "$")
        # Daily pricing refresh by default; disable entirely for tests/offline use.
        self.enable_scheduler: bool = os.environ.get("TOKENCALC_ENABLE_SCHEDULER", "1") == "1"
        self.refresh_interval_hours: int = int(os.environ.get("TOKENCALC_REFRESH_HOURS", "24"))
        # Network fetchers can be disabled wholesale (offline mode / CI).
        self.enable_fetchers: bool = os.environ.get("TOKENCALC_ENABLE_FETCHERS", "1") == "1"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path}"


settings = Settings()
