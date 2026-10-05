"""The vendor's public model number, so a limits sheet keyed on it can be read.

徐州 keeps two tables. The control standard
(PJXZ晶片CP data审核管控标准.xlsx) carries all three identifiers:

    PJXZ产品型号（封装） | JJW Product ID | JJW 对外型号
    PJA3401_R1_005A1    | J001A          | JMT3401LJ

and the system keys products on the middle one — J001A is what the CP files
themselves carry. Their newer 電性管控表, the one holding the 特規 limits, has
only the outer two:

    晶片供应商 | 晶片型号   | 强茂型号
    JJW捷捷微  | JMT3401LJ | PJA3401_R1_005A1

晶片型号 holds the same values as 对外型号 and 强茂型号 the same values as
PJXZ产品型号, so the sheet is perfectly identifiable — through a mapping the
system was throwing away. The exporter has always reserved a 對外型號 column
and always left it empty, and Product had nowhere to put it.

Recording it closes the loop: importing the control standard populates the
mapping, after which a sheet carrying only 对外型号 resolves to the right
product on its own. 15 of the 16 models in 徐州's 電性管控表 resolve from the
standard they have already sent.

Revision ID: 020
Revises: 019
"""
from alembic import op
import sqlalchemy as sa

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("external_code", sa.String(50), nullable=True))
    # Looked up by this whenever a sheet identifies products by model number
    # rather than by Product ID; scoped per site like product_code itself.
    op.create_index(
        "ix_products_external_code_domain", "products", ["external_code", "domain"]
    )


def downgrade() -> None:
    op.drop_index("ix_products_external_code_domain", table_name="products")
    op.drop_column("products", "external_code")
