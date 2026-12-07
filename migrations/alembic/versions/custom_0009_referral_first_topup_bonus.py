"""add personal referral first topup bonus to users

Revision ID: custom_0009
Revises: custom_0008
Create Date: 2026-12-08

Персональная фиксированная награда пригласившему за первое пополнение реферала.
NULL — прежнее поведение (общая настройка или фикс уровня).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'custom_0009'
down_revision: Union[str, None] = 'custom_0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMN = 'referral_first_topup_bonus_kopeks'


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if 'users' not in inspector.get_table_names():
        return
    existing = {col['name'] for col in inspector.get_columns('users')}
    if _COLUMN not in existing:
        op.add_column('users', sa.Column(_COLUMN, sa.Integer(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if 'users' not in inspector.get_table_names():
        return
    existing = {col['name'] for col in inspector.get_columns('users')}
    if _COLUMN in existing:
        op.drop_column('users', _COLUMN)
