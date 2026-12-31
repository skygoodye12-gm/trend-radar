# 트렌드 레이더 데이터 저장소

Muse 트렌드 레이더 앱의 데이터를 GitHub로 백업·이전하고, 매일 자동 수집으로
`data/latest.json`을 갱신하기 위한 저장소입니다.

> 주의: 공개 저장소라 후보·소싱 정보를 누구나 볼 수 있습니다.
> API 키 같은 비밀값은 파일에 적지 말고 GitHub Secrets에만 넣으세요.

## 구조

```text
.github/workflows/collect.yml   매일 한국시간 오전 7시(UTC 22:00 전날) + 수동 실행
scripts/collect.py              수집 스크립트 (Python 표준 라이브러리만 사용)
data/latest.json                최신 전체 데이터 (앱 내보내기 형식과 동일)
data/snapshots/YYYY-MM-DD.json  날짜별 스냅샷 (latest.json과 같은 내용)
```

## 처음 시작하기

1. Muse 트렌드 레이더 앱 하단 **관리자 영역 → 전체 데이터 JSON 내보내기**로
   파일을 내려받습니다.
2. 내려받은 파일을 이 저장소의 `data/latest.json`으로 올립니다.
   (같은 파일을 `data/snapshots/내보낸날짜.json`으로도 올리면 이력이 남습니다.)
3. GitHub 저장소 **Actions** 탭에서 `트렌드 레이더 일일 수집` →
   **Run workflow**로 첫 수집을 실행해 확인합니다.
4. 이후에는 매일 한국시간 오전 7시에 자동 실행되고, 수집 결과가 커밋됩니다.
5. `trend_radar.html`의 GitHub Raw JSON URL 칸에는 아래 주소를 넣습니다.

```text
https://raw.githubusercontent.com/skygoodye12-gm/trend-radar/main/data/latest.json
```

## 필요한 시크릿

| 이름 | 필수 | 설명 |
|---|---|---|
| `YOUTUBE_API_KEY` | 선택 | 유튜브 Data API v3 키. 없으면 유튜브는 `not_configured`로 기록되고 항목을 만들지 않습니다. |

등록 위치: 저장소 **Settings → Secrets and variables → Actions → New repository secret**

네이버·구글 수집에는 키가 필요 없습니다. 네이버 공식 오픈 API(데이터랩)는
분야/키워드 클릭 추이만 제공하고 인기 검색어 순위는 제공하지 않으므로,
스크립트는 공개 순위 화면 엔드포인트를 시도하고 차단되면
`status: blocked`와 메모만 기록합니다. 가짜 순위는 만들지 않습니다.

## 수집 범위와 한계

- **네이버 쇼핑인사이트**: 분야 10개 인기 검색어 순위(2026-12-31 확인 시 분야별 20개).
  GitHub 실행 환경에서 차단될 수 있으며, 그 경우 상태 메모만 남고 기존 이력은 보존됩니다.
- **구글 트렌드 한국**: 공식 급상승 검색어 RSS. `200+` 같은 대략 구간 표기는
  표시 그대로 저장하며 절대 검색수가 아닙니다. 쇼핑 전용 신호는 만들지 않습니다.
- **유튜브**: API 키가 있을 때 최근 7일 상품 관련 영상(리뷰·언박싱·추천템 검색,
  한국 지역, 조회수순). 조회수는 영상 기준 수치이고 공식 분야 순위가 아닙니다.
- **인스타그램·스레드**: 자동 수집하지 않습니다. `meta.channels`에
  `not_collected`로 명시됩니다.
- **중국 소싱 신규 가설**: 자동 생성하지 않습니다. 기존 `china_candidates`만 보존됩니다.
- 수집 실패·비교 데이터 부족 시 가짜 데이터를 만들지 않고 상태와 메모만 기록합니다.

## 데이터 형식

최상위 키는 Muse 앱 내보내기와 같습니다.

```json
{
  "meta": {
    "app_name": "트렌드 레이더",
    "source": "github-actions-collect",
    "schema_version": 1,
    "timezone": "Asia/Seoul",
    "date": "2026-12-31",
    "collected_at": "2026-12-31T07:00:00+09:00",
    "exported_at": "2026-12-30T22:00:00+00:00",
    "channels": { "naver_shopping_insight": {}, "google": {}, "youtube": {},
                  "instagram": {}, "threads": {}, "china_sourcing": {} },
    "counts": {},
    "entry_counts": {}
  },
  "exportedAt": "2026-12-31",
  "appName": "트렌드 레이더",
  "counts": {},
  "candidates": [],
  "seeds": [],
  "seed_proposals": [],
  "shopping_snapshots": [],
  "external_trends": [],
  "seasonal_history": [],
  "china_candidates": []
}
```

- 날짜는 `YYYY-MM-DD` 형식입니다.
- 미입력·미측정 값은 `0`이 아닌 `null`입니다.
- `shopping_snapshots`는 날짜별 1건 안에 분야별 순위 `entries`를,
  `external_trends`는 출처(google/youtube)+날짜별 1건 안에 `entries`를 담습니다.
- 수집 스크립트는 기존 `data/latest.json`의 후보·씨앗·제안·계절 이력·중국 후보와
  과거 스냅샷을 보존하고, 오늘 날짜의 쇼핑·구글·유튜브 항목만 교체합니다.

## 로컬 실행

```bash
python3 scripts/collect.py
```

Python 3.10 이상이면 되고 추가 패키지는 필요 없습니다.
유튜브까지 수집하려면 `YOUTUBE_API_KEY` 환경변수를 설정하세요.
