"""测试技能系统 API 端到端流程"""
import urllib.request
import json

def test_skill_api():
    print("=" * 60)
    print("🧪 端到端测试：技能系统 API")
    print("=" * 60)

    # 1. 获取技能列表
    print("\n📋 1. 获取技能列表...")
    r = urllib.request.urlopen('http://localhost:8080/api/skills')
    d = json.loads(r.read())
    print(f"   ✅ 成功，共 {d['count']} 个技能")
    for s in d['skills']:
        print(f"   - {s['icon']} {s['display_name']} ({s['name']})")

    # 2. 生成任务计划
    print("\n📝 2. 生成任务计划...")
    query = "什么是量子计算？"
    print(f"   用户问题: {query}")
    data = json.dumps({'sid': 'test_sid', 'user_input': query}).encode()
    req = urllib.request.Request(
        'http://localhost:8080/api/skills/plan',
        data=data,
        headers={'Content-Type': 'application/json'}
    )
    r = urllib.request.urlopen(req)
    d = json.loads(r.read())
    plan = d['plan']
    print(f"   计划概述: {plan['summary']}")
    print(f"   步骤数: {len(plan['nodes'])}")
    for node in plan['nodes']:
        print(f"   - {node['id']}: {node['skill']} - {node['description']}")

    # 3. 完整执行
    print("\n⚡ 3. 完整执行任务...")
    data = json.dumps({'sid': 'test_sid', 'user_input': query}).encode()
    req = urllib.request.Request(
        'http://localhost:8080/api/skills/run',
        data=data,
        headers={'Content-Type': 'application/json'}
    )
    r = urllib.request.urlopen(req)
    d = json.loads(r.read())

    print(f"   成功: {d['ok']}")
    print(f"   需要技能: {d['need_skill']}")
    print(f"   执行状态: {d['execution']['status']}")
    print(f"   完成进度: {d['execution']['progress']:.0%}")
    print(f"   总耗时: {d['execution']['duration']}s")
    print(f"   完成节点: {len(d['execution']['completed'])}")

    if d.get('final_result'):
        fr = d['final_result']
        print(f"\n   最终结果:")
        print(f"   - 置信度: {fr['confidence']}")
        print(f"   - 迭代次数: {fr['iterations']}")
        print(f"   - 来源数: {fr['data'].get('sources_count', 0)}")
        print(f"   - 回答长度: {len(fr['output'])} 字")
        print(f"   - 回答预览（前 200 字）:")
        print(f"     {fr['output'][:200]}...")

    print("\n" + "=" * 60)
    print("🎉 端到端测试完成！")
    print("=" * 60)

if __name__ == "__main__":
    test_skill_api()
