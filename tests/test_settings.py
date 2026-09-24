"""配置面板的后端契约：`.env` 改值不改注释 + 参数表分档 + 立即/重启两档生效。"""

import os

import pytest

from wovra import envfile
from wovra import settings as settings_module


SAMPLE = """# 顶部注释不许动
Wovra_MODEL=gpt-4o-mini
Wovra_API_KEY=sk-old
WOVRA_ORG_WATERMARK=100000

# 中间注释
WOVRA_OUTPUT_LIMIT=200000
"""


def _env(tmp_path, text: str = SAMPLE):
    p = tmp_path / ".env"
    p.write_text(text, encoding="utf-8")
    return p


def test_set_values_keeps_comments_and_other_lines(tmp_path):
    p = _env(tmp_path)
    changed = envfile.set_values({"WOVRA_ORG_WATERMARK": "50000"}, p)
    assert changed == ["WOVRA_ORG_WATERMARK"]
    text = p.read_text(encoding="utf-8")
    assert "# 顶部注释不许动" in text and "# 中间注释" in text
    assert "Wovra_MODEL=gpt-4o-mini" in text          # 无关行逐字节保留
    assert "WOVRA_ORG_WATERMARK=50000" in text
    assert text.startswith("# 顶部注释不许动\n")


def test_set_values_appends_missing_key_once(tmp_path):
    p = _env(tmp_path)
    envfile.set_values({"WOVRA_FOLD_TARGET": "0.5"}, p)
    envfile.set_values({"WOVRA_MAX_TURNS": "50"}, p)
    text = p.read_text(encoding="utf-8")
    assert text.count(envfile._APPEND_MARK) == 1      # 追加段只标一次
    assert "WOVRA_FOLD_TARGET=0.5" in text and "WOVRA_MAX_TURNS=50" in text


def test_set_values_rewrites_duplicates_and_clears(tmp_path):
    p = _env(tmp_path, "Wovra_MODEL=a\nWovra_MODEL=b\n")
    envfile.set_values({"Wovra_MODEL": "c"}, p)
    assert p.read_text(encoding="utf-8") == "Wovra_MODEL=c\nWovra_MODEL=c\n"
    envfile.set_values({"Wovra_MODEL": ""}, p)
    assert envfile.load_pairs(p)["Wovra_MODEL"] == ""


def test_set_values_quotes_whitespace_values(tmp_path):
    p = _env(tmp_path, "")
    envfile.set_values({"WOVRA_READONLY_DIRS": "a;b c"}, p)
    assert envfile.load_pairs(p)["WOVRA_READONLY_DIRS"] == "a;b c"


def test_load_pairs_reads_file_without_process_env(tmp_path):
    p = _env(tmp_path)
    pairs = envfile.load_pairs(p)
    assert pairs["Wovra_MODEL"] == "gpt-4o-mini"
    assert pairs["WOVRA_ORG_WATERMARK"] == "100000"


def test_env_path_honours_override(tmp_path, monkeypatch):
    monkeypatch.setenv("WOVRA_ENV_FILE", str(tmp_path / "custom.env"))
    assert envfile.env_path() == tmp_path / "custom.env"


def test_describe_masks_secrets_and_marks_scopes(tmp_path, monkeypatch):
    monkeypatch.setenv("WOVRA_ENV_FILE", str(_env(tmp_path)))
    monkeypatch.setenv("Wovra_API_KEY", "sk-abcdef123456")
    monkeypatch.delenv("Wovra_MODEL", raising=False)
    data = settings_module.describe()
    by_key = {row["key"]: row for row in data["items"]}
    key_row = by_key["Wovra_API_KEY"]
    assert key_row["value"] == "" and key_row["set"] is True
    assert key_row["masked"].endswith("3456") and "sk-abcdef" not in key_row["masked"]
    # 两档都有人：密钥/水位是立即生效，数据目录是重启后生效
    assert key_row["scope"] == settings_module.LIVE
    assert by_key["WOVRA_TASKS_ROOT"]["scope"] == settings_module.RESTART
    assert by_key["Wovra_MODEL"]["value"] == "gpt-4o-mini"   # 没设过 → 用默认展示
    assert {g["id"] for g in data["groups"]} >= {"model", "ctx", "maint", "tools"}


def test_current_blank_env_falls_back_to_file(monkeypatch):
    """M2：环境变量显式 export 成空串时视同未设，回落 .env 文件值/默认。"""
    spec = settings_module.SPEC_BY_KEY["Wovra_MODEL"]
    pairs = {"Wovra_MODEL": "gpt-4o-mini"}
    # .env 有值 → 回落文件值
    monkeypatch.setenv("Wovra_MODEL", "")
    assert settings_module._current(spec, pairs) == ("gpt-4o-mini", "file")
    # .env 也没有 → 回落默认值
    monkeypatch.setenv("Wovra_MODEL", "")
    assert settings_module._current(spec, {}) == (spec.default, "default")
    # 非空环境值仍优先于文件
    monkeypatch.setenv("Wovra_MODEL", "env-model")
    assert settings_module._current(spec, pairs) == ("env-model", "env")


