from pydantic import BaseModel


class UploadPreview(BaseModel):
    fileName: str
    wafersDetected: int
    diePerWafer: int | None
    dataRows: int
    format: str
    productId: str | None = None
    # False when productId is the one chosen at upload (the file names none).
    productFromFile: bool = True
    # The template takes the product at upload: confirming needs one chosen.
    productRequired: bool = False
    # What the template used for this file leaves unanswered - shown in red so
    # an incomplete template is not mistaken for a fault in the CP file.
    templateGaps: list[dict] = []
    templateName: str | None = None
    lotId: str | None = None
    paramNames: list[str] = []
    # Vendor auto-detected from the file content (independent of the user's
    # selection); lets the UI confirm/warn about the chosen vendor.
    detectedVendor: str | None = None
    detectedRows: int = 0
    # The site already has this lot (same 型號 and lot number): which wafers
    # this file would replace, so the uploader can choose overwrite or keep.
    existingLot: dict | None = None
    # 強茂's chip number (WAF…) for the lot's 型號, when known; and the 型號 a
    # WAF number in the file name points to, when the file names none.
    waferPartNo: str | None = None
    suggestedProduct: str | None = None
    # Phenitec: the file holds several lots (model + lot on every row).
    lotCount: int = 1
    lots: list[dict] = []


class UploadConfirmRequest(BaseModel):
    file_path: str
    vendor_code: str
    # Which 廠區 the lot belongs to. Ignored for a site user, who gets their
    # own; required of an admin, who has none — see _upload_domain.
    site: str = ""
    # 型號 chosen at upload, for files that do not name their product (广闳).
    # The file's own product still wins; the two disagreeing is refused.
    product_code: str | None = None
    # 批號 keyed in at upload. 璟茂 (2026-12-09): a lot shipped in parts is
    # named SK268218-01 and SK268218-01-A, but the CP file of the second part
    # may not carry the -A, so the person uploading types it. Single-lot files
    # only; blank keeps what the file says.
    lot_code: str | None = None
    # When the lot already holds some of these wafers: "overwrite" replaces
    # them (as before); "keep" files the upload as the lot's next version and
    # leaves the old one untouched.
    on_duplicate: str = "overwrite"
