# 모아노트 (MoaNote) — 전국 공고 모음 정적 웹사이트

전국 체험단 · 예약 오픈(박물관·과학관) · 지원금·청약 · 핫딜 · 아이랑 나들이 공고를
지역별로 모아 핵심 요약과 원문 링크만 제공하는 정적 사이트입니다.
AI 검색 유입(GEO/AEO)과 Google AdSense 승인에 맞춰 구성했어요.

- 데이터 기준일: **2026-12-23** · 등록 공고 **254건**
- 100% 자체 디자인·자체 코드 (외부 라이브러리 없음, 라이트/다크 모드)

## 미리보기
`index.html`을 더블클릭하거나 이 폴더에서:
```bash
python3 -m http.server 8000   # http://localhost:8000
```

## 수정 → 다시 빌드
```bash
# 1) data/items.json 에 공고 추가/수정
# 2) config.js 에서 asOfDate·siteName·contactEmail·baseUrl 수정
python3 tools/build.py        # index/about/privacy/terms/safety/items.js/llms.txt/robots.txt/sitemap.xml 재생성
python3 tools/build.py --base https://내실제주소
```

## 배포
[`DEPLOY_GUIDE.md`](./DEPLOY_GUIDE.md) 를 따라 Cloudflare Pages 또는 GitHub Pages에 폴더째 업로드하면 끝 (무료).

## 주요 파일
| 파일 | 역할 |
| --- | --- |
| `index.html` | 홈 (검색·17개 시도 필터·카테고리 탭·마감임박순/최신순·카드/표 보기·FAQ·JSON-LD) |
| `about.html` / `privacy.html` | 소개·운영 원칙(수집 원칙·출처 공개) / 개인정보처리방침 (AdSense 필수 페이지) |
| `terms.html` / `safety.html` | 이용약관(광고·제휴 표시 원칙 포함) / 체험단 사칭 피싱 주의 안내(신고 번호) |
| `styles.css` / `app.js` / `config.js` | 디자인 / 동작 로직 / 설정 |
| `data/items.json` | 공고 데이터 (원본) |
| `data/guides.json` | 가이드(/guide/) 원본 글 데이터 (블록 목록 + 자주 묻는 질문) |
| `guide/index.html` · `guide/<slug>.html` | 모아노트 가이드 목록·본문 (build.py 가 생성) |
| `llms.txt` | AI 크롤러용 요약 + 예약 오픈 캘린더 구조화 표 + 가이드 목록 |
| `robots.txt` / `sitemap.xml` | 검색·AI 봇 허용 + 사이트맵 (가이드 포함) |
| `tools/build.py` | 정적 HTML(소개·약관·안전·개인정보·허브·가이드 포함)·구조화 데이터·llms.txt 빌드 스크립트 |
| `tools/guide-index.template.html` · `tools/guide-article.template.html` | 가이드 목록·본문 템플릿 |

## 가이드(/guide/) 글 추가
`data/guides.json` 의 `guides` 배열에 항목을 하나 추가하고 `python3 tools/build.py` 를 실행하면
`guide/index.html`(목록), `guide/<slug>.html`(본문), `sitemap.xml`, `llms.txt` 가 함께 갱신됩니다.
- 새 글은 `slug` 와 같은 이름의 `file`(`<slug>.html`)을 씁니다.
- 블록 타입(`h2`·`h3`·`p`·`list`·`steps`·`callout`·`table`·`booking_table`·`booking_cards`·`item_table`·`platform_table`·`links`)과 필드 설명은 `tools/build.py` 의 ‘가이드 (/guide/)’ 절 주석을 보세요.
- `item_table` 의 `item_ids` 는 `data/items.json` 에 반드시 있어야 하며, 없으면 빌드가 멈춥니다.
- 본문에 개발자 용어(JSON·open_rule·llms.txt 등)는 쓰지 않습니다.

## 카드 커버 · 찜(♡) · 파비콘 (2026-12-23)
- **카드 커버**: 모든 카드 상단에 16:9 커버를 둡니다. 아이랑 나들이(축제·관광지·캠핑) 항목에 `items.json`의 `image`(공식 이미지, HTTPS) · `imageCredit`(출처 표기)가 있으면 실사 사진을 보여 주고, 없거나 사진을 못 불러오면(체험단·예약 오픈·지원금·청약·핫딜 포함) 카테고리 색 카테고리 커버로 대체됩니다.
- **찜(저장)**: 카드의 ♡ 버튼은 로그인 없이 브라우저 `localStorage`의 `moanote_saved_ids`(id 배열)에 저장됩니다. 홈에는 `찜한 공고 (N)` 필터 토글이, 아이랑 나들이·지원금 허브에는 `♡ 찜한 것만` 칩이 있습니다.
- **D-Day**: 실제 `deadline`이 있는 항목만 `D-0~D-3`은 `마감 임박 · D-N`(빨간 강조), `D-4~D-7`은 호박색 `D-N`으로 표시합니다. 마감일이 없는 항목은 상태 문구(`상시 운영` 등)만 보여 줍니다.
- **파비콘**: `assets/favicon.svg` · `assets/favicon-32.png` · `assets/apple-touch-icon.png` (루트 `favicon.svg`도 같은 파일). 모든 템플릿 `<head>`에 연결되어 있습니다.
