from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class MarginStep(BaseModel):
    # Position value in CHF up to which the step applies, and its Margen-Obergrenze in percent.
    up_to: float = Field(gt=0)
    percentage: float = Field(gt=0, lt=100)


class QuoteConfigurationInput(BaseModel):
    extra_margin_percentage: float = Field(ge=0)
    # Margen-Obergrenze in percent (Tim, 08.12.2026): an article entered new (URL or supplier offer) is sold at most at this margin;
    # None: no limit. See QuoteCalculationController._with_margin_cap.
    max_margin_percentage: float | None = Field(default=None, gt=0, lt=100)
    # The Margen-Obergrenze by the value of the position (Tim, 11.12.2026): when steps are set they replace the single value; above the
    # last step its percentage still applies.
    max_margin_steps: list[MarginStep] = []
    business_rules: str = Field(min_length=1)


class QuoteConfiguration(QuoteConfigurationInput):
    id: str
    create_timestamp: int
    update_timestamp: int


class QuoteConfigurationPreview(BaseModel):
    system_prompt: str
    prompt: str
    tools: list[dict[str, Any]]


class QuoteConfigurationDatabase(ABC):
    """
    Stores the single quote configuration shared by all users. The implementation is given the default it starts from, so reading it always
    returns one.
    """

    @abstractmethod
    async def get_quote_configuration(self) -> QuoteConfiguration:
        pass

    @abstractmethod
    async def update_quote_configuration(self, configuration_input: QuoteConfigurationInput) -> QuoteConfiguration:
        pass