def test_apply_writes_file_and_env(monkeypatch, tmp_path):
    p = _env(tmp_path)
    monkeypatch.setenv("WOVRA_ENV_FILE", str(p))
    monkeypatch.delenv("WOVRA_ORG_WATERMARK", raising=False)
    monkeypatch.delenv("Wovra_MODEL", raising=False)
    r = settings_module.apply({"WOVRA_ORG_WATERMARK": "40000",
                               "Wovra_MODEL": "gpt-4o"})
    assert r["ok"] and sorted(r["saved"]) == ["WOVRA_ORG_WATERMARK", "Wovra_MODEL"]
    assert envfile.load_pairs(p)["WOVRA_ORG_WATERMARK"] == "40000"
    assert os.environ["WOVRA_ORG_WATERMARK"] == "40000"      # 立即同步进程
    assert os.environ["Wovra_MODEL"] == "gpt-4o"
    assert r["pending_restart"] == []                        # 这两项都是立即档


def test_apply_flags_restart_scope(monkeypatch, tmp_path):
    p = _env(tmp_path)
    monkeypatch.setenv("WOVRA_ENV_FILE", str(p))
    r = settings_module.apply({"WOVRA_TASKS_ROOT": str(tmp_path / "data")})
    assert r["ok"] and r["pending_restart"] == ["WOVRA_TASKS_ROOT"]


def test_apply_rejects_bad_values_without_writing(monkeypatch, tmp_path):
    p = _env(tmp_path)
    monkeypatch.setenv("WOVRA_ENV_FILE", str(p))
    before = p.read_text(encoding="utf-8")
    r = settings_module.apply({"WOVRA_ORG_WATERMARK": "abc",
                               "WOVRA_FOLD_KEEP_ROUNDS": "99999",
                               "WOVRA_NO_SUCH_KEY": "1"})
    assert not r["ok"] and r["saved"] == []
    assert r["errors"]["WOVRA_ORG_WATERMARK"] == "要整数"
    assert "不大于" in r["errors"]["WOVRA_FOLD_KEEP_ROUNDS"]
    assert r["errors"]["WOVRA_NO_SUCH_KEY"] == "未知参数"
    assert p.read_text(encoding="utf-8") == before


def test_apply_secret_blank_keeps_and_nul_clears(monkeypatch, tmp_path):
    p = _env(tmp_path)
    monkeypatch.setenv("WOVRA_ENV_FILE", str(p))
    monkeypatch.setenv("Wovra_API_KEY", "sk-live")
    r = settings_module.apply({"Wovra_API_KEY": ""})          # 留空 = 不改
    assert r["saved"] == [] and envfile.load_pairs(p)["Wovra_API_KEY"] == "sk-old"
    r = settings_module.apply({"Wovra_API_KEY": "\x00"})      # 显式清空
    assert r["saved"] == ["Wovra_API_KEY"]
    assert envfile.load_pairs(p)["Wovra_API_KEY"] == ""
    assert "Wovra_API_KEY" not in os.environ


def test_apply_normalises_bool(monkeypatch, tmp_path):
    p = _env(tmp_path)
    monkeypatch.setenv("WOVRA_ENV_FILE", str(p))
    settings_module.apply({"WOVRA_ROUND_NOTE": "off"})
    assert envfile.load_pairs(p)["WOVRA_ROUND_NOTE"] == "0"
    assert os.environ["WOVRA_ROUND_NOTE"] == "0"


def test_every_spec_key_is_documented_in_env_example():
    """参数表里的键要么在 .env.example 里出现过，要么带 hint——不留"黑盒旋钮"。"""
    from pathlib import Path
    example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(
        encoding="utf-8")
    for spec in settings_module.SPECS:
        assert spec.label and spec.group in {g for g, _ in settings_module.GROUPS}
        assert spec.key in example or spec.hint, f"{spec.key} 既不在 .env.example 也无说明"


def test_live_scope_values_take_effect_without_restart(monkeypatch):
    """标 `live` 的参数改完**不重启**就该吃到（面板的"立即生效"是承诺，不是文案）。

    判据：内存里新建一个 Agent / 调用一次读取器，拿到的就是刚改的值。
    """
    from wovra.agent import support as support_module
    from wovra.agent import Agent
    from wovra.task import Task

    monkeypatch.setenv("WOVRA_ORG_WATERMARK", "70000")
    monkeypatch.setenv("WOVRA_FOLD_KEEP_ROUNDS", "30")
    monkeypatch.setenv("WOVRA_IMAGE_VIEWS_MAX", "3")
    monkeypatch.setenv("WOVRA_MAX_TURNS", "77")
    assert support_module.org_watermark() == 70000
    assert support_module.fold_keep_rounds() == 30
    assert support_module.image_view_hard() == 3

    agent = Agent(llm=object(), tools=[], task=Task.create(goal="g"))
    assert agent._org_watermark == 70000          # 构造期就吃到
    assert agent.max_turns == 77
    # 进程运行中再改（等于面板保存那一刻）：下一次读取就是新值，不必重启
    monkeypatch.setenv("WOVRA_ORG_WATERMARK", "80000")
    assert agent._org_watermark == 80000
    assert support_module.org_watermark() == 80000


