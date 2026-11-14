"""Persistent OpenAI Director spending reservations and token usage."""
from alembic import op
import sqlalchemy as sa

revision='0004'
down_revision='0003'

def upgrade():
    op.create_table('director_budgets',sa.Column('id',sa.String(),primary_key=True),sa.Column('reserved_usd',sa.Float(),nullable=False))
    op.create_table('director_usage',
        sa.Column('id',sa.String(),primary_key=True),sa.Column('request_id',sa.String(),unique=True,nullable=False),
        sa.Column('project_id',sa.String(),nullable=False),sa.Column('budget_id',sa.String(),nullable=False),
        sa.Column('provider',sa.String(),nullable=False),sa.Column('model',sa.String(),nullable=False),
        sa.Column('status',sa.String(),nullable=False),sa.Column('reserved_usd',sa.Float(),nullable=False),
        sa.Column('accounted_usd',sa.Float(),nullable=False),sa.Column('quote',sa.JSON(),nullable=False),
        sa.Column('tokens',sa.JSON()),sa.Column('response_id',sa.String()),sa.Column('created_at',sa.String(),nullable=False))
    op.create_index('ix_director_usage_project_id','director_usage',['project_id'])

def downgrade():
    op.drop_index('ix_director_usage_project_id','director_usage')
    op.drop_table('director_usage');op.drop_table('director_budgets')
