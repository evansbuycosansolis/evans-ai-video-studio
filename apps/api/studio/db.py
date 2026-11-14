from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import create_engine, String, Text, Float, Integer, JSON, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import DATABASE_URL

def uid(): return str(uuid4())
def now(): return datetime.now(timezone.utc).isoformat()

class Base(DeclarativeBase): pass

class Project(Base):
    __tablename__ = 'projects'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[str] = mapped_column(String, default=now)
    updated_at: Mapped[str] = mapped_column(String, default=now)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    timeline: Mapped[dict] = mapped_column(JSON)

class MediaAsset(Base):
    __tablename__ = 'assets'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)
    filename: Mapped[str] = mapped_column(String)
    thumbnail: Mapped[str | None] = mapped_column(String, nullable=True)
    duration: Mapped[float] = mapped_column(Float, default=0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    size: Mapped[int] = mapped_column(Integer)
    waveform: Mapped[list] = mapped_column(JSON, default=list)

class Revision(Base):
    __tablename__ = 'revisions'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    number: Mapped[int] = mapped_column(Integer)
    timeline: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String, default=now)
    description: Mapped[str] = mapped_column(String(500), default='Manual edit')
    plan_id: Mapped[str | None] = mapped_column(String, nullable=True)

class AIConversation(Base):
    __tablename__ = 'ai_conversation'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    role: Mapped[str] = mapped_column(String)
    content: Mapped[str] = mapped_column(Text)
    plan_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)

class EditingPlan(Base):
    __tablename__ = 'editing_plans'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String, default='pending')
    description: Mapped[str] = mapped_column(String(500))
    operations: Mapped[list] = mapped_column(JSON)
    changes: Mapped[list] = mapped_column(JSON)
    affected_ids: Mapped[list] = mapped_column(JSON)
    destructive: Mapped[bool] = mapped_column(default=False)
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    provider: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, default=now)

class DirectorBudget(Base):
    __tablename__ = 'director_budgets'
    id: Mapped[str] = mapped_column(String,primary_key=True)
    reserved_usd: Mapped[float] = mapped_column(Float,default=0)


class DirectorUsage(Base):
    __tablename__ = 'director_usage'
    id: Mapped[str] = mapped_column(String,primary_key=True,default=uid)
    request_id: Mapped[str] = mapped_column(String,unique=True)
    project_id: Mapped[str] = mapped_column(String,index=True)
    budget_id: Mapped[str] = mapped_column(String)
    provider: Mapped[str] = mapped_column(String,default='openai')
    model: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String,default='reserved')
    reserved_usd: Mapped[float] = mapped_column(Float)
    accounted_usd: Mapped[float] = mapped_column(Float)
    quote: Mapped[dict] = mapped_column(JSON)
    tokens: Mapped[dict | None] = mapped_column(JSON,nullable=True)
    response_id: Mapped[str | None] = mapped_column(String,nullable=True)
    created_at: Mapped[str] = mapped_column(String,default=now)


class RenderJob(Base):
    __tablename__ = 'render_jobs'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    status: Mapped[str] = mapped_column(String, default='queued')
    progress: Mapped[float] = mapped_column(Float, default=0)
    snapshot: Mapped[dict] = mapped_column(JSON)
    settings: Mapped[dict] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    output: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)

class GenerationBudget(Base):
    __tablename__ = 'generation_budgets'
    id: Mapped[str] = mapped_column(String, primary_key=True)
    reserved_usd: Mapped[float] = mapped_column(Float, default=0)
    active_job_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)

class GenerationJob(Base):
    __tablename__ = 'generation_jobs'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    source_asset_id: Mapped[str] = mapped_column(ForeignKey('assets.id'))
    source_scene_id: Mapped[str | None] = mapped_column(String, nullable=True)
    client_request_id: Mapped[str] = mapped_column(String, unique=True)
    model_id: Mapped[str] = mapped_column(String)
    model_version: Mapped[str] = mapped_column(String)
    workflow_version: Mapped[str] = mapped_column(String)
    parameters: Mapped[dict] = mapped_column(JSON)
    provider: Mapped[str] = mapped_column(String)
    configuration_hash: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default='awaiting_approval', index=True)
    progress: Mapped[float] = mapped_column(Float, default=0)
    remote_id: Mapped[str | None] = mapped_column(String, nullable=True)
    quote: Mapped[dict] = mapped_column(JSON)
    quote_token: Mapped[str] = mapped_column(String, default=uid)
    quote_expires_at: Mapped[str] = mapped_column(String)
    budget_id: Mapped[str | None] = mapped_column(String, nullable=True)
    reserved_usd: Mapped[float] = mapped_column(Float, default=0)
    max_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    submission_started: Mapped[bool] = mapped_column(default=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    output_asset_id: Mapped[str | None] = mapped_column(String, nullable=True)
    original_output: Mapped[str | None] = mapped_column(String, nullable=True)
    output_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    decision: Mapped[str] = mapped_column(String, default='unreviewed')
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    events: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(String, default=now)
    updated_at: Mapped[str] = mapped_column(String, default=now)
    approved_at: Mapped[str | None] = mapped_column(String, nullable=True)
    deadline_at: Mapped[str | None] = mapped_column(String, nullable=True)

# Metadata follows the asset even when a timeline insertion is undone.
MediaAsset.generation_metadata = mapped_column(JSON, nullable=True)

engine = create_engine(DATABASE_URL, connect_args={'check_same_thread': False} if DATABASE_URL.startswith('sqlite') else {})
Session = sessionmaker(engine, expire_on_commit=False)
