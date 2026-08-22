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


class Estimate(BaseModel):
    """Belief about the fair gross total t of one line item.

    t = 0 with probability 1 - p_covered, and lognormal(median, sigma) otherwise.
    """

    position: int
    p_covered: float
    median: float
    sigma: float  # log-space standard deviation; 0.3 means roughly +-30%
    stated_value: float | None = None  # the documents state the fair value outright: t is known
    # the monetary ceiling the policy applies to the line, t = min(fair value, ceiling): none,
    # per_item_sublimit, agreed_value, sum_insured or other
    cap_kind: str = "none"
    cap: float | None = None  # the ceiling's stated gross total; None when unstated
    kind: str = "service"  # service (labour, rental, fees) or goods (replacement product)
    trade: str = ""  # LLM-assessed trade (maler, sanitaer, ...), matches data/prices.csv;
    # used as the bucket key for the per-item submission log (c2f/eval_ingest.py)
    llm_median: float | None = None
    grounded_median: float | None = None
    grounded_supported_median: float | None = None
    grounded_confidence: float = 0.0
    grounded_eligible: bool = False
    grounded_sources: list[str] = []
    reasoning: str = ""


class Submission(BaseModel):
    position: int = Field(ge=1)
    charge: float = Field(ge=0)  # a, gross total
    limit: float = Field(ge=0)  # b, gross total
