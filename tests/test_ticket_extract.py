"""票务公开资料的结构化整理测试。"""
import pytest

from src import ticket_extract


@pytest.fixture(autouse=True)
def _clear_cache():
    ticket_extract.clear_cache()
    yield
    ticket_extract.clear_cache()


SAMPLE = [
    {
        "title": "银川到北京火车票｜高铁时刻表、票价余票参考",
        "url": "https://train.qunar.com/yinchuan-to-beijing",
        "snippet": (
            "银川到北京西 K1178 次，13:56 发车，次日 09:07 到，全程 19 小时 11 分；"
            "商务座2902 元，一等座727-1433 元，二等座215-896 元，软卧438.5 元，硬卧280.5 元。"
        ),
    },
    {
        "title": "D1058 银川到清河 时刻表",
        "url": "https://example.com/d1058",
        "snippet": "D1058 次 14:24 发车，当天 20:42 到，6 小时 18 分，二等座 190 元。",
    },
]


def test_extract_trains_parses_codes_times_and_prices():
    trains = {t["code"]: t for t in ticket_extract.extract_trains(SAMPLE)}

    assert set(trains) == {"K1178", "D1058"}
    k = trains["K1178"]
    assert (k["dep"], k["arr"], k["duration"]) == ("13:56", "09:07", "19小时11分")
    assert any("二等座 215-896 元" in p for p in k["prices"])
    assert trains["D1058"]["duration"] == "6小时18分"


def test_extract_trains_skips_results_without_train_code():
    results = [{"title": "火车票购票指南", "url": "https://x", "snippet": "登录 12306 购票"}]
    assert ticket_extract.extract_trains(results) == []


def test_extract_trains_handles_concatenated_times():
    """线上回归：12306 摘要会把发到时刻粘在一起（13:5609:07），且不能串到上一行。"""
    results = [{
        "title": "中国铁路12306 余票查询",
        "url": "https://kyfw.12306.cn/otn/leftTicket/init",
        "snippet": (
            "常用查询 ; V1178. 铺. 查看票价. 银川北京西. 13:5609:07. 19:11次日到达."
            " 二等座 300 元 ; "
            "D1058. 静. 敬. 查看票价. 银川清河. 14:2420:42. 06:18当日到达"
        ),
    }]
    trains = ticket_extract.extract_trains(results)
    assert [t["code"] for t in trains] == ["D1058"]
    assert (trains[0]["dep"], trains[0]["arr"]) == ("14:24", "20:42")
    assert trains[0]["duration"] == "6小时18分"
    # 上一行的席别价不能落到 D1058 头上
    assert trains[0]["prices"] == []


def test_extract_attributes_fields_per_train_in_multi_train_snippet():
    """同一段摘要里多个车次，时刻必须各自就近取，不能共用第一组。"""
    results = [{
        "title": "银川到北京火车票查询",
        "url": "https://m.ctrip.com/html5/trains/yinchuan-beijing/",
        "snippet": (
            "银川⇀ 北京 · 01:03. 银川. 18时20分. K42. 19:23+0 · "
            "08:56. 银川. 7时36分. G355. 16:32+0 · "
            "09:35. 银川. 6时22分. D1068. 15:57+0. 北京北. ¥ 485.5起"
        ),
    }]
    trains = {t["code"]: t for t in ticket_extract.extract_trains(results)}

    assert set(trains) == {"K42", "G355", "D1068"}
    assert (trains["K42"]["dep"], trains["K42"]["arr"]) == ("01:03", "19:23")
    assert trains["K42"]["duration"] == "18小时20分"
    assert (trains["G355"]["dep"], trains["G355"]["arr"]) == ("08:56", "16:32")
    assert trains["G355"]["duration"] == "7小时36分"
    assert (trains["D1068"]["dep"], trains["D1068"]["arr"]) == ("09:35", "15:57")
    assert "最低 485.5 元起" in trains["D1068"]["prices"]


def test_extract_duration_written_as_clock_time():
    """12306 用「06:18当日到达」表示历时。"""
    results = [{
        "title": "中国铁路12306 余票查询",
        "url": "https://kyfw.12306.cn/otn/leftTicket/init",
        "snippet": "D1058. 银川清河. 14:2420:42. 06:18当日到达",
    }]
    trains = ticket_extract.extract_trains(results)
    assert trains[0]["duration"] == "6小时18分"


def test_format_markdown_renders_table_with_placeholders():
    trains = [{"code": "K1178", "dep": "13:56", "arr": "09:07",
               "duration": "19小时11分", "prices": ["二等座 215-896 元"]},
              {"code": "D1058", "dep": "", "arr": "", "duration": "", "prices": []}]
    table = ticket_extract.format_markdown(trains)

    assert table.splitlines()[0] == "| 车次 | 发时 | 到时 | 历时 | 票价参考 |"
    assert "| K1178 | 13:56 | 09:07 | 19小时11分 | 二等座 215-896 元 |" in table
    assert "| D1058 | — | — | — | — |" in table
    assert ticket_extract.format_markdown([]) == ""


def test_merge_results_dedupes_by_url_and_keeps_old_items():
    first = [{"title": "A", "url": "https://a", "snippet": ""}]
    second = [{"title": "A", "url": "https://a", "snippet": ""},
              {"title": "B", "url": "https://b", "snippet": ""}]

    ticket_extract.merge_results("银川到北京 车票", first)
    merged = ticket_extract.merge_results("银川到北京的车票", second)

    urls = [m["url"] for m in merged]
    assert urls == ["https://a", "https://b"]


def test_field_coverage_and_needs_more():
    good = [
        {"code": c, "dep": "08:00", "arr": "12:00",
         "duration": "4小时", "prices": ["二等座 100 元"]}
        for c in ("G1", "G2", "G3")
    ]
    assert ticket_extract.field_coverage(good) == 1.0
    assert ticket_extract.needs_more(good) is False

    sparse = [{"code": "D1058", "dep": "13:56", "arr": "09:07",
               "duration": "", "prices": []}]
    assert ticket_extract.needs_more(sparse) is True
    assert ticket_extract.needs_more([]) is True
    assert ticket_extract.field_coverage([]) == 0.0


def test_targeted_query_appends_timetable_keywords():
    assert ticket_extract.targeted_query(" 查询银川到北京的车票 ") == \
        "查询银川到北京的车票 车次 时刻表 票价"


def test_merge_results_keeps_queries_separate():
    ticket_extract.merge_results("银川到北京", [{"title": "A", "url": "https://a"}])
    merged = ticket_extract.merge_results("上海到杭州", [{"title": "C", "url": "https://c"}])
    assert [m["url"] for m in merged] == ["https://c"]
