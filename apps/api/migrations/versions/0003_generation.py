"""Persistent generation jobs, conservative budget reservations and provenance."""
from alembic import op
import sqlalchemy as sa

revision='0003'
down_revision='0002'


def upgrade():
    op.add_column('assets',sa.Column('generation_metadata',sa.JSON(),nullable=True))
    op.create_table('generation_budgets',sa.Column('id',sa.String(),primary_key=True),sa.Column('reserved_usd',sa.Float(),nullable=False),sa.Column('active_job_id',sa.String()),sa.Column('created_at',sa.String(),nullable=False))
    columns=[sa.Column('id',sa.String(),primary_key=True),sa.Column('project_id',sa.String(),sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('source_asset_id',sa.String(),sa.ForeignKey('assets.id'),nullable=False)]
    for name in ['source_scene_id','remote_id','budget_id','output_asset_id','original_output','error','approved_at','deadline_at']:
        columns.append(sa.Column(name,sa.Text() if name=='error' else sa.String(),nullable=True))
    for name in ['client_request_id','model_id','model_version','workflow_version','provider','configuration_hash','status','quote_token','quote_expires_at','decision','created_at','updated_at']:
        columns.append(sa.Column(name,sa.String(),nullable=False,unique=name=='client_request_id'))
    for name in ['parameters','quote','events']:columns.append(sa.Column(name,sa.JSON(),nullable=False))
    columns += [sa.Column('output_metadata',sa.JSON(),nullable=True),sa.Column('progress',sa.Float(),nullable=False),sa.Column('reserved_usd',sa.Float(),nullable=False),sa.Column('max_cost_usd',sa.Float()),sa.Column('actual_cost_usd',sa.Float()),sa.Column('submission_started',sa.Boolean(),nullable=False),sa.Column('retry_count',sa.Integer(),nullable=False)]
    op.create_table('generation_jobs',*columns)
    op.create_index('ix_generation_jobs_project_id','generation_jobs',['project_id'])
    op.create_index('ix_generation_jobs_status','generation_jobs',['status'])


def downgrade():
    op.drop_table('generation_jobs');op.drop_table('generation_budgets')
    with op.batch_alter_table('assets') as batch:batch.drop_column('generation_metadata')
