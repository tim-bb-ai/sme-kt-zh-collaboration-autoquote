from pathlib import Path

from loguru import logger
from pydantic import BaseModel

from auto_quote.controllers.staff_directory import StaffDirectory
from auto_quote.errors import ConflictError
from auto_quote.models.user_profile import UserProfile, UserProfileInput


class StoredUsers(BaseModel):
    # The name of each user by the id of their browser session.
    names: dict[str, str] = {}


class UserProfileController:
    """Who uses the tool (Tim, 15.12.2026): one name per browser, so everybody in the company has their own on the same installation.

    The names are kept in a local JSON file. It is no login: anyone can set any person of the staff list.
    """

    def __init__(self, data_file: Path, staff_directory: StaffDirectory):
        self.data_file = data_file
        self.staff_directory = staff_directory

    # A name the staff list no longer has counts as not set, so nobody who left becomes the VK of a quote.
    def get_profile(self, user_id: str) -> UserProfile:
        name = self._read().names.get(user_id, "")
        if not name or self.staff_directory.lacks_sales_rep(name):
            return UserProfile()
        handler = self.staff_directory.handler_for(name)
        designer = self.staff_directory.designer_for(name)
        return UserProfile(name=name, handler=handler.name if handler else "", designer=designer.name if designer else "")

    def set_profile(self, user_id: str, profile: UserProfileInput) -> UserProfile:
        name = profile.name.strip()
        if name and self.staff_directory.lacks_sales_rep(name):
            raise ConflictError(f"«{name}» steht nicht in der Mitarbeitendenliste")
        member = self.staff_directory.member(name)
        names = {key: value for key, value in self._read().names.items() if key != user_id}
        if name:
            names[user_id] = member.name if member is not None else name
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.data_file.write_text(StoredUsers(names=names).model_dump_json(indent=2), encoding="utf-8")
        return self.get_profile(user_id)

    def _read(self) -> StoredUsers:
        if not self.data_file.is_file():
            return StoredUsers()
        try:
            return StoredUsers.model_validate_json(self.data_file.read_text(encoding="utf-8"))
        except ValueError as error:
            logger.warning(f"Users {self.data_file.name} not read: {error}")
            return StoredUsers()
