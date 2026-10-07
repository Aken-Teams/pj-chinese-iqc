from pydantic import BaseModel


class SpcDataPoint(BaseModel):
    waferId: str
    value: float
    isOoc: bool = False
    oocReason: str | None = None  # 'ucl' | 'lcl' | 'run' | 'trend'


class SpcResponse(BaseModel):
    param: str
    dataPoints: list[SpcDataPoint]
    # Wafers in scope. An X-bar chart plots one point per wafer and needs at
    # least two to have a mean to control against, so a single-wafer lot comes
    # back empty — which read as "no data" when the data is there and it is
    # the chart that does not apply.
    waferCount: int = 0
    grandMean: float
    ucl: float
    lcl: float
    sigma2Upper: float
    sigma2Lower: float


class DistributionResponse(BaseModel):
    param: str
    mean: float
    stdev: float
    cpk: float | None
    bins: list[float]
    counts: list[int]


class CorrelationPair(BaseModel):
    paramA: str
    paramB: str
    correlation: float


class CorrelationResponse(BaseModel):
    params: list[str]
    matrix: list[list[float]]
