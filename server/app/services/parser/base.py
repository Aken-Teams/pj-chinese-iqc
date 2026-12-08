from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ParsedDie:
    site_no: Optional[int]
    bin: int
    x_coord: Optional[int]
    y_coord: Optional[int]
    electrical: dict[str, Optional[float]]  # param_name -> value


@dataclass
class ParsedWafer:
    wafer_id: str
    gross_die: int
    bin1_count: int
    cp_step: Optional[str] = None
    start_time: Optional[str] = None
    dies: list[ParsedDie] = field(default_factory=list)


@dataclass
class ParsedCpSpec:
    param_name: str
    lower_limit: Optional[float] = None
    upper_limit: Optional[float] = None
    unit: Optional[str] = None


@dataclass
class ParseResult:
    product_id: str
    lot_id: str
    mark_lot_id: Optional[str]
    test_program: Optional[str]
    vendor_code: str
    wafers: list[ParsedWafer]
    cp_specs: list[ParsedCpSpec]
    param_names: list[str]
    total_rows: int
    # When the wafers were tested, read from the file. None where the file
    # carries no stamp; the trend then falls back to the upload time.
    test_date: Optional[object] = None
    # 強茂 chip numbers (WAF…) the file names in its header or file name,
    # k / pcs folded. Identifies the chip when the vendor's own product name
    # (茂矽 "P40PJ009N60053") is not the site's 型號.
    wafer_parts: list = field(default_factory=list)


class BaseParser(ABC):
    @abstractmethod
    def parse(self, filepath: str) -> ParseResult:
        ...

    @abstractmethod
    def preview(self, filepath: str) -> dict:
        ...
