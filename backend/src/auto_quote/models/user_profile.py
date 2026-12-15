from pydantic import BaseModel


# The person who uses the tool in this browser, set in the admin: their quotes start with them as VK.
class UserProfileInput(BaseModel):
    name: str = ""


class UserProfile(UserProfileInput):
    # The ABW and the graphic designer who work with the person; handler stays empty while no ABW is assigned.
    handler: str = ""
    designer: str = ""
