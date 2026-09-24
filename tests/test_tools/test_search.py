"""工具层测试（自 test_tools.py 拆分，2026-09-11）。

本模块：test_search。"""

import pytest
from wovra.tools import glob_files, write_file

# 共享夹具/工具（_helpers.py 是原文件的公共头部）
from ._helpers import *  # noqa: F401,F403

def test_search_files_finds_matches_with_line_numbers(tmp_path, monkeypatch):
    from wovra import tools

    monkeypatch.setattr(tools.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.py").write_text("def foo():\n    pass\n", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.py").write_text("x = search_files 目标\n", encoding="utf-8")
    # 噪声目录里的同名内容应被跳过
    noise = tmp_path / ".venv"
    noise.mkdir()
    (noise / "c.py").write_text("def foo():\n", encoding="utf-8")

    result = tools.search_files(r"def foo", glob="*.py")

    assert "a.py:1:" in result
    assert ".venv" not in result  # 噪声目录被忽略

    scoped = tools.search_files(r"目标", directory="sub")
    assert "sub/b.py:1:" in scoped


def test_search_files_rejects_invalid_regex(tmp_path, monkeypatch):
    from wovra import tools

    monkeypatch.setattr(tools.safety, "PROJECT_ROOT", tmp_path)
    with pytest.raises(ValueError, match="正则表达式无效"):
        tools.search_files("([非法")


def test_search_files_context_lines(monkeypatch, tmp_path):
    """search_files 的 context 参数：匹配行附带前后 N 行（单行内 ⏎ 连接）。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    write_file("app.py", "头部\n目标行\n尾部")
    out = tools_module.search_files("目标", context=1)
    assert "app.py:2:" in out
    assert "头部" in out and "尾部" in out and "⏎" in out
    out = tools_module.search_files("目标")
    assert "头部" not in out.split("｜上下文")[0] or "｜上下文" not in out


def test_glob_files_matches_and_filters_noise(monkeypatch, tmp_path):
    """glob 按文件名模式查找，跳过噪声目录，忽略目录过滤。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.py").write_text("x = 1", encoding="utf-8")
    sub = tmp_path / "docs"
    sub.mkdir()
    (sub / "b.py").write_text("y = 2", encoding="utf-8")
    noise = tmp_path / ".venv"
    noise.mkdir()
    (noise / "c.py").write_text("z = 3", encoding="utf-8")

    result = glob_files("*.py")

    assert "a.py" in result and "docs/b.py" in result
    assert ".venv" not in result
    assert "无匹配文件" in glob_files("*.rs")


def test_search_and_glob_reach_spill_dir(monkeypatch, tmp_path):
    """显式指定 output/spill 时必须能搜到刚落盘的大输出。

    2026-09-12 用户口径：大输出可以不全加载，但必须能**快速定位**。
    若 output/ 永远被当噪声跳过，「量大不进上下文」就变成「永远找不到」。
    噪声目录现在按**起点**判定：显式进去就照搜，默认起点仍跳过。
    """
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    spill = tmp_path / "output" / "spill"
    spill.mkdir(parents=True)
    (spill / "20260912-000000-run_command.txt").write_text(
        "开头\n中间 ERROR 关键失败\n结尾", encoding="utf-8"
    )

    hit = tools_module.search_files("ERROR", directory="output/spill")
    assert "run_command.txt:2:" in hit and "关键失败" in hit

    listed = tools_module.glob_files("*.txt", directory="output/spill")
    assert "run_command.txt" in listed

    # 默认起点仍把 output/ 当噪声跳过——平时搜索的手感不变
    assert "无匹配" in tools_module.search_files("ERROR")


def test_search_files_directory_may_be_a_single_file(monkeypatch, tmp_path):
    """search_files 的 directory 指向**文件** → 就在该文件里搜（不再要求换参数）。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    write_file("app.py", "def foo(): pass\nx = 1\n")
    write_file("other.py", "foo = 2\n")
    result = tools_module.search_files("foo", directory="app.py")
    assert "app.py:1" in result and "other.py" not in result


def test_search_files_directory_is_dir_still_walks(monkeypatch, tmp_path):
    """目录入参照旧遍历整个目录（上一条改的是"传文件"这条路）。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    write_file("app.py", "def foo(): pass\n")
    write_file("other.py", "foo = 2\n")
    result = tools_module.search_files("foo", directory=".")
    assert "app.py:1" in result and "other.py:1" in result


