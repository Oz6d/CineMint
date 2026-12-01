"""「添加规格」功能的回归测试。

覆盖：
- 规格分类（分辨率 / HDR / 来源 / 版本 / 发布标签 / 视频编码 / 音频 / 发布组）；
- 乱序输入按影视库「附加信息顺序」拼进整理后文件名；
- {release} 模板把规格插到原发布信息的正确位置；
- POST /api/items/specs 保存 / 覆盖 / 清空 / 批量；
- POST /api/items/specs/preview 预览；
- 规格覆盖文件名里已解析出的同类信息，手动整理后名称仍然优先；
- 海报墙作品接口与整理预览同步使用规格。

运行：cd backend && .venv/bin/python ../tests/test_spec_tags.py
使用临时数据库与临时媒体，不访问真实库。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
TEMP_DATA = tempfile.mkdtemp(prefix="cinemint-specs-")
MEDIA_ROOT = tempfile.mkdtemp(prefix="cinemint-specs-media-")
os.environ["CINEMINT_DATA_DIR"] = TEMP_DATA
os.environ["CINEMINT_DEMO"] = "false"
os.environ["CINEMINT_ADMIN_PASSWORD"] = "cinemint"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.naming import DEFAULT_NAMING, DEFAULT_SCRAPE, build_target  # noqa: E402
from app.core.parser import parse_media_name  # noqa: E402
from app.core.rss import normalize_config as normalize_rss_config  # noqa: E402
from app.core.spec_tags import (  # noqa: E402
    apply_spec_tags,
    apply_specs_to_rows,
    classify_spec,
    merge_specs,
    split_spec_input,
)
from app.core.subscriptions import normalize_config as normalize_quark_config  # noqa: E402
from app.db import dumps, execute, now  # noqa: E402
from app.main import app  # noqa: E402


def check(name: str, actual, expected) -> bool:
    if actual == expected:
        return True
    print(f"FAIL  {name}\n  expected: {expected!r}\n  actual:   {actual!r}")
    return False


NAMING = {
    **DEFAULT_NAMING,
    "movie_file": "{title} ({year}){tags}",
    "episode_file": "{title} S{season:02d}E{episode:02d}{tags}",
    "tag_fields_movie": ["resolution", "hdr", "source", "video", "audio", "edition"],
    "tag_fields_tv": ["resolution", "hdr", "source", "video", "audio", "edition"],
    "tag_separator_movie": ".",
    "tag_separator_tv": ".",
    "include_tmdb_id": False,
}


def build(specs: str, source_name: str, parsed: dict, naming: dict | None = None, media_type: str = "movie"):
    parsed = apply_spec_tags(parsed, split_spec_input(specs))
    match = {"tmdb_id": 1, "media_type": media_type, "title": "测试", "year": 2025}
    return build_target(
        parsed,
        match,
        naming or NAMING,
        extension=".mkv",
        source_name=source_name,
    )[1]


def main() -> int:
    passed = total = 0

    def expect(name: str, actual, expected) -> None:
        nonlocal passed, total
        total += 1
        passed += check(name, actual, expected)

    # ---------- 分类 ----------
    for value, field in [
        ("1080p", "resolution"),
        ("2160P", "resolution"),
        ("1920x1080", "resolution"),
        ("4K", "resolution"),
        ("DV", "hdr"),
        ("HDR10+", "hdr"),
        ("WEBRIP", "source"),
        ("web-dl", "source"),
        ("BDrip", "source"),
        ("REMUX", "source"),
        ("BluRay", "source"),
        ("AAC", "audio"),
        ("DTS-HD.MA", "audio"),
        ("TrueHD.7.1.Atmos", "audio"),
        ("HEVC", "video"),
        ("x265", "video"),
        ("DC", "edition"),
        ("导演剪辑版", "edition"),
        ("REPACK", "release_notes"),
        ("国语", "release_notes"),
    ]:
        expect(f"classify {value}", classify_spec(value), field)

    # ---------- 输入拆分 ----------
    expect(
        "split specs",
        split_spec_input("1080p, AAC ，WEBRIP;BDrip ,, aac"),
        ["1080p", "AAC", "WEBRIP", "BDrip"],
    )
    expect("merge append", merge_specs(["1080p"], ["AAC", "1080P"], "append"), ["1080p", "AAC"])
    expect("merge replace", merge_specs(["1080p"], ["AAC"], "replace"), ["AAC"])
    expect("merge clear", merge_specs(["1080p"], [], "clear"), [])
    expect("merge remove", merge_specs(["1080p", "AAC", "DC"], "AAC", "remove"), ["1080p", "DC"])

    # ---------- 按设置顺序拼接（输入顺序是乱的） ----------
    parsed = parse_media_name("Movie.2024.mkv").to_dict()
    expect(
        "order by naming settings",
        build("DC, AAC, WEBRIP, 1080p, DV", "Movie.2024.mkv", parsed),
        "测试 (2025) 1080p.DV.WEBRIP.AAC.DC.mkv",
    )
    # 规格覆盖文件名里已有的同类信息
    parsed = parse_media_name("Movie.2024.2160p.WEB-DL.x265.mkv").to_dict()
    expect(
        "spec overrides parsed value",
        build("1080p,BDrip", "Movie.2024.2160p.WEB-DL.x265.mkv", parsed),
        "测试 (2025) 1080p.BDrip.x265.mkv",
    )
    # 设置里没有的字段不会出现在 {tags} 模板里
    expect(
        "field not in order is omitted",
        build("REPACK", "Movie.2024.mkv", parse_media_name("Movie.2024.mkv").to_dict()),
        "测试 (2025).mkv",
    )
    # 同字段重复只保留第一个
    mapping_detail = apply_spec_tags({}, ["WEBRIP", "BDrip"])
    expect("duplicate field keeps first", mapping_detail.get("source"), "WEBRIP")

    # ---------- {release} 模板 ----------
    release_naming = {
        **NAMING,
        "movie_file": "{title} ({year}){release}",
    }
    parsed = parse_media_name("Movie.2024.2160p.WEB-DL.DDP5.1.Atmos-GROUP.mkv").to_dict()
    expect(
        "release template inserts specs in order",
        build("1080p,AAC", "Movie.2024.2160p.WEB-DL.DDP5.1.Atmos-GROUP.mkv", parsed, release_naming),
        "测试 (2025) 1080p.WEB-DL.AAC.mkv",
    )
    parsed = parse_media_name("Movie.2024.1080p.BluRay.mkv").to_dict()
    expect(
        "release template appends missing spec",
        build("DV,DC", "Movie.2024.1080p.BluRay.mkv", parsed, release_naming),
        "测试 (2025) 1080p.DV.BluRay.DC.mkv",
    )

    # ---------- 订阅配置与自动应用 ----------
    quark_cfg = normalize_quark_config(
        {"share_url": "https://pan.quark.cn/s/abc123def456", "spec_tags": "1080p,AAC,DV"},
        "测试订阅",
    )
    expect("quark config spec tags", quark_cfg.get("spec_tags"), ["1080p", "AAC", "DV"])
    rss_cfg = normalize_rss_config(
        {
            "feed_urls": ["https://mikanime.tv/RSS/Bangumi?bangumiId=1"],
            "spec_tags": ["1080p", "AAC"],
        },
        "测试 RSS",
    )
    expect("rss config spec tags", rss_cfg.get("spec_tags"), ["1080p", "AAC"])

    # ---------- API ----------
    media = Path(MEDIA_ROOT)
    inbox = media / "inbox"
    target = media / "library"
    inbox.mkdir(parents=True)
    target.mkdir(parents=True)
    (inbox / "Movie.2024.mkv").write_bytes(b"video")
    (inbox / "Show.S01E01.mkv").write_bytes(b"video")

    with TestClient(app) as client:
        expect("login", client.post("/api/auth/login", json={"password": "cinemint"}).status_code, 200)
        source_id = execute(
            "INSERT INTO sources(name, type, config, created_at, updated_at) VALUES(?,?,?,?,?)",
            ("规格测试源", "local", dumps({"base_path": str(media)}), now(), now()),
        )
        library_id = execute(
            "INSERT INTO libraries(source_id, name, root_path, target_root, media_type, naming, scrape, "
            "enabled, is_demo, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                source_id,
                "规格测试库",
                "inbox",
                "library",
                "auto",
                dumps(NAMING),
                dumps({**DEFAULT_SCRAPE, "enabled": False}),
                1,
                0,
                now(),
                now(),
            ),
        )
        movie_id = execute(
            "INSERT INTO items(library_id, source_path, file_name, size, mtime, parsed, match, status, "
            "match_key, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                library_id,
                "inbox/Movie.2024.mkv",
                "Movie.2024.mkv",
                10,
                0,
                dumps({"title": "测试", "year": 2025, "media_type": "movie"}),
                dumps({"tmdb_id": 1, "media_type": "movie", "title": "测试", "year": 2025}),
                "matched",
                "movie:1",
                now(),
                now(),
            ),
        )
        episode_id = execute(
            "INSERT INTO items(library_id, source_path, file_name, size, mtime, parsed, match, status, "
            "match_key, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                library_id,
                "inbox/Show.S01E01.mkv",
                "Show.S01E01.mkv",
                10,
                0,
                dumps({"title": "测试", "year": 2025, "media_type": "tv", "season": 1, "episode": 1}),
                dumps({"tmdb_id": 1, "media_type": "tv", "title": "测试", "year": 2025}),
                "matched",
                "tv:1",
                now(),
                now(),
            ),
        )

        detail = client.get(f"/api/items/{movie_id}")
        expect("detail empty specs", detail.json().get("spec_tags"), [])
        expect("auto name before specs", detail.json().get("planned_name"), "测试 (2025).mkv")

        preview = client.post(
            "/api/items/specs/preview",
            json={"item_ids": [movie_id, episode_id], "specs": "AAC,1080p,DC"},
        )
        expect("preview status", preview.status_code, 200)
        preview_items = {entry["id"]: entry for entry in preview.json().get("items", [])}
        expect(
            "preview movie name",
            preview_items.get(movie_id, {}).get("planned_name"),
            "测试 (2025) 1080p.AAC.DC.mkv",
        )
        expect(
            "preview episode name",
            preview_items.get(episode_id, {}).get("planned_name"),
            "测试 S01E01.1080p.AAC.DC.mkv",
        )
        expect(
            "preview applied fields",
            [entry.get("field") for entry in preview.json().get("applied", [])],
            ["audio", "resolution", "edition"],
        )

        saved = client.post(
            "/api/items/specs",
            json={"item_ids": [movie_id, episode_id], "specs": "AAC,1080p,DC"},
        )
        expect("save status", saved.status_code, 200)
        expect("save updated count", saved.json().get("updated"), 2)
        expect(
            "saved movie name",
            {entry["id"]: entry for entry in saved.json().get("items", [])}.get(movie_id, {}).get("planned_name"),
            "测试 (2025) 1080p.AAC.DC.mkv",
        )

        again = client.get(f"/api/items/{movie_id}")
        expect("detail specs list", again.json().get("spec_tags"), ["AAC", "1080p", "DC"])
        expect("detail planned name", again.json().get("planned_name"), "测试 (2025) 1080p.AAC.DC.mkv")

        listed = client.get(f"/api/libraries/{library_id}/items?status=matched").json().get("items", [])
        listed_movie = next((entry for entry in listed if entry.get("id") == movie_id), {})
        expect("list planned name", listed_movie.get("planned_name"), "测试 (2025) 1080p.AAC.DC.mkv")
        expect("list auto name", listed_movie.get("auto_name"), "测试 (2025) 1080p.AAC.DC.mkv")

        plan = client.post(f"/api/libraries/{library_id}/plan", json={"item_ids": [movie_id]})
        expect(
            "organize plan uses specs",
            (plan.json().get("items") or [{}])[0].get("target_name_override"),
            "",
        )
        expect(
            "organize plan target",
            (plan.json().get("items") or [{}])[0].get("target_path", "").rsplit("/", 1)[-1],
            "测试 (2025) 1080p.AAC.DC.mkv",
        )
        expires = client.post(
            f"/api/libraries/{library_id}/rename-plan",
            json={"item_ids": [movie_id], "rename_files": True, "rename_folders": False},
        )
        expect(
            "rename plan uses specs",
            (expires.json().get("items") or [{}])[0].get("desired_file_name"),
            "测试 (2025) 1080p.AAC.DC.mkv",
        )

        works = client.get(f"/api/libraries/{library_id}/works").json().get("works", [])
        work_items = [entry for work in works for entry in work.get("items", [])]
        work_movie = next((entry for entry in work_items if entry.get("id") == movie_id), {})
        expect("work planned name", work_movie.get("planned_name"), "测试 (2025) 1080p.AAC.DC.mkv")
        expect("work spec tags", work_movie.get("spec_tags"), ["AAC", "1080p", "DC"])

        # 追加规格
        appended = client.post(
            "/api/items/specs", json={"item_ids": [movie_id], "specs": "DV"}
        )
        expect("append status", appended.status_code, 200)
        expect(
            "append keeps order",
            client.get(f"/api/items/{movie_id}").json().get("planned_name"),
            "测试 (2025) 1080p.DV.AAC.DC.mkv",
        )
        # 覆盖规格
        replaced = client.post(
            "/api/items/specs",
            json={"item_ids": [movie_id], "specs": "2160p,WEBRIP", "mode": "replace"},
        )
        expect("replace status", replaced.status_code, 200)
        expect(
            "replace rewrites name",
            client.get(f"/api/items/{movie_id}").json().get("planned_name"),
            "测试 (2025) 2160p.WEBRIP.mkv",
        )
        # 清空规格
        cleared = client.post(
            "/api/items/specs", json={"item_ids": [movie_id], "specs": "", "mode": "clear"}
        )
        expect("clear status", cleared.status_code, 200)
        expect("cleared specs", client.get(f"/api/items/{movie_id}").json().get("spec_tags"), [])
        expect(
            "cleared name",
            client.get(f"/api/items/{movie_id}").json().get("planned_name"),
            "测试 (2025).mkv",
        )

        # 单个规格删除：不影响同组文件已有的其他规格
        client.post(
            "/api/items/specs",
            json={"item_ids": [movie_id], "specs": "AAC", "mode": "replace"},
        )
        client.post(
            "/api/items/specs",
            json={"item_ids": [episode_id], "specs": "AAC,DC", "mode": "replace"},
        )
        removed = client.post(
            "/api/items/specs",
            json={"item_ids": [movie_id, episode_id], "specs": "AAC", "mode": "remove"},
        )
        expect("remove status", removed.status_code, 200)
        expect("remove detail", removed.json().get("applied", [{}])[0].get("status"), "removed")
        removed_views = {entry["id"]: entry for entry in removed.json().get("items", [])}
        expect("movie after remove", removed_views.get(movie_id, {}).get("spec_tags"), [])
        expect("episode keeps other spec", removed_views.get(episode_id, {}).get("spec_tags"), ["DC"])
        expect(
            "episode name after remove",
            removed_views.get(episode_id, {}).get("planned_name"),
            "测试 S01E01.DC.mkv",
        )

        # 手动整理后名称优先于规格
        client.put(f"/api/items/{movie_id}", json={"target_name": "手动命名.mkv"})
        client.post("/api/items/specs", json={"item_ids": [movie_id], "specs": "1080p"})
        expect(
            "manual target override kept",
            client.get(f"/api/items/{movie_id}").json().get("target_name_override"),
            "手动命名.mkv",
        )
        expect(
            "auto name still uses specs",
            client.get(f"/api/items/{movie_id}").json().get("planned_name"),
            "测试 (2025) 1080p.mkv",
        )
        expect(
            "manual target still has specs",
            client.get(f"/api/items/{movie_id}").json().get("spec_tags"),
            ["1080p"],
        )

        # 空规格 / 无条目的校验
        expect(
            "empty specs rejected",
            client.post("/api/items/specs", json={"item_ids": [movie_id], "specs": " , "}).status_code,
            400,
        )
        expect(
            "missing items rejected",
            client.post("/api/items/specs", json={"item_ids": [999999], "specs": "1080p"}).status_code,
            404,
        )

        # 订阅把规格自动写到新归属的条目上
        rows = [
            {"id": 1, "spec_tags": None},
            {"id": 2, "spec_tags": dumps(["DC"])},
        ]
        changed = apply_specs_to_rows(rows, ["1080p", "AAC"])
        expect("subscription specs applied count", changed, 2)
        expect("subscription specs row1", rows[0]["spec_tags"], '["1080p","AAC"]')
        expect("subscription specs row2", rows[1]["spec_tags"], '["DC","1080p","AAC"]')
        expect(
            "subscription specs idempotent",
            apply_specs_to_rows(rows, ["1080p", "AAC"]),
            0,
        )

    print(f"\n{passed}/{total} passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