def test_explicit_values_are_not_overridden_by_env(monkeypatch):
    """显式传入/赋过的值不被环境改动顶掉（测试与探针的确定性靠这条）。"""
    from wovra.agent import Agent
    from wovra.task import Task

    monkeypatch.setenv("WOVRA_ORG_WATERMARK", "70000")
    agent = Agent(llm=object(), tools=[], task=Task.create(goal="g"),
                  org_watermark=1234, max_turns=5)
    assert agent._org_watermark == 1234 and agent.max_turns == 5
    monkeypatch.setenv("WOVRA_ORG_WATERMARK", "90000")
    monkeypatch.setenv("WOVRA_MAX_TURNS", "999")
    assert agent._org_watermark == 1234 and agent.max_turns == 5


def test_envfile_rejects_nothing_silently(tmp_path):
    """文件不存在 = 空表（不抛），写入会新建（带 600 权限）。"""
    p = tmp_path / "sub" / ".env"
    assert envfile.load_pairs(p) == {}
    envfile.set_values({"Wovra_MODEL": "m"}, p)
    assert envfile.load_pairs(p) == {"Wovra_MODEL": "m"}
    if os.name != "nt":
        assert (p.stat().st_mode & 0o777) == 0o600


# ---- _current / _validate / SPECS 结构 ---------------------------------------


def test_current_priority_env_over_file_over_default(monkeypatch):
    from wovra.settings import Spec, _current

    spec = Spec("WOVRA_FOLD_TARGET", "折叠目标", "maint", "float", "0.8")
    # 环境优先
    monkeypatch.setenv("WOVRA_FOLD_TARGET", "0.5")
    assert _current(spec, {"WOVRA_FOLD_TARGET": "0.6"}) == ("0.5", "env")
    # 环境为空 → 回落文件
    monkeypatch.setenv("WOVRA_FOLD_TARGET", "")
    assert _current(spec, {"WOVRA_FOLD_TARGET": "0.6"}) == ("0.6", "file")
    # 环境为空且文件也为空 → 都视同未设，用默认（M2：空串环境不再被当成"已设"）
    assert _current(spec, {"WOVRA_FOLD_TARGET": ""}) == (spec.default, "default")
    # 环境与文件都不设 → 用默认
    monkeypatch.delenv("WOVRA_FOLD_TARGET", raising=False)
    assert _current(spec, {}) == (spec.default, "default")


def test_validate_int_order_and_range():
    from wovra.settings import Spec, _validate

    spec = Spec("WOVRA_MAX_TURNS", "步数", "ctx", "int", "200", lo=1, hi=10000)
    assert _validate(spec, "77") == ("77", None)
    assert _validate(spec, "  88 ") == ("88", None)      # 去空白后归一
    assert _validate(spec, "") == ("", None)              # 空串 = 清空/默认
    norm, err = _validate(spec, "0")                      # 低于 lo
    assert norm is None and err == "不小于 1"
    norm, err = _validate(spec, "99999")                  # 高于 hi
    assert norm is None and err == "不大于 10000"
    assert _validate(spec, "abc") == (None, "要整数")


def test_validate_bool_parses_truthy_falsy():
    from wovra.settings import Spec, _validate

    spec = Spec("WOVRA_ROUND_NOTE", "每轮一段话", "maint", "bool", "1")
    for falsy in ("0", "false", "no", "off", "FALSE"):
        assert _validate(spec, falsy)[0] == "0"
    for truthy in ("1", "true", "yes", "on"):
        assert _validate(spec, truthy)[0] == "1"
    assert _validate(spec, "banana")[0] == "1"     # 非关断词一律视为开
    assert _validate(spec, "") == ("", None)        # 空串 = 清空/默认


def test_validate_float_parses_and_ranges():
    from wovra.settings import Spec, _validate

    spec = Spec("WOVRA_CACHE_RATE", "缓存折扣", "model", "float", "50", lo=1, hi=1000)
    assert _validate(spec, "12.5") == ("12.5", None)
    assert _validate(spec, "0.5") == (None, "不小于 1")
    assert _validate(spec, "2000") == (None, "不大于 1000")
    assert _validate(spec, "xyz") == (None, "要数字")


def test_specs_keys_unique_and_groups_valid():
    """SPECS 键不重复、分组全在 GROUPS 里、索引覆盖全部键。"""
    from wovra.settings import GROUPS, SPECS, SPEC_BY_KEY

    keys = [s.key for s in SPECS]
    assert len(keys) == len(set(keys))                       # 无重复键
    group_ids = {g for g, _ in GROUPS}
    for spec in SPECS:
        assert spec.group in group_ids, spec.key
    assert len(SPEC_BY_KEY) == len(SPECS)                    # 索引覆盖全部键