def test_search_files_directory_missing_gives_hint(monkeypatch, tmp_path):
    """search_files 的 directory 不存在 → 提示路径，不再静默"无匹配"。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    result = tools_module.search_files("foo", directory="no-such-dir")
    assert "directory 不存在" in result and "no-such-dir" in result


def test_search_no_match_points_at_noise_dir(monkeypatch, tmp_path):
    """零命中真因是产物目录被跳过 → 指出文件:行号，指路显式 directory。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.py").write_text("nothing here", encoding="utf-8")
    spill = tmp_path / "output" / "spill"
    spill.mkdir(parents=True)
    (spill / "run.txt").write_text("开头\n目标 ERROR_SPILL\n结尾", encoding="utf-8")

    result = tools_module.search_files("ERROR_SPILL")

    assert "无匹配" in result
    assert "output/spill/run.txt:2" in result
    assert "directory" in result


def test_search_no_match_mentions_glob_filter(monkeypatch, tmp_path):
    """零命中真因是 glob 限定过窄 → 说明 glob 只按文件名过滤，给出省略它的走法。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.py").write_text("TARGET", encoding="utf-8")

    result = tools_module.search_files("TARGET", glob="*.md")

    assert "无匹配" in result
    assert "glob='*.md'" in result and "省略 glob" in result


def test_search_no_match_stays_quiet_when_truly_absent(monkeypatch, tmp_path):
    """三种原因都不是 → 不加任何提示（旧版在此处同样回原句，不许无中生有）。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.py").write_text("x = 1", encoding="utf-8")

    result = tools_module.search_files("NOPE_NO_SUCH_TOKEN")

    assert result == "无匹配：pattern='NOPE_NO_SUCH_TOKEN', directory='.', glob='*'"


def test_glob_files_directory_is_file_gives_hint(monkeypatch, tmp_path):
    """glob_files 的 directory 指向文件 → 提示用 read_file（不再静默"无匹配文件"）。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    write_file("app.py", "x")
    result = tools_module.glob_files("*.py", directory="app.py")
    assert "文件而非目录" in result and "read_file" in result


def test_glob_no_match_points_at_noise_directory(monkeypatch, tmp_path):
    """零命中真因是噪声目录 → 指出去向，不再甩"隐藏文件未计入"。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "big.txt").write_text("x", encoding="utf-8")

    result = glob_files("*.txt")

    assert "无匹配文件" in result
    assert "噪声目录" in result and "output" in result
    assert "directory='output'" in result


def test_glob_no_match_explains_pattern_depth(monkeypatch, tmp_path):
    """零命中真因是 pattern 层级 → 给出能命中的写法。

    现场（2026-09-17）：`glob_files('src/*.py')` 自仓库根零命中，旧提示说是
    隐藏文件的锅，据此推出过错误机制；真因是 `*` 只覆盖一层。
    """
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    pkg = tmp_path / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "a.py").write_text("x = 1", encoding="utf-8")

    result = glob_files("src/*.py")

    assert "无匹配文件" in result
    assert "src/**/*.py" in result


def test_glob_no_match_keeps_hidden_switch_hint(monkeypatch, tmp_path):
    """三种原因都不是（确实没有这种文件）→ 仍提示 include_hidden 这个出口。"""
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "a.py").write_text("x = 1", encoding="utf-8")

    result = glob_files("*.rs")

    assert "无匹配文件" in result and "include_hidden" in result


def test_oversized_files_are_reported_not_silently_skipped(tmp_path, monkeypatch):
    """超大文件被跳过时**必须说出来**（2026-09-24，外部评审查出）。

    原先 `search_files` 对超 `_SEARCH_MAX_BYTES`（8MB）的文件直接 `continue`、
    一个字不提——模型搜不到就以为"文件里没有"，真实原因却是"这个文件压根没被
    搜"。这比慢一点危险得多：它会得出**错误结论**。同函数的
    `_search_no_match_hint` 对另两种跳法（噪声目录、glob 过滤）都做了归因。
    """
    from wovra import tools as tools_module

    monkeypatch.setattr(tools_module.safety, "PROJECT_ROOT", tmp_path)
    (tmp_path / "small.txt").write_text("NEEDLE 在这里\n", encoding="utf-8")
    (tmp_path / "huge.txt").write_text("x" * 9_000_000, encoding="utf-8")

    from wovra.tools import search_files

    hit = search_files("NEEDLE", directory=".")
    assert "NEEDLE" in hit
    assert "未被搜索" in hit, f"跳过大文件没说：{hit[:300]}"
    assert "huge.txt" in hit and "9.0MB" in hit, hit[:300]
    # 关键：明确告诉模型"别据此刻断文件里没有"
    assert "别据此判断" in hit, hit[:400]

    # 零命中时同样要说（否则模型会断定"搜遍了都没有"）
    miss = search_files("NOTHING_AT_ALL", directory=".")
    assert "无匹配" in miss and "未被搜索" in miss, miss[:300]
