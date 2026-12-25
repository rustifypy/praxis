from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """What the environment and `.env` say.

    Four settings live only here, because they are read before anything else can be: where the
    database is (`data_dir`), where the portal listens, and where Agents are found. Everything
    else is chosen in the portal and stored in the database (`core.preferences`); a name below
    that is set in the environment overrides the stored value, and Setup shows it locked. None
    means "not set", which is how an override is told apart from a value that happens to equal
    the default.

    `pydantic-settings` reads `.env` without putting anything in `os.environ`, so every SDK is
    handed its key explicitly.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    data_dir: str = "~/.praxis"
    # Relative on purpose, and deliberately not under `data_dir`: an Agent beside the code is an
    # Agent in git, which is what makes the prose deciding a model's behaviour diffable. The cost
    # is that Agents are found relative to where `praxis` was launched — set an absolute path here
    # to pin them.
    agents_dir: str = "agents"
    web_host: str = "127.0.0.1"
    web_port: int = 8420

    # --- overrides of what Setup › Assistant stores (`preferences.Preferences`) ---
    query_model: str | None = None
    modelgen_model: str | None = None
    reasoning_effort: str | None = None
    reasoning_summary: str | None = None
    on_provider_change: str | None = None
    max_rows: int | None = None
    query_timeout_s: float | None = None
    agent_max_rows: int | None = None
    lookup_max_values: int | None = None
    approve_scripts: bool | None = None

    # --- overrides of a provider's stored fields (`preferences.FORMS`) ---
    # Keys are kept out of `repr`, so a traceback that prints the settings prints no secret.
    azure_openai_api_key: str | None = Field(None, repr=False)
    azure_openai_endpoint: str | None = None
    azure_openai_api_version: str | None = None
    azure_openai_deployment: str | None = None
    openai_api_key: str | None = Field(None, repr=False)
    openai_base_url: str | None = None
    openai_compatible_base_url: str | None = None
    openai_compatible_api_key: str | None = Field(None, repr=False)
    anthropic_api_key: str | None = Field(None, repr=False)
    google_api_key: str | None = Field(None, repr=False)
    ollama_base_url: str | None = None
    ollama_reasoning: bool | None = None
    litellm_api_key: str | None = Field(None, repr=False)
    litellm_api_base: str | None = None

    @property
    def dir_path(self) -> Path:
        return Path(self.data_dir).expanduser()

    @property
    def db_path(self) -> Path:
        return self.dir_path / "praxis.db"

    @property
    def agents_path(self) -> Path:
        # Not `expanduser` alone: a relative `agents_dir` resolves against the launch directory,
        # which is the whole point of it, and `resolve` is what makes that explicit rather than
        # dependent on whoever calls `os.chdir` next.
        return Path(self.agents_dir).expanduser().resolve()


settings = Settings()
