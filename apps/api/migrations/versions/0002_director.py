"""Persist conversations, approval plans, and edit descriptions."""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'


def upgrade():
    with op.batch_alter_table('revisions') as batch:
        batch.add_column(sa.Column('description', sa.String(500), nullable=False, server_default='Manual edit'))
        batch.add_column(sa.Column('plan_id', sa.String(), nullable=True))
    op.create_table('ai_conversation',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('project_id', sa.String(), sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('role', sa.String(), nullable=False), sa.Column('content', sa.Text(), nullable=False),
        sa.Column('plan_id', sa.String()), sa.Column('created_at', sa.String(), nullable=False))
    op.create_index('ix_ai_conversation_project_id', 'ai_conversation', ['project_id'])
    op.create_table('editing_plans',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('project_id', sa.String(), sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False), sa.Column('status', sa.String(), nullable=False),
        sa.Column('description', sa.String(500), nullable=False), sa.Column('operations', sa.JSON(), nullable=False),
        sa.Column('changes', sa.JSON(), nullable=False), sa.Column('affected_ids', sa.JSON(), nullable=False),
        sa.Column('destructive', sa.Boolean(), nullable=False), sa.Column('before', sa.JSON(), nullable=False),
        sa.Column('after', sa.JSON(), nullable=False), sa.Column('provider', sa.String(), nullable=False),
        sa.Column('model', sa.String(), nullable=False), sa.Column('created_at', sa.String(), nullable=False))
    op.create_index('ix_editing_plans_project_id', 'editing_plans', ['project_id'])


def downgrade():
    op.drop_table('editing_plans')
    op.drop_table('ai_conversation')
    with op.batch_alter_table('revisions') as batch:
        batch.drop_column('plan_id')
        batch.drop_column('description')
