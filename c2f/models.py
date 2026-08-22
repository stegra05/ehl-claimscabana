from pydantic import BaseModel


class LineItem(BaseModel):
    position: int
    description: str
    quantity: float
    unit: str


class Case(BaseModel):
    case_id: str
    policy: str
    description: str
    items: list[LineItem]
    image_paths: list[str] = []


class Estimate(BaseModel):
    """Posterior over the fair gross total t of one line item, lognormal."""

    position: int
    covered: bool
    median: float
    sigma: float  # log-space standard deviation; 0.3 means roughly +-30%
    reasoning: str = ""


class Opponents(BaseModel):
    """How the field prices relative to the true t, in log space.

    Opponent charge: log a = log t + N(charge_bias, charge_sigma^2).
    Opponent limit:  log b = log t + N(limit_bias, limit_sigma^2).
    Defaults are a cautious guess; refit from round logs (docs/math.md section 5).
    """

    charge_bias: float = -0.05
    charge_sigma: float = 0.3
    limit_bias: float = -0.05
    limit_sigma: float = 0.3


class Submission(BaseModel):
    position: int
    charge: float  # a, gross total
    limit: float  # b, gross total
