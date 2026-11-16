"""
代码执行技能 — Coder Skill
让她能够编写并运行 Python 代码，处理计算、数据处理、生成图表等任务

PDCA 自循环：
- Plan: 分析问题，编写代码
- Do: 执行代码，获取结果
- Check: 验证代码运行结果是否正确
- Act: 如果有错误，修正代码并重试
"""
from __future__ import annotations

import asyncio
import logging
import re
import sys
import tempfile
import os
from pathlib import Path

from ..base_skill import Skill, SkillContext, SkillResult

log = logging.getLogger(__name__)


class CoderSkill(Skill):
    """代码执行技能：编写并运行 Python 代码"""

    name = "coder"
    display_name = "代码工程师"
    description = "编写并执行Python代码，处理计算、数据分析、图表生成、算法实现等任务"
    icon = "💻"
    category = "tool"
    version = "1.0.0"
    tags = [
        "代码", "编程", "Python", "计算", "数据", "分析",
        "图表", "算法", "工具", "执行", "debug", "调试"
    ]
    max_iterations = 3
    need_verification = True

    params_schema = {
        "task": {"type": "string", "description": "需要完成的编程任务", "required": True},
        "language": {"type": "string", "description": "编程语言（目前仅支持Python）", "default": "python"},
        "return_type": {"type": "string", "description": "期望返回形式: result/explain/both", "default": "both"},
    }

    def _get_evolution_stages(self) -> list:
        from ..skill_growth import EvolutionStage
        return [
            EvolutionStage(
                stage=1, name="代码工程师", icon="💻", unlock_level=1,
                title="新手",
                description="刚接触编程，能完成基础的编码和调试。",
                abilities=["基础编码", "语法纠错", "简单算法"],
                color="#ffb74d",
            ),
            EvolutionStage(
                stage=2, name="高级工程师", icon="⚙️", unlock_level=3,
                title="构建者",
                description="能进行代码审查和测试生成，保证代码质量。",
                abilities=["基础编码", "语法纠错", "简单算法", "代码审查", "测试生成"],
                color="#ffa726",
            ),
            EvolutionStage(
                stage=3, name="架构师", icon="🏗️", unlock_level=6,
                title="设计者",
                description="能进行系统架构设计和性能优化。",
                abilities=["基础编码", "语法纠错", "简单算法", "代码审查", "测试生成", "架构设计", "性能优化"],
                color="#fb8c00",
            ),
            EvolutionStage(
                stage=4, name="技术大师", icon="👑", unlock_level=10,
                title="宗师",
                description="能进行系统级架构设计和技术选型。",
                abilities=["基础编码", "语法纠错", "简单算法", "代码审查", "测试生成", "架构设计", "性能优化", "系统级架构", "技术选型"],
                color="#ef6c00",
            ),
        ]

    async def _execute(self, ctx: SkillContext, **params) -> SkillResult:
        """执行代码任务"""
        task = params.get("task", ctx.user_input)
        language = params.get("language", "python")
        return_type = params.get("return_type", "both")

        iteration = ctx.extra.get("refine_iteration", 1)
        prev_error = ctx.extra.get("prev_error", "")
        prev_code = ctx.extra.get("prev_code", "")

        # Step 1: 生成代码
        code = await self._generate_code(
            task=task,
            language=language,
            prev_code=prev_code,
            prev_error=prev_error,
            iteration=iteration,
        )

        if not code:
            return SkillResult(
                success=False,
                error="未能生成有效代码",
                confidence=0.0,
            )

        # Step 2: 执行代码
        execution_result = await self._run_code(code, language)

        # Step 3: 计算置信度
        success = execution_result["success"]
        confidence = self._calc_confidence(execution_result, task)

        output = ""
        if return_type in ("result", "both"):
            output += f"**运行结果：**\n```\n{execution_result['output'][:2000]}\n```\n\n"
        if return_type in ("explain", "both"):
            output += f"**代码说明：**\n{execution_result.get('explanation', '代码已成功执行。')}\n\n"
            output += f"**完整代码：**\n```python\n{code}\n```"

        return SkillResult(
            success=success,
            output=output.strip(),
            data={
                "task": task,
                "language": language,
                "code": code,
                "execution_output": execution_result["output"],
                "execution_success": success,
                "error": execution_result.get("error", ""),
            },
            confidence=confidence,
            error=execution_result.get("error", "") if not success else "",
        )

    async def _verify(self, ctx: SkillContext, result: SkillResult, **params) -> dict:
        """验证代码执行结果"""
        task = params.get("task", ctx.user_input)
        code = result.data.get("code", "")
        exec_output = result.data.get("execution_output", "")
        exec_success = result.data.get("execution_success", False)

        issues = []
        score = result.confidence

        # 维度1：执行是否成功
        if not exec_success:
            issues.append("代码执行失败")
            score -= 0.4
        else:
            score += 0.1

        # 维度2：输出是否有意义
        if exec_success and len(exec_output.strip()) < 2:
            issues.append("代码没有产生有效输出")
            score -= 0.1

        # 维度3：代码是否包含打印输出
        if exec_success and "print(" not in code:
            # 没有 print 但执行成功，可能是纯计算型
            pass

        # 维度4：任务关键词匹配
        task_lower = task.lower()
        code_lower = code.lower()
        # 检查代码是否涉及任务核心概念
        task_keywords = set(re.findall(r'[\w\u4e00-\u9fff]+', task_lower))
        task_keywords = {w for w in task_keywords if len(w) >= 2}
        if task_keywords:
            code_hits = sum(1 for kw in task_keywords if kw in code_lower)
            coverage = code_hits / len(task_keywords)
            if coverage < 0.3:
                issues.append("代码可能没有完全覆盖任务要求")
                score -= 0.1

        score = max(0.0, min(1.0, score))
        passed = score >= 0.5 and exec_success  # 代码执行成功才算通过

        feedback = ""
        if not passed:
            error_msg = result.data.get("error", "")
            if error_msg:
                # 提取错误类型
                err_type = error_msg.split(":")[0] if ":" in error_msg else "运行时错误"
                feedback = f"代码执行出错（{err_type}），请检查并修正代码后重新执行。错误信息：{error_msg[:200]}"
            elif issues:
                feedback = "需要改进：" + "；".join(issues[:2]) + "。请优化代码。"
            else:
                feedback = "代码执行未达到预期效果，请调整后重试。"

        return {
            "passed": passed,
            "score": round(score, 3),
            "issues": issues,
            "feedback": feedback,
        }

    async def _refine(self, ctx: SkillContext, prev_result: SkillResult, feedback: str, iteration: int = 2, **params) -> SkillResult:
        """修正代码并重试"""
        ctx.extra["refine_iteration"] = iteration
        ctx.extra["prev_error"] = prev_result.data.get("error", feedback)
        ctx.extra["prev_code"] = prev_result.data.get("code", "")
        ctx.extra["prev_result"] = prev_result
        return await self._execute(ctx, **params)

    async def _generate_code(self, task: str, language: str, prev_code: str, prev_error: str, iteration: int) -> str:
        """使用 LLM 生成代码"""
        from ... import llm

        if prev_code and prev_error:
            system_prompt = (
                "你是一位资深 Python 开发工程师。请根据用户的任务和之前的错误，修正代码。\n"
                "要求：\n"
                "1. 只输出可直接运行的 Python 代码，不要任何解释\n"
                "2. 用 print() 输出最终结果\n"
                "3. 代码要简洁、正确、可运行\n"
                "4. 不要用 markdown 格式，不要 ```python 包裹，直接纯代码"
            )
            user_prompt = (
                f"任务：{task}\n\n"
                f"之前的代码：\n```python\n{prev_code}\n```\n\n"
                f"执行错误：{prev_error}\n\n"
                f"请修正代码，确保能正确运行并输出结果。"
            )
        else:
            system_prompt = (
                "你是一位资深 Python 开发工程师。请为用户的任务编写简洁、正确的 Python 代码。\n"
                "要求：\n"
                "1. 只输出可直接运行的 Python 代码，不要任何解释\n"
                "2. 用 print() 输出最终结果\n"
                "3. 代码要简洁、正确、可运行\n"
                "4. 不要用 markdown 格式，不要 ```python 包裹，直接纯代码"
            )
            user_prompt = f"请编写 Python 代码完成以下任务：\n{task}"

        # 注入进化阶段能力
        evo_injection = self._get_evolution_injection()
        if evo_injection:
            system_prompt += f"\n\n{evo_injection}"

        # 注入成长经验（自有技巧 + 跨技能经验迁移）
        growth_injection = self._get_growth_injection()
        if growth_injection:
            system_prompt += f"\n\n{growth_injection}"

        try:
            response = llm.chat_once(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
            )

            code = response.strip()

            # 清理可能的 markdown 包裹
            code = re.sub(r'^```python\s*', '', code)
            code = re.sub(r'^```\s*', '', code)
            code = re.sub(r'\s*```$', '', code)
            code = code.strip()

            return code
        except Exception as e:
            log.error(f"生成代码失败: {e}")
            return ""

    async def _run_code(self, code: str, language: str) -> dict:
        """执行代码，返回结果"""
        result = {
            "success": False,
            "output": "",
            "error": "",
            "explanation": "",
        }

        if language.lower() != "python":
            result["error"] = f"暂不支持 {language}，目前仅支持 Python"
            return result

        # 安全检查：禁止危险操作
        dangerous_patterns = [
            r'(os\.system|subprocess|eval\(|exec\()',  # 系统命令和动态执行
            r'(shutil\.rm|os\.remove|os\.rmdir)',  # 删除文件
            r'(open\([^)]*[\'"]w[\'"])',  # 写文件（太危险，暂时禁用）
        ]
        for pattern in dangerous_patterns:
            if re.search(pattern, code):
                result["error"] = "代码包含危险操作，已被安全拦截。"
                return result

        try:
            # 用子进程执行代码，设置超时
            loop = asyncio.get_event_loop()

            def _run():
                with tempfile.NamedTemporaryFile(
                    mode='w', suffix='.py', delete=False, encoding='utf-8'
                ) as f:
                    f.write(code)
                    tmp_path = f.name

                try:
                    import subprocess
                    proc = subprocess.run(
                        [sys.executable, tmp_path],
                        capture_output=True,
                        text=True,
                        timeout=15,  # 15秒超时
                        cwd=str(Path(tempfile.gettempdir())),
                        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                    )
                    return proc.returncode, proc.stdout, proc.stderr
                finally:
                    try:
                        os.unlink(tmp_path)
                    except:
                        pass

            returncode, stdout, stderr = await loop.run_in_executor(None, _run)

            if returncode == 0:
                result["success"] = True
                result["output"] = stdout.strip()
                result["explanation"] = "代码执行成功，已生成预期结果。"
            else:
                error_msg = stderr.strip() or f"退出码: {returncode}"
                # 只保留最后几行错误信息（更准确）
                error_lines = [l for l in error_msg.split('\n') if l.strip()]
                if len(error_lines) > 3:
                    error_msg = '\n'.join(error_lines[-3:])
                result["error"] = error_msg
                result["output"] = stdout.strip()

        except asyncio.TimeoutError:
            result["error"] = "代码执行超时（超过15秒）"
        except Exception as e:
            result["error"] = f"执行环境错误: {str(e)}"

        return result

    def _calc_confidence(self, exec_result: dict, task: str) -> float:
        """计算置信度"""
        if not exec_result["success"]:
            return 0.3

        score = 0.7  # 基准分

        # 有输出
        output = exec_result.get("output", "")
        if len(output.strip()) > 0:
            score += 0.1
        if len(output.strip()) > 20:
            score += 0.05

        # 没有错误
        if not exec_result.get("error"):
            score += 0.1

        return min(1.0, score)
