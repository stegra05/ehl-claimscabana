from pydantic import BaseModel, Field


class LineItem(BaseModel):
    position: int = Field(description="the POS. number printed on the invoice, 1-based")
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


class Estimate(BaseModel):
    """Belief about the fair gross total t of one line item.

    t = 0 with probability 1 - p_covered, else lognormal(median, sigma).
    """

    position: int
    p_covered: float
    median: float
    sigma: float  # log-space standard deviation; 0.3 means roughly +-30%
    stated_value: float | None = None  # the documents state the fair value outright: t is known
    kind: str = "service"  # service (labour, rental, fees) or goods (replacement product)
    trade: str = ""  # LLM-assessed trade (maler, sanitaer, ...), matches data/prices.csv;
    # used as the bucket key for market-consensus tracking (c2f/eval_ingest.py)
    reasoning: str = ""


class Opponents(BaseModel):
    """How the field prices relative to the true t, in log space.

    Opponent charge: log a = log t + N(charge_bias, charge_sigma^2).
    Opponent limit:  log b = log t + N(limit_bias, limit_sigma^2).
    Defaults are a cautious guess; refit from round logs (docs/math.md section 5).
    """

    charge_bias: float = -0.05
    charge_sigma: float = 0.15
    limit_bias: float = -0.05
    limit_sigma: float = 0.3


class Submission(BaseModel):
    position: int
    charge: float  # a, gross total
    limit: float  # b, gross total
