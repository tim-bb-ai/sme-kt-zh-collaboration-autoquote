from pathlib import Path

from loguru import logger

from auto_quote.models.app_settings import AppSettings


class AppSettingsController:
    """The tool's settings from the admin, kept in a local JSON file; without the file the defaults apply."""

    def __init__(self, data_file: Path):
        self.data_file = data_file

    def get_settings(self) -> AppSettings:
        if not self.data_file.is_file():
            return AppSettings()
        try:
            return AppSettings.model_validate_json(self.data_file.read_text(encoding="utf-8"))
        except ValueError as error:
            logger.warning(f"Settings {self.data_file.name} not read, defaults apply: {error}")
            return AppSettings()

    def set_settings(self, settings: AppSettings) -> AppSettings:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.data_file.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
        return settings
