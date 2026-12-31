#!/usr/bin/env python3
"""트렌드 레이더 일일 수집 (GitHub Actions용).

공개 데이터만 수집한다.
- 네이버 데이터랩 쇼핑인사이트: 분야별 인기 검색어 순위 공개 화면 엔드포인트 시도.
  차단·오류 시 가짜 순위를 만들지 않고 status=blocked/failed와 메모만 기록한다.
  (네이버 공식 오픈 API는 분야/키워드 클릭 추이만 주고 인기 검색어 순위는 주지 않는다.)
- 구글 트렌드 한국: 공식 급상승 검색어 RSS(trending/rss?geo=KR).
  대략 구간 표기(예: 200+)는 화면 표시 그대로만 저장하고 절대 검색수로 환산하지 않는다.
- 유튜브: YOUTUBE_API_KEY 시크릿이 있을 때만 Data API v3로 상품 관련 영상 신호 수집.
  키가 없으면 status=not_configured로 기록하고 항목을 만들지 않는다.
  조회수는 영상 기준 수치이며 합산·환산하지 않는다.
- 인스타그램·스레드·중국 소싱 신규 가설: 자동 생성하지 않는다.
  meta.channels에 not_collected로 명시하고 기존 데이터는 그대로 보존한다.

기존 data/latest.json이 있으면 candidates/seeds/seed_proposals/seasonal_history/
china_candidates와 과거 스냅샷 이력을 보존하고, 오늘 날짜의 쇼핑 스냅샷과
구글/유튜브 항목만 교체·추가한다. 미측정 값은 0이 아닌 null로 둔다.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
USER_AGENT = "trend-radar-collect/1.0 (+https://github.com/skygoodye12-gm/trend-radar)"

# 네이버 쇼핑인사이트 분야 코드(cat_id)와 이름. 분야별 인기 검색어 순위 조회용.
NAVER_CATEGORIES = [
    ("50000000", "패션의류"),
    ("50000001", "패션잡화"),
    ("50000002", "화장품/미용"),
    ("50000003", "디지털/가전"),
    ("50000004", "가구/인테리어"),
    ("50000005", "출산/육아"),
    ("50000006", "식품"),
    ("50000007", "스포츠/레저"),
    ("50000008", "생활/건강"),
    ("50000009", "여가/생활편의"),
]
NAVER_RANK_URL = "https://datalab.naver.com/shoppingInsight/getCategoryKeywordRank.naver"
NAVER_SOURCE_URL = "https://datalab.naver.com/shoppingInsight/sCategory.naver"
GOOGLE_RSS_URL = "https://trends.google.com/trending/rss?geo=KR"
YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
# 유튜브 쇼핑·구매 의도 신호로 볼 제목 표지. 해당 표지가 있는 영상만 shopping으로 분류한다.
YOUTUBE_SHOPPING_MARKERS = ("리뷰", "언박싱", "하울", "추천템", "구매", "제품", "사용기", "비교")
YOUTUBE_QUERIES = ("리뷰", "언박싱", "추천템")

MODEL_KEYS = [
    "candidates",
    "seeds",
    "seed_proposals",
    "shopping_snapshots",
    "external_trends",
    "seasonal_history",
    "china_candidates",
]


def now_kst() -> datetime:
    return datetime.now(KST)


def norm_key(value: str) -> str:
    return re.sub(r"\s+", "", value.strip()).lower()


def http_request(url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    request = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    request.add_header("User-Agent", USER_AGENT)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def empty_payload() -> dict:
    return {key: [] for key in MODEL_KEYS}


def load_existing(path: Path) -> dict:
    if not path.exists():
        return empty_payload()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty_payload()
    payload = empty_payload()
    if isinstance(raw, dict):
        for key in MODEL_KEYS:
            if isinstance(raw.get(key), list):
                payload[key] = raw[key]
    return payload


def collect_naver(today: str) -> dict:
    """분야별 인기 검색어 순위를 시도한다. 실패하면 항목 없이 상태만 남긴다."""
    end = datetime.strptime(today, "%Y-%m-%d").date() - timedelta(days=1)
    start = end - timedelta(days=6)
    entries: list[dict] = []
    failed: list[str] = []
    errors: list[str] = []
    for cid, category in NAVER_CATEGORIES:
        params = urllib.parse.urlencode(
            {
                "cid": cid,
                "timeUnit": "date",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "age": "",
                "gender": "",
                "device": "",
                "page": "1",
                "count": "100",
            }
        ).encode()
        try:
            body = http_request(
                NAVER_RANK_URL,
                data=params,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Referer": NAVER_SOURCE_URL,
                },
            )
            parsed = json.loads(body.decode("utf-8", errors="replace"))
        except Exception as exc:  # 차단·형식 변경 등: 가짜 순위를 만들지 않는다
            failed.append(category)
            errors.append(f"{category}: {type(exc).__name__}")
            continue
        ranks = parsed.get("ranks") if isinstance(parsed, dict) else None
        if not isinstance(ranks, list) or not ranks:
            failed.append(category)
            errors.append(f"{category}: 순위 항목 없음")
            continue
        for item in ranks:
            if not isinstance(item, dict):
                continue
            keyword = str(item.get("keyword") or "").strip()
            rank = item.get("rank")
            if not keyword or not isinstance(rank, int):
                continue
            entries.append(
                {
                    "id": None,
                    "date": today,
                    "category": category,
                    "rank": rank,
                    "keyword": keyword,
                    "norm_key": norm_key(keyword),
                    "source_url": NAVER_SOURCE_URL,
                }
            )
    if entries and not failed:
        status = "success"
        note = "네이버 데이터랩 쇼핑인사이트 분야별 인기 검색어 순위"
    elif entries:
        status = "partial"
        note = f"일부 분야 수집 실패: {', '.join(failed)}"
    else:
        status = "blocked"
        note = (
            "네이버 쇼핑인사이트 순위 수집 차단/실패로 항목을 만들지 않았습니다. "
            f"({'; '.join(errors[:3])}) 공식 오픈 API는 인기 검색어 순위를 제공하지 않습니다."
        )
    return {
        "date": today,
        "status": status,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "source_url": NAVER_SOURCE_URL,
        "attempted_categories": [name for _, name in NAVER_CATEGORIES],
        "failed_categories": failed,
        "note": note,
        "collected_at": today,
        "entries": entries,
    }


def collect_google(today: str) -> dict:
    """구글 트렌드 한국 급상승 검색어 RSS. 쇼핑 신호는 별도 확인이 필요해 만들지 않는다."""
    entries: list[dict] = []
    status = "success"
    note = "구글 트렌드 한국 급상승 검색어 RSS. 대략 구간 표기는 표시 그대로이며 절대 검색수가 아닙니다."
    try:
        body = http_request(GOOGLE_RSS_URL)
        root = ET.fromstring(body)
    except Exception as exc:
        return {
            "source": "google",
            "date": today,
            "status": "failed",
            "period_label": None,
            "source_url": GOOGLE_RSS_URL,
            "note": f"구글 트렌드 RSS 수집 실패: {type(exc).__name__}",
            "collected_at": today,
            "entries": [],
        }
    ht = "{https://trends.google.com/trending/rss}"
    rank = 0
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        rank += 1
        traffic = (item.findtext(f"{ht}approx_traffic") or "").strip() or None
        news_title = (item.findtext(f"{ht}news_item/{ht}news_item_title") or "").strip() or None
        entries.append(
            {
                "id": None,
                "source": "google",
                "date": today,
                "kind": "rising",
                "rank": rank,
                "keyword": title,
                "norm_key": norm_key(title),
                "category": None,
                "growth_label": traffic,
                "interest_index": None,
                "view_label": None,
                "detail": news_title,
                "source_url": GOOGLE_RSS_URL,
            }
        )
        if rank >= 50:
            break
    if not entries:
        status = "partial"
        note = "구글 트렌드 RSS 응답에 급상승 항목이 없어 항목을 만들지 않았습니다."
    return {
        "source": "google",
        "date": today,
        "status": status,
        "period_label": "급상승 검색어 (RSS)",
        "source_url": GOOGLE_RSS_URL,
        "note": note,
        "collected_at": today,
        "entries": entries,
    }


def youtube_get(path: str, params: dict) -> dict:
    url = f"{YOUTUBE_API}/{path}?{urllib.parse.urlencode(params)}"
    return json.loads(http_request(url).decode("utf-8"))


def collect_youtube(today: str) -> dict:
    """유튜브 Data API v3 상품 관련 영상 신호. 키가 없으면 미설정으로 기록한다."""
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    base = {
        "source": "youtube",
        "date": today,
        "period_label": "최근 7일 상품 관련 영상",
        "source_url": "https://www.youtube.com/results?search_query=%EB%A6%AC%EB%B7%B0",
        "collected_at": today,
        "entries": [],
    }
    if not api_key:
        return {
            **base,
            "status": "not_configured",
            "note": "YOUTUBE_API_KEY 시크릿이 없어 유튜브 신호를 수집하지 않았습니다. 항목을 만들지 않습니다.",
        }
    published_after = (now_kst() - timedelta(days=7)).astimezone(timezone.utc)
    published_after_str = published_after.strftime("%Y-%m-%dT%H:%M:%SZ")
    videos: dict[str, dict] = {}
    try:
        for query in YOUTUBE_QUERIES:
            result = youtube_get(
                "search",
                {
                    "part": "snippet",
                    "type": "video",
                    "regionCode": "KR",
                    "relevanceLanguage": "ko",
                    "order": "viewCount",
                    "publishedAfter": published_after_str,
                    "maxResults": "15",
                    "q": query,
                    "key": api_key,
                },
            )
            for item in result.get("items", []):
                video_id = (item.get("id") or {}).get("videoId")
                snippet = item.get("snippet") or {}
                title = str(snippet.get("title") or "").strip()
                if not video_id or not title or video_id in videos:
                    continue
                videos[video_id] = {
                    "title": title,
                    "channel": str(snippet.get("channelTitle") or "").strip() or None,
                    "published_at": snippet.get("publishedAt"),
                    "query": query,
                }
        view_counts: dict[str, str] = {}
        ids = list(videos)
        for offset in range(0, len(ids), 50):
            result = youtube_get(
                "videos",
                {
                    "part": "statistics",
                    "id": ",".join(ids[offset : offset + 50]),
                    "key": api_key,
                },
            )
            for item in result.get("items", []):
                count = (item.get("statistics") or {}).get("viewCount")
                if item.get("id") and count is not None:
                    view_counts[item["id"]] = f"조회수 {int(count):,}회"
    except Exception as exc:
        return {
            **base,
            "status": "failed",
            "note": f"유튜브 API 수집 실패: {type(exc).__name__}. 항목을 만들지 않았습니다.",
        }
    entries: list[dict] = []
    for rank, (video_id, video) in enumerate(videos.items(), start=1):
        title = video["title"]
        kind = "shopping" if any(marker in title for marker in YOUTUBE_SHOPPING_MARKERS) else "rising"
        detail_parts = [part for part in (video["channel"], video["published_at"]) if part]
        entries.append(
            {
                "id": None,
                "source": "youtube",
                "date": today,
                "kind": kind,
                "rank": rank,
                "keyword": title,
                "norm_key": norm_key(title),
                "category": None,
                "growth_label": None,
                "interest_index": None,
                "view_label": view_counts.get(video_id),
                "detail": " · ".join(detail_parts) or None,
                "source_url": f"https://www.youtube.com/watch?v={video_id}",
            }
        )
        if rank >= 30:
            break
    return {
        **base,
        "status": "success" if entries else "partial",
        "note": (
            "유튜브 Data API v3 최근 7일 상품 관련 영상 신호. 조회수는 영상 기준 수치이며 "
            "공식 분야 순위가 아닙니다."
            if entries
            else "유튜브 API 응답에 상품 관련 영상이 없어 항목을 만들지 않았습니다."
        ),
        "entries": entries,
    }


def replace_by_key(rows: list, new_row: dict, key_of) -> list:
    key = key_of(new_row)
    kept = [row for row in rows if not (isinstance(row, dict) and key_of(row) == key)]
    kept.append(new_row)
    return kept


def main() -> int:
    parser = argparse.ArgumentParser(description="트렌드 레이더 일일 수집")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent),
                        help="저장소 루트 (기본: scripts 상위 폴더)")
    parser.add_argument("--date", default=None, help="수집 날짜 YYYY-MM-DD (기본: 오늘 KST)")
    args = parser.parse_args()

    root = Path(args.root)
    data_dir = root / "data"
    snapshots_dir = data_dir / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    latest_path = data_dir / "latest.json"

    collected = now_kst()
    today = args.date or collected.strftime("%Y-%m-%d")
    payload = load_existing(latest_path)

    shopping = collect_naver(today)
    google = collect_google(today)
    youtube = collect_youtube(today)

    payload["shopping_snapshots"] = replace_by_key(
        payload["shopping_snapshots"], shopping, lambda row: row.get("date")
    )
    payload["external_trends"] = replace_by_key(
        payload["external_trends"], google, lambda row: (row.get("source"), row.get("date"))
    )
    payload["external_trends"] = replace_by_key(
        payload["external_trends"], youtube, lambda row: (row.get("source"), row.get("date"))
    )
    payload["shopping_snapshots"].sort(key=lambda row: str(row.get("date") or ""))
    payload["external_trends"].sort(
        key=lambda row: (str(row.get("date") or ""), str(row.get("source") or ""))
    )

    counts = {key: len(payload[key]) for key in MODEL_KEYS}
    entry_counts = {
        "shopping_snapshot_entries": sum(
            len(row.get("entries") or []) for row in payload["shopping_snapshots"]
            if isinstance(row, dict)
        ),
        "external_trend_entries": sum(
            len(row.get("entries") or []) for row in payload["external_trends"]
            if isinstance(row, dict)
        ),
    }
    not_collected_note = "GitHub 자동 수집에서 수집하지 않습니다. 기존 데이터만 보존합니다."
    meta = {
        "app_name": "트렌드 레이더",
        "source": "github-actions-collect",
        "schema_version": 1,
        "timezone": "Asia/Seoul",
        "date": today,
        "collected_at": collected.isoformat(timespec="seconds"),
        "exported_at": collected.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "channels": {
            "naver_shopping_insight": {
                "status": shopping["status"],
                "date": today,
                "collected_at": shopping["collected_at"],
                "entry_count": len(shopping["entries"]),
                "failed_categories": shopping["failed_categories"],
                "note": shopping["note"],
            },
            "google": {
                "status": google["status"],
                "date": today,
                "collected_at": google["collected_at"],
                "entry_count": len(google["entries"]),
                "note": google["note"],
            },
            "youtube": {
                "status": youtube["status"],
                "date": today,
                "collected_at": youtube["collected_at"],
                "entry_count": len(youtube["entries"]),
                "note": youtube["note"],
            },
            "instagram": {
                "status": "not_collected",
                "date": None,
                "collected_at": None,
                "entry_count": None,
                "note": not_collected_note,
            },
            "threads": {
                "status": "not_collected",
                "date": None,
                "collected_at": None,
                "entry_count": None,
                "note": not_collected_note,
            },
            "china_sourcing": {
                "status": "not_collected",
                "date": None,
                "collected_at": None,
                "entry_count": counts["china_candidates"],
                "note": "중국 소싱 신규 가설은 자동 생성하지 않습니다. 기존 후보만 보존합니다.",
            },
        },
        "counts": counts,
        "entry_counts": entry_counts,
    }

    output = {
        "meta": meta,
        "exportedAt": today,
        "appName": "트렌드 레이더",
        "counts": counts,
        **{key: payload[key] for key in MODEL_KEYS},
    }
    text = json.dumps(output, ensure_ascii=False, indent=2) + "\n"
    latest_path.write_text(text, encoding="utf-8")
    (snapshots_dir / f"{today}.json").write_text(text, encoding="utf-8")

    print(f"date={today}")
    print(f"naver_shopping_insight={shopping['status']} entries={len(shopping['entries'])}")
    print(f"google={google['status']} entries={len(google['entries'])}")
    print(f"youtube={youtube['status']} entries={len(youtube['entries'])}")
    print(f"counts={counts}")
    print(f"wrote {latest_path} and {snapshots_dir / (today + '.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
