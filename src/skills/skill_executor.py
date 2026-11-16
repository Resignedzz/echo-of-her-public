"""
技能执行器 — Skill Executor
执行任务计划（DAG），管理依赖、并行、重试、自循环

这是"她"的"执行"过程：按照计划一步步调用技能完成任务。
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from .base_skill import SkillContext, SkillResult
from .skill_manager import SkillManager
from .task_planner import TaskPlan, TaskNode

log = logging.getLogger(__name__)


@dataclass
class ExecutionState:
    """执行状态 — 用于实时反馈给前端"""
    plan: TaskPlan
    status: str = "pending"         # pending / running / completed / failed
    completed_nodes: set[str] = field(default_factory=set)
    running_nodes: set[str] = field(default_factory=set)
    failed_nodes: dict[str, str] = field(default_factory=dict)  # node_id -> error
    results: dict[str, SkillResult] = field(default_factory=dict)  # node_id -> result
    start_time: float = 0.0
    end_time: float = 0.0
    current_summary: str = ""       # 当前执行到哪一步的描述

    @property
    def progress(self) -> float:
        """执行进度 0~1"""
        if not self.plan.nodes:
            return 1.0
        return len(self.completed_nodes) / len(self.plan.nodes)

    @property
    def duration(self) -> float:
        if self.start_time == 0:
            return 0.0
        end = self.end_time or time.time()
        return end - self.start_time

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "progress": round(self.progress, 2),
            "duration": round(self.duration, 2),
            "current_summary": self.current_summary,
            "completed": list(self.completed_nodes),
            "running": list(self.running_nodes),
            "failed": self.failed_nodes,
            "results": {
                nid: res.to_dict() for nid, res in self.results.items()
            },
            "plan_summary": self.plan.summary,
            "nodes_count": len(self.plan.nodes),
        }


class SkillExecutor:
    """
    技能执行器
    
    功能：
    - 按 DAG 依赖关系执行任务节点
    - 支持并行执行（无依赖的节点同时跑）
    - 失败自动重试
    - 实时状态回调
    - 自循环优化（每个技能内部处理，这里只负责调度）
    """

    def __init__(self, skill_manager: SkillManager):
        self.skill_manager = skill_manager
        self._active_executions: dict[str, ExecutionState] = {}

    async def execute(
        self,
        plan: TaskPlan,
        ctx: SkillContext,
        on_status_change: Optional[Callable[[ExecutionState], None]] = None,
    ) -> ExecutionState:
        """
        执行一个任务计划
        
        Args:
            plan: 任务计划
            ctx: 执行上下文
            on_status_change: 状态变化回调（用于实时推送进度）
        
        Returns:
            最终执行状态
        """
        state = ExecutionState(plan=plan)
        state.start_time = time.time()
        state.status = "running"

        # 生成一个执行 ID（用时间戳 + 简单哈希）
        exec_id = f"exec_{int(time.time()*1000)}_{id(state)}"
        self._active_executions[exec_id] = state

        # 通知开始
        state.current_summary = "开始执行任务..."
        if on_status_change:
            await self._safe_callback(on_status_change, state)

        try:
            # 循环执行，直到所有节点完成或失败
            while not self._is_finished(state):
                # 获取可以执行的节点
                ready_nodes = plan.get_ready_nodes(state.completed_nodes)
                ready_nodes = [n for n in ready_nodes if n.id not in state.running_nodes]

                if not ready_nodes:
                    # 没有可执行的节点，等一会儿再检查
                    await asyncio.sleep(0.1)
                    continue

                # 并行执行所有就绪节点
                tasks = []
                for node in ready_nodes:
                    state.running_nodes.add(node.id)
                    state.current_summary = f"正在{node.description}..."
                    if on_status_change:
                        await self._safe_callback(on_status_change, state)

                    task = self._execute_node(node, ctx, state, on_status_change)
                    tasks.append(task)

                # 等待所有并行任务完成
                await asyncio.gather(*tasks, return_exceptions=True)

            # 检查最终状态
            if state.failed_nodes:
                state.status = "failed"
                state.current_summary = "任务执行失败了..."
            else:
                state.status = "completed"
                state.current_summary = "任务完成啦～"

        except Exception as e:
            state.status = "failed"
            state.current_summary = f"执行出错: {str(e)}"
            log.error(f"任务执行异常: {e}", exc_info=True)

        finally:
            state.end_time = time.time()
            if on_status_change:
                await self._safe_callback(on_status_change, state)

            # 清理活跃执行（保留一段时间后再删？先直接删吧）
            self._active_executions.pop(exec_id, None)

        return state

    async def _execute_node(
        self,
        node: TaskNode,
        ctx: SkillContext,
        state: ExecutionState,
        on_status_change: Optional[Callable],
    ) -> None:
        """执行单个节点（含重试逻辑）"""
        node_ctx = self._build_node_context(node, ctx, state)

        for attempt in range(node.max_retries + 1):
            try:
                # 执行技能
                result = await self.skill_manager.execute_skill(
                    node.skill, node_ctx, **node.params
                )

                if result.success:
                    # 成功
                    state.results[node.id] = result
                    state.completed_nodes.add(node.id)
                    state.running_nodes.discard(node.id)
                    log.info(f"✅ 节点 {node.id} ({node.skill}) 执行成功 "
                             f"({result.iterations} 轮迭代, {result.duration:.2f}s)")
                    return
                else:
                    # 失败
                    if attempt < node.max_retries:
                        log.warning(f"⚠️ 节点 {node.id} 第 {attempt+1} 次失败，准备重试: {result.error}")
                        await asyncio.sleep(0.5 * (attempt + 1))  # 退避
                        continue
                    else:
                        # 重试耗尽
                        state.failed_nodes[node.id] = result.error or "未知错误"
                        state.results[node.id] = result
                        state.running_nodes.discard(node.id)
                        log.error(f"❌ 节点 {node.id} ({node.skill}) 执行失败: {result.error}")
                        return

            except Exception as e:
                if attempt < node.max_retries:
                    log.warning(f"⚠️ 节点 {node.id} 第 {attempt+1} 次异常，准备重试: {e}")
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                else:
                    state.failed_nodes[node.id] = str(e)
                    state.running_nodes.discard(node.id)
                    log.error(f"❌ 节点 {node.id} 异常: {e}", exc_info=True)
                    return

    def _build_node_context(
        self, node: TaskNode, base_ctx: SkillContext, state: ExecutionState
    ) -> SkillContext:
        """为节点构建执行上下文，包含前置节点的结果"""
        # 复制基础上下文
        ctx = SkillContext(
            user_input=base_ctx.user_input,
            session_id=base_ctx.session_id,
            memory=dict(base_ctx.memory),
            chat_history=list(base_ctx.chat_history),
            extra=dict(base_ctx.extra),
        )

        # 把前置节点的结果放入 extra
        prev_results = {}
        for dep_id in node.depends_on:
            if dep_id in state.results:
                prev_results[dep_id] = state.results[dep_id]
        ctx.extra["prev_results"] = prev_results

        return ctx

    def _is_finished(self, state: ExecutionState) -> bool:
        """判断是否所有节点都执行完了（成功或失败）"""
        total = len(state.plan.nodes)
        done = len(state.completed_nodes) + len(state.failed_nodes)
        return done >= total

    async def _safe_callback(
        self, callback: Callable, state: ExecutionState
    ) -> None:
        """安全调用回调，不影响主流程"""
        try:
            result = callback(state)
            if asyncio.iscoroutine(result):
                await result
        except Exception as e:
            log.warning(f"状态回调异常: {e}")

    def get_execution_state(self, exec_id: str) -> Optional[ExecutionState]:
        """获取活跃执行的状态"""
        return self._active_executions.get(exec_id)
