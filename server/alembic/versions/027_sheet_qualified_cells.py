"""Room for a cell reference that names its own sheet.

VARCHAR(20) was sized for what a reference used to look like — "B4", or "4,2".
Then 金氏芯 arrived with its lot id on a summary page and its 13,000 dies on
another, so a reference has to say which sheet it means:

    Summary information!A5     22 characters
    Summary information!A8     22 characters

Twenty was two short, and MySQL answers that with 1406 Data too long, which
surfaces as a 500 at save time — after the wizard has already shown the value
read correctly, which makes it look like the setting was fine and the system
broke. Sheet names top out at 31 characters in Excel, so 120 leaves the same
headroom sheet_selector already has.

Revision ID: 027
Revises: 026
"""
from alembic import op
import sqlalchemy as sa

revision = "027"
down_revision = "026"
branch_labels = None
depends_on = None

CELLS = ("product_id_cell", "lot_id_cell", "wafer_id_cell", "test_date_cell")


def upgrade() -> None:
    for name in CELLS:
        op.alter_column("vendor_formats", name,
                        existing_type=sa.String(20), type_=sa.String(120),
                        existing_nullable=True)


def downgrade() -> None:
    # Truncating would silently drop the sheet name and leave a reference
    # pointing at the wrong sheet, so anything too long is cleared instead.
    for name in CELLS:
        op.execute(
            "UPDATE vendor_formats SET %s = NULL WHERE CHAR_LENGTH(%s) > 20"
            % (name, name))
        op.alter_column("vendor_formats", name,
                        existing_type=sa.String(120), type_=sa.String(20),
                        existing_nullable=True)
