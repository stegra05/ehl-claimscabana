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


class Submission(BaseModel):
    position: int
    charge: float  # a, gross total
    limit: float  # b, gross total
