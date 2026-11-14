"""Initial local editor tables."""
from alembic import op
import sqlalchemy as sa

revision = '0001'
down_revision = None

def upgrade():
    op.create_table('projects', sa.Column('id', sa.String(), primary_key=True), sa.Column('name', sa.String(120), nullable=False), sa.Column('created_at', sa.String(), nullable=False), sa.Column('updated_at', sa.String(), nullable=False), sa.Column('revision', sa.Integer(), nullable=False), sa.Column('timeline', sa.JSON(), nullable=False))
    op.create_table('assets', sa.Column('id', sa.String(), primary_key=True), sa.Column('project_id', sa.String(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('name', sa.String(), nullable=False), sa.Column('kind', sa.String(), nullable=False), sa.Column('filename', sa.String(), nullable=False), sa.Column('thumbnail', sa.String()), sa.Column('duration', sa.Float(), nullable=False), sa.Column('width', sa.Integer(), nullable=False), sa.Column('height', sa.Integer(), nullable=False), sa.Column('size', sa.Integer(), nullable=False), sa.Column('waveform', sa.JSON(), nullable=False))
    op.create_index('ix_assets_project_id', 'assets', ['project_id'])
    op.create_table('revisions', sa.Column('id', sa.String(), primary_key=True), sa.Column('project_id', sa.String(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('number', sa.Integer(), nullable=False), sa.Column('timeline', sa.JSON(), nullable=False), sa.Column('created_at', sa.String(), nullable=False))
    op.create_index('ix_revisions_project_id', 'revisions', ['project_id'])
    op.create_table('render_jobs', sa.Column('id', sa.String(), primary_key=True), sa.Column('project_id', sa.String(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('status', sa.String(), nullable=False), sa.Column('progress', sa.Float(), nullable=False), sa.Column('snapshot', sa.JSON(), nullable=False), sa.Column('settings', sa.JSON(), nullable=False), sa.Column('error', sa.Text()), sa.Column('output', sa.String()), sa.Column('created_at', sa.String(), nullable=False))
    op.create_index('ix_render_jobs_project_id', 'render_jobs', ['project_id'])

def downgrade():
    for name in ['render_jobs', 'revisions', 'assets', 'projects']: op.drop_table(name)
