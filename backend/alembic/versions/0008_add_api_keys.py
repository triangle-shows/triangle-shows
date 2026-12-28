"""Alembic migration 0008: add api_keys and api_key_usage for partner access (#62).

Role: Backs the keys the owner issues to known partners for GET /api/events and
GET /api/events/{id}. api_keys holds one row per issued key (only its SHA-256 is
stored); api_key_usage counts requests per key per UTC day and is also what enforces
the daily cap.

Additive: two new tables that nothing existing reads, and no existing table is locked or
changed.

Rolling back is NOT just a matter of redeploying older code. The app runs
`alembic upgrade head` on every boot, and code from before this migration does not know
revision 0008, so against a database at 0008 it fails to start: the whole site, not only
the partner API. A code-only rollback is safe only once the startup check that skips the
upgrade when the database is ahead of the code is live (it is released separately, before
this). Without that check, roll back by first running `alembic downgrade 0007` with
*this* code, which drops both tables and so every issued key, and then redeploying the
older code.
Requires: A live PostgreSQL database at revision 0007.
"""

from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'api_keys',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('partner_name', sa.String(length=200), nullable=False),
        sa.Column('contact', sa.String(length=320), nullable=True),
        sa.Column('prefix', sa.String(length=16), nullable=False),
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('daily_limit', sa.Integer(), nullable=False, server_default='5000'),
        sa.Column('minute_limit', sa.Integer(), nullable=False, server_default='60'),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('created_by', sa.String(length=320), nullable=True),
        sa.Column('revoked_at', sa.DateTime(), nullable=True),
        sa.Column('revoked_by', sa.String(length=320), nullable=True),
        sa.UniqueConstraint('prefix', name='uq_api_keys_prefix'),
        sa.UniqueConstraint('key_hash', name='uq_api_keys_key_hash'),
        sa.CheckConstraint('daily_limit > 0', name='ck_api_keys_daily_limit_positive'),
        sa.CheckConstraint('minute_limit > 0', name='ck_api_keys_minute_limit_positive'),
    )
    op.create_table(
        'api_key_usage',
        sa.Column(
            'key_id', sa.Integer(),
            sa.ForeignKey('api_keys.id', ondelete='CASCADE', name='fk_api_key_usage_key_id'),
            primary_key=True,
        ),
        sa.Column('day', sa.Date(), primary_key=True),
        sa.Column('requests', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table('api_key_usage')
    op.drop_table('api_keys')
