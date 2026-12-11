from pydantic import BaseModel


# Settings of the whole tool, changed in the admin and kept in the local data folder.
class AppSettings(BaseModel):
    # Vorzeigemodus (Tim, 03.12.2026): when the tool is shown in workshops, every margin in the tool shows a made-up value between 20
    # and 25 %, so the real margins stay internal. Only the display changes; prices, checks and the handover use the real values.
    demo_mode: bool = False
    # Margin bands of the tool (DB in percent of the sales price): from good_margin_percent green, from min_margin_percent amber, below
    # red; below min_margin_percent the quote total needs the salesperson's confirmation before the ERP handover. The company's values
    # are internal and live only in the local settings file; None: no bands and no confirmation.
    good_margin_percent: float | None = None
    min_margin_percent: float | None = None
