from pydantic import BaseModel


# Settings of the whole tool, changed in the admin and kept in the local data folder.
class AppSettings(BaseModel):
    # Vorzeigemodus (Tim, 03.12.2026): when the tool is shown in workshops, every margin in the tool shows a made-up value between 20
    # and 25 %, so the real margins stay internal. Only the display changes; prices, checks and the handover use the real values.
    demo_mode: bool = False
