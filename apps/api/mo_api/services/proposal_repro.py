"""Proposal-scoped access to the existing Repro service, never to raw shell tools."""
from __future__ import annotations

import asyncio
import hashlib

from sqlmodel import Session, select

from ..agents.tools.registry import sanitize_summary
from ..models.agent import AgentToolError, AgentToolResult
from ..repro.capabilities import capabilities
from ..repro.public_view import public_run_view
from ..repro.service import ReproError, get_repro_service
from ..repro.sources import SourceError
from ..storage.repro_memory_tables import ReproProjectTable, ReproRunTable
from .proposal_service import ProposalError, ProposalService


def _creation_key(cid: str, call_id: str) -> str:
    return f"proposal-repro:{cid}:{call_id}"


def _result_view(run) -> dict:
    data = public_run_view(run, verify_live_evidence=True)
    plan = data.get('plan') or {}
    missing = set(data.get('unavailable_evidence') or [])
    verified = [step for step in data.get('steps', []) if step.get('verified') is True
                and step.get('id') not in missing and step.get('target_checks')
                and (step.get('logs') or {}).get('stdout', {}).get('sha256')]
    refs = [f"repro-run:{data['id']}:{step['id']}" for step in verified]
    view = sanitize_summary({
        'run_id': data['id'], 'title': data.get('title'), 'status': data['status'],
        'stage': data.get('stage_zh'), 'plan_version': plan.get('version'), 'plan_hash': plan.get('hash'),
        'goal': plan.get('notes'), 'target': plan.get('target'), 'blockers': plan.get('blockers', []),
        'minimum_validation': plan.get('minimum_validation'), 'authorization': plan.get('authorization'),
        'target_metrics': data.get('target_metrics', []),
        'verification': data.get('verification') if refs and not missing else None,
        'recorded_verdict': data.get('verdict_zh'), 'finding': data.get('summary') if refs and not missing else None,
        'evidence_status': 'verified' if refs else 'unavailable' if missing else 'not_verified',
        'report_md': (data.get('report_md') or '')[:6000] if refs and not missing else '',
        'evidence_notice': data.get('evidence_notice'), 'evidence_ids': refs,
        'pending_questions': data.get('pending_questions', []),
        'error': data.get('error'), 'previous_run_id': plan.get('previous_run_id'),
        **capabilities(run, data),
    }, max_chars=6000)
    status = {'awaiting_approval': '等待审阅计划', 'approved': '已批准，尚未开始', 'preparing': '正在准备执行',
              'running': '正在运行', 'needs_user': '等待补充或确认', 'done': '已结束', 'failed': '运行失败',
              'cancelled': '已取消', 'interrupted': '已中断', 'blocked': '等待处理阻断条件'}.get(view['status'], '请查看详情')
    view['summary'] = f"复现「{view.get('title') or '未命名'}」：{status}。"
    return view


class ProposalReproService:
    def __init__(self, session: Session):
        self.session = session

    def _ids(self, cid: str, run_id: str | None = None):
        query = (select(ReproRunTable.id).join(ReproProjectTable, ReproRunTable.project_id == ReproProjectTable.id)
                 .where(ReproProjectTable.notebook_id == cid)
                 .order_by(ReproRunTable.started_at.desc(), ReproRunTable.id.desc()))
        if run_id is not None:
            query = query.where(ReproRunTable.id == run_id)
        ids = list(self.session.exec(query.limit(20)).all())
        self.session.rollback()  # no pooled transaction across Repro/network/model work
        return ids

    def inspect(self, cid: str, run_id: str) -> dict:
        if not self._ids(cid, run_id):
            raise ReproError('RUN_NOT_FOUND', '当前开题没有这条复现记录。')
        run = get_repro_service().get(run_id)
        if (run.to_dict().get('plan') or {}).get('research_study'):
            raise ReproError('RESEARCH_RUN_MANAGED', '内置实验请使用原实验卡查看和操作。')
        return _result_view(run)

    def list(self, cid: str) -> list[dict]:
        service = get_repro_service()
        items = []
        for run_id in self._ids(cid):
            try:
                data = service.get(run_id).to_dict()
            except ReproError as exc:
                if exc.code != "RUN_NOT_FOUND":
                    raise
                continue
            if not (data.get("plan") or {}).get("research_study"):
                items.append(sanitize_summary({
                    "run_id": run_id, "title": data.get("title"), "status": data["status"],
                    "attempt": data.get("attempt"),
                }))
        return items

    async def invoke(self, action: str, arguments: dict, *, mutation_id: str | None):
        args = dict(arguments)
        cid = args.pop('notebook_id')
        proposals = ProposalService(self.session)
        try:
            proposals.require(cid)
            if action not in {'repro.list_runs', 'repro.inspect'}:
                proposals.ensure_editable(cid)
            self.session.rollback()
            service = get_repro_service()
            if action == 'repro.list_runs':
                items = self.list(cid)
                return AgentToolResult(ok=True, data={'items': items, 'summary': f'找到 {len(items)} 条本开题的近期复现记录。'},
                                       next_action='读取选中复现的当前状态，避免重复创建。')
            if action == 'repro.prepare':
                if not mutation_id:
                    raise ReproError('REPRO_CONTEXT_REQUIRED', '无法确认本次准备请求，请重新发起。')
                key = _creation_key(cid, mutation_id)
                run_id = hashlib.sha256(key.encode()).hexdigest()[:12]
                if not self._ids(cid, run_id):
                    store = service.sources()
                    preview = await asyncio.to_thread(
                        store.preview if args['source_kind'] == 'local' else store.preview_https, args['source'])
                    source = await asyncio.to_thread(store.import_source, preview['preview_id'], preview['manifest_hash'])
                    await service.create_planned(
                        source['source_id'], notes=args['goal'], mode=args['mode'], notebook_id=cid,
                        verification_target=args.get('verification_target'),
                        propose_minimum=args['mode'] == 'reproduce' and args.get('verification_target') is None,
                        approval_mode='reviewed_plan' if args.get('verification_target') and args['mode'] == 'reproduce' else None,
                        creation_key=key,
                    )
                data = self.inspect(cid, run_id)
            else:
                run_id = args['run_id']
                data = self.inspect(cid, run_id)
                if action in {'repro.start', 'repro.recover'}:
                    if args['plan_version'] != data['plan_version'] or args['plan_hash'] != data['plan_hash']:
                        raise ReproError('PLAN_CHANGED', '复现计划已变化，请重新读取并审阅。')
                    if action == 'repro.start':
                        run = await service.execute(run_id, args['plan_version'], args['plan_hash'])
                    else:
                        run = await service.recover(run_id, args['plan_version'], args['plan_hash'])
                    data = self.inspect(cid, run.to_dict()['id'])
                elif action != 'repro.inspect':
                    raise ReproError('UNKNOWN_REPRO_ACTION', '不支持此复现操作。')
            return AgentToolResult(ok=True, data=data, evidence_ids=data.get('evidence_ids', []),
                next_action='打开复现工作台审阅当前计划或运行结果；批准计划与开始执行是独立操作。')
        except (ReproError, SourceError, ProposalError) as exc:
            self.session.rollback()
            return AgentToolResult(ok=False, error=AgentToolError(
                code=exc.code, message=str(sanitize_summary(str(exc))),
                resolution='Read the current workbench state. Do not retry mutations blindly.', retryable=False,
                user_message=str(sanitize_summary(str(exc))), user_next='查看复现工作台中的当前条件后继续。',
            ))
