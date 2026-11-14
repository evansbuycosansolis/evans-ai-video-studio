"""Persistent conservative reservations. Dollar estimates are not provider invoices."""
import json
import math
from fastapi import HTTPException
from sqlalchemy import select,update
from .db import Session,DirectorBudget,DirectorUsage
from .llm_openai import responses_schema


def quote(settings,messages,schema):
    # UTF-8 bytes overestimate normal text tokenization; add protocol/schema overhead.
    # This remains an estimate, not an attested token count or provider billing cap.
    input_bound=len(json.dumps({'input':messages,'schema':responses_schema(schema)},ensure_ascii=False).encode('utf-8'))+2048
    known=settings.input_rate is not None and settings.output_rate is not None
    upper=math.ceil((input_bound*settings.input_rate*1.25+settings.max_tokens*settings.output_rate)/1e6*1e6)/1e6 if known else None
    return dict(input_token_bound=input_bound,max_output_tokens=settings.max_tokens,
        input_rate_usd_per_million=settings.input_rate,output_rate_usd_per_million=settings.output_rate,
        estimated_upper_usd=upper,request_limit_usd=settings.request_budget,
        note='Conservative byte-based estimate, including 1.25x input allowance. Provider billing remains authoritative.')


def reserve(settings,project_id,request_id,approved_cap,messages,schema):
    estimate=quote(settings,messages,schema)
    if approved_cap is None or approved_cap>settings.request_budget:
        raise HTTPException(422,'Approve a cost cap within the configured OpenAI per-request budget. No request sent.')
    if estimate['estimated_upper_usd'] is None:
        raise HTTPException(422,'Configure current OpenAI input/output token rates before approving a request. No request sent.')
    if estimate['estimated_upper_usd']>approved_cap:
        raise HTTPException(422,'Conservative token estimate exceeds the approved OpenAI request cap. No request sent.')
    with Session() as db:
        if db.scalar(select(DirectorUsage).where(DirectorUsage.request_id==request_id)):
            raise HTTPException(409,'This OpenAI request ID was already used. No duplicate request sent.')
        if not db.get(DirectorBudget,settings.budget_session):
            db.add(DirectorBudget(id=settings.budget_session,reserved_usd=0));db.flush()
        result=db.execute(update(DirectorBudget).where(DirectorBudget.id==settings.budget_session,
            DirectorBudget.reserved_usd+approved_cap<=settings.session_budget+1e-9).values(reserved_usd=DirectorBudget.reserved_usd+approved_cap))
        if result.rowcount!=1:raise HTTPException(422,'Persistent OpenAI session budget would be exceeded. No request sent.')
        entry=DirectorUsage(project_id=project_id,request_id=request_id,budget_id=settings.budget_session,
            model=settings.model,reserved_usd=approved_cap,accounted_usd=approved_cap,quote=estimate)
        db.add(entry);db.commit();return entry.id


def settle(entry_id,provider):
    with Session() as db:
        entry=db.get(DirectorUsage,entry_id)
        if not entry or entry.status!='reserved':return
        tokens=provider.last_usage
        valid=tokens and all(isinstance(tokens.get(k),int) and tokens[k]>=0 for k in ('input_tokens','output_tokens'))
        if valid:
            amount=math.ceil((tokens['input_tokens']*entry.quote['input_rate_usd_per_million']*1.25+tokens['output_tokens']*entry.quote['output_rate_usd_per_million'])/1e6*1e6)/1e6
            db.execute(update(DirectorBudget).where(DirectorBudget.id==entry.budget_id).values(reserved_usd=DirectorBudget.reserved_usd-entry.accounted_usd+amount))
            entry.accounted_usd=amount;entry.tokens=tokens;entry.status='usage_reported'
        else:entry.status='unknown_cost'  # Timeout/crash/refusal without usage keeps the full reservation.
        entry.response_id=provider.response_id
        db.commit()


def summary(settings):
    with Session() as db:
        ledger=db.get(DirectorBudget,settings.budget_session)
        used=ledger.reserved_usd if ledger else 0
        entries=list(db.scalars(select(DirectorUsage).where(DirectorUsage.budget_id==settings.budget_session).order_by(DirectorUsage.created_at.desc()).limit(50)))
        return dict(request_limit_usd=settings.request_budget,session_limit_usd=settings.session_budget,
            accounted_usd=used,available_usd=max(0,settings.session_budget-used),
            rates_configured=settings.input_rate is not None and settings.output_rate is not None,
            input_rate_usd_per_million=settings.input_rate,output_rate_usd_per_million=settings.output_rate,
            requests=[dict(id=e.id,model=e.model,status=e.status,accounted_usd=e.accounted_usd,tokens=e.tokens,created_at=e.created_at) for e in entries],
            note='Estimated token charges plus unknown-cost reservations; not an invoice or provider billing guarantee.')
