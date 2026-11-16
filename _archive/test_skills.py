"""
技能系统测试脚本
"""
import asyncio
import sys
from pathlib import Path

# 确保项目根目录在 path 中
sys.path.insert(0, str(Path(__file__).parent))


async def test():
    print("=" * 50)
    print("🧪 技能系统测试")
    print("=" * 50)

    # 1. 测试基类导入
    print("\n📦 1. 测试模块导入...")
    try:
        from src.skills.base_skill import Skill, SkillResult, SkillContext
        print("   ✅ base_skill 导入成功")
    except Exception as e:
        print(f"   ❌ base_skill 导入失败: {e}")
        import traceback
        traceback.print_exc()
        return

    try:
        from src.skills.skill_manager import SkillManager, skill_manager
        print("   ✅ skill_manager 导入成功")
    except Exception as e:
        print(f"   ❌ skill_manager 导入失败: {e}")
        import traceback
        traceback.print_exc()
        return

    try:
        from src.skills.task_planner import TaskPlanner, TaskPlan, TaskNode
        print("   ✅ task_planner 导入成功")
    except Exception as e:
        print(f"   ❌ task_planner 导入失败: {e}")
        import traceback
        traceback.print_exc()
        return

    try:
        from src.skills.skill_executor import SkillExecutor, ExecutionState
        print("   ✅ skill_executor 导入成功")
    except Exception as e:
        print(f"   ❌ skill_executor 导入失败: {e}")
        import traceback
        traceback.print_exc()
        return

    # 2. 测试技能加载
    print("\n🔧 2. 测试技能加载...")
    skills_dir = Path(__file__).parent / "src" / "skills" / "skills"
    print(f"   技能目录: {skills_dir}")
    print(f"   目录存在: {skills_dir.exists()}")

    count = await skill_manager.load_skills_from_dir(skills_dir)
    print(f"   ✅ 加载了 {count} 个技能")

    # 3. 列出所有技能
    print("\n📋 3. 已加载技能列表:")
    for info in skill_manager.list_skills():
        print(f"   {info['icon']} {info['display_name']} ({info['name']}) "
              f"- {info['description'][:30]}...")

    # 4. 测试研究员技能
    print("\n🔍 4. 测试研究员技能...")
    researcher = skill_manager.get_skill("researcher")
    if not researcher:
        print("   ❌ 研究员技能未找到")
        return

    ctx = SkillContext(
        user_input="什么是人工智能？",
        session_id="test_session",
    )

    print(f"   执行问题: {ctx.user_input}")
    result = await researcher.execute(ctx, query=ctx.user_input, depth="brief")

    print(f"   成功: {result.success}")
    print(f"   迭代次数: {result.iterations}")
    print(f"   置信度: {result.confidence:.2f}")
    print(f"   耗时: {result.duration:.2f}s")
    if result.error:
        print(f"   错误: {result.error}")
    print(f"   回答前 200 字: {result.output[:200]}...")

    # 5. 测试任务规划
    print("\n📝 5. 测试任务规划器...")
    planner = TaskPlanner(skill_manager)
    plan = await planner.plan("帮我研究一下量子计算的基本原理")
    print(f"   计划概述: {plan.summary}")
    print(f"   步骤数: {len(plan.nodes)}")
    for node in plan.nodes:
        print(f"   - {node.id}: {node.skill} ({node.description}) "
              f"依赖: {node.depends_on or '无'}")

    # 6. 测试完整执行
    print("\n⚡ 6. 测试完整执行流程...")
    executor = SkillExecutor(skill_manager)
    ctx2 = SkillContext(
        user_input="什么是机器学习？",
        session_id="test_session_2",
    )
    plan2 = await planner.plan(ctx2.user_input, ctx2)

    async def on_status(state):
        print(f"   📊 进度: {state.progress:.0%} - {state.current_summary}")

    state = await executor.execute(plan2, ctx2, on_status_change=on_status)

    print(f"\n   最终状态: {state.status}")
    print(f"   总耗时: {state.duration:.2f}s")
    print(f"   完成节点: {len(state.completed_nodes)}/{len(state.plan.nodes)}")

    if state.completed_nodes:
        last_id = list(state.completed_nodes)[-1]
        final_result = state.results.get(last_id)
        if final_result:
            print(f"   最终结果（前 150 字）: {final_result.output[:150]}...")

    print("\n" + "=" * 50)
    print("🎉 所有测试完成！")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(test())
