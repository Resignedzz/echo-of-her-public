"""persona_growth 的纯逻辑测试（不触碰 DB / IO）。

只测三类不读写数据库的路径：
- `_intimacy_to_base`：模块级 S 型曲线函数
- `get_stage_info`：纯阈值比较
- `_offset_dim`：只改实例内存偏移（真正落库发生在 `_save`，测试不会调用）
"""
from src.persona_growth import PersonaGrowthEngine, _intimacy_to_base


def test_intimacy_curve_is_monotonic_and_bounded():
    low = _intimacy_to_base(0, "warmth")
    mid = _intimacy_to_base(200, "warmth")
    high = _intimacy_to_base(2000, "warmth")
    assert 0 < low < mid < high <= 95


def test_stage_info_boundaries():
    engine = PersonaGrowthEngine()

    first = engine.get_stage_info(0)
    assert first["stage"] == "初识"
    assert first["next_stage"]["threshold"] == 20
    assert first["progress"] == 0.0

    top = engine.get_stage_info(1500)
    assert top["stage"] == "永恒"
    assert top["next_stage"] is None
    assert top["progress"] == 1.0


def test_stage_info_progress_in_range():
    engine = PersonaGrowthEngine()
    info = engine.get_stage_info(30)
    assert info["stage"] == "熟悉"
    assert 0.0 <= info["progress"] <= 1.0


def test_offset_dim_clamped_to_range():
    engine = PersonaGrowthEngine()
    engine._offset_dim("warmth", 100)
    assert engine._offsets["warmth"] == 15.0
    engine._offset_dim("warmth", -100)
    assert engine._offsets["warmth"] == -15.0
