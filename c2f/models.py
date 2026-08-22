from pydantic import BaseModel, Field


class LineItem(BaseModel):
    position: int = Field(ge=1, description="the positive POS. number printed on the invoice")
    description: str
    quantity: float
    unit: str


class Case(BaseModel):
    case_id: str
    policy: str
    description: str
    invoice_text: str
    invoice_pdf: str
    image_paths: list[str] = []  # invoice page renders and case photos


class ValueScenario(BaseModel):
    """One conditional fair-value hypothesis for a covered line item."""

    value: float = Field(ge=0)
    probability: float = Field(ge=0, le=1)


class Estimate(BaseModel):
    """Belief about the fair gross total t of one line item.

    t = 0 with probability 1 - p_covered. Conditional fair value is either the explicit
    scenario distribution, when present, or lognormal(median, sigma).
    """

    position: int
    p_covered: float
    median: float
    sigma: float  # log-space standard deviation; 0.3 means roughly +-30%
    stated_value: float | None = None  # the documents state the fair value outright: t is known
    kind: str = "service"  # service (labour, rental, fees) or goods (replacement product)
    trade: str = ""  # LLM-assessed trade (maler, sanitaer, ...), matches data/prices.csv;
    # used as the bucket key for market-consensus tracking (c2f/eval_ingest.py)
    scenarios: list[ValueScenario] = Field(default_factory=list)
    reasoning: str = ""


class Opponents(BaseModel):
    """How the field prices relative to the true t, in log space.

    Opponent charge: log a = log t + N(charge_bias, charge_sigma^2).
    Opponent limit:  log b = log t + N(limit_bias, limit_sigma^2).
    Defaults are a cautious guess; refit from round logs (docs/math.md section 6).
    """

    charge_bias: float = -0.05
    charge_sigma: float = 0.15
    limit_bias: float = -0.05
    limit_sigma: float = 0.3
    # Prior, not fitted: nothing in fit.py estimates it. c2f.monte_carlo treats a positive
    # opponent charge as coverage evidence, and how strong depends entirely on this number.
    coverage_error: float = Field(
        default=0.1,
        ge=0,
        le=1,
        description="probability an opponent flips whether an item is covered",
    )


class Submission(BaseModel):
    position: int = Field(ge=1)
    charge: float = Field(ge=0)  # a, gross total
    limit: float = Field(ge=0)  # b, gross total
