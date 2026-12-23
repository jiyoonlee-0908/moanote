# 모아노트 배포 가이드 (지윤 님용 · 5분 무료 배포)

이 폴더(`moa-site/`)는 **회원가입·로그인 없이 열리는 정적 웹사이트**예요.
서버나 데이터베이스가 필요 없어서 **Cloudflare Pages**나 **GitHub Pages**에 폴더째 올리면 끝납니다. (무료)

> ⚠️ 배포하기 전에 꼭! `config.js`의 `baseUrl`을 실제 주소로 바꾸고 `python3 tools/build.py`를 한 번 실행해 주세요. (아래 1번)

---

## 0. 먼저 내 컴퓨터에서 미리보기

- **방법 A (가장 쉬움)**: `moa-site` 폴더의 `index.html`을 더블클릭 → 브라우저에서 열립니다.
  - `data/items.js` 덕분에 파일로 열어도 검색·필터·정렬·표 보기가 다 동작해요.
- **방법 B (실서버와 똑같이)**: 이 폴더에서 아래 실행 후 `http://localhost:8000` 접속
  ```bash
  python3 -m http.server 8000
  ```

---

## 1. 배포 전에 바꿀 것 (딱 2가지)

`config.js` 맨 아래 `window.MOA_CONFIG = { ... }` 안의 값만 고치면 됩니다.

| 항목 | 지금 값 | 바꿀 값 |
| --- | --- | --- |
| `baseUrl` | `https://moanote.pages.dev` | 배포 후 받은 실제 주소 (예: `https://moanote.pages.dev` 또는 내 도메인 `https://moanote.co.kr`) |
| `contactEmail` | `2gyooon@gmail.com` | 공개용 문의 메일. 개인 Gmail을 그대로 써도 되지만, **전용 메일(예: `moanote.help@gmail.com`)을 새로 만들어 쓰는 걸 권장**해요 (스팸 방지) |
| `siteName` | `모아노트` | 나중에 이름을 바꾸고 싶을 때 여기만 바꾸면 돼요 |

바꾼 뒤 이 폴더에서 아래를 실행하면 `index.html`·`about.html`·`privacy.html`·`terms.html`·`safety.html`·`llms.txt`·`robots.txt`·`sitemap.xml`이 한 번에 새 값으로 다시 만들어져요.

```bash
python3 tools/build.py
# 주소만 잠깐 바꿔서 빌드하고 싶으면:
python3 tools/build.py --base https://내주소
```

---

## 2. Cloudflare Pages에 무료 배포 (추천 · 5분)

### 방법 A — 폴더 직접 업로드 (Git 필요 없음)
1. https://dash.cloudflare.com 에 로그인 → 왼쪽 **Compute (Workers)** → **Workers & Pages** → **Create** → **Pages** 탭 → **Upload assets**
2. 프로젝트 이름 입력 (예: `moanote`) → **Create project**
3. `moa-site` 폴더를 끌어다 놓기 (폴더째! zip 말고 폴더 안의 파일들이 루트에 오게)
   - `index.html`, `about.html`, `privacy.html`, `terms.html`, `safety.html`, `styles.css`, `app.js`, `config.js`, `favicon.svg`, `robots.txt`, `sitemap.xml`, `llms.txt`, `data/`, `assets/`, `tools/` 가 모두 들어가야 해요.
4. **Deploy site** → 잠시 뒤 `https://moanote.pages.dev` 같은 주소가 나옵니다.
5. 주소가 나오면 `config.js`의 `baseUrl`을 그 주소로 바꾸고 `python3 tools/build.py` 실행 → 다시 3번처럼 업로드(새 배포).

### 방법 B — GitHub에 올려 두고 자동 배포 (수정할 때 편함)
1. GitHub에 새 저장소 생성 (예: `moa-note`, Public)
2. `moa-site` 폴더 **안의 파일들**을 저장소 루트에 업로드 (GitHub 웹 → Add file → Upload files)
3. Cloudflare Pages → **Connect to Git** → 저장소 선택 → Build settings:
   - Framework preset: `None`
   - Build command: *(비워 두기)*
   - Build output directory: `/`
4. **Save and Deploy** → 이후 GitHub에 수정본을 올리면 자동으로 다시 배포돼요.

### 방법 C — 명령어 한 줄 (wrangler)
```bash
npm install -g wrangler        # 또는 npx wrangler
wrangler pages deploy moa-site --project-name moanote
```

---

## 3. GitHub Pages에 무료 배포

1. https://github.com/new → 저장소 이름 `moa-note` → **Public** → Create
2. 저장소 화면의 **uploading an existing file** 링크로 `moa-site` 폴더 **안의 파일들**을 전부 업로드 → Commit
3. 저장소 **Settings → Pages** → Source: `Deploy from a branch` → Branch: `main` / 폴더: `/(root)` → **Save**
4. 1~2분 뒤 `https://<깃허브아이디>.github.io/moa-note/` 에서 열립니다.
5. `config.js`의 `baseUrl`을 그 주소(끝에 `/` 없이)로 바꾸고 다시 빌드 → 수정 파일 업로드
   ```bash
   python3 tools/build.py --base https://<깃허브아이디>.github.io/moa-note
   ```
   > GitHub Pages는 프로젝트 저장소면 하위 경로(`/moa-note/`)가 붙어요. `baseUrl`에 그 경로까지 꼭 넣어 주세요.

---

## 4. 내 도메인 연결 (선택 · 연 1~2만 원)

1. 도메인 구입 (Cloudflare Registrar, 가비아, Namecheap 등 — `.com`은 보통 연 1~2만 원대)
2. **Cloudflare Pages** 사용 중이면: 프로젝트 → **Custom domains** → **Set up a custom domain** → 예 `moanote.co.kr` 입력 → 안내대로 DNS(보통 CNAME `moanote` → `moanote.pages.dev`) 추가 → 자동으로 HTTPS(SSL) 발급
3. **GitHub Pages** 사용 중이면: 저장소 Settings → Pages → Custom domain 입력 → DNS에 CNAME 레코드 추가 + `Enforce HTTPS` 체크
4. 도메인이 연결되면 `config.js`의 `baseUrl`을 `https://내도메인`으로 바꾸고 `python3 tools/build.py` 실행 후 다시 배포
5. (선택) 네이버 서치어드바이저(https://searchadvisor.naver.com) · 구글 서치콘솔(https://search.google.com/search-console)에 사이트 등록 → `https://내도메인/sitemap.xml` 제출

---

## 5. 새 공고 추가 · 매일 자동 갱신

### 5-1. 공고 1건 추가하는 법 (제일 자주 하는 일)
1. `data/items.json`을 열고 `"items": [` 안에 아래 예시를 복사해 붙여넣고 값만 바꿉니다.

**① 체험단·청약·핫딜·나들이 공고 예시**
```json
{
  "id": "exp-example-20261222",
  "title": "공고 제목",
  "provider": "플랫폼 이름",
  "category": "체험단",
  "region": "인천",
  "regionDetail": "검단구 ○○동",
  "summary": "핵심 혜택 한 줄",
  "highlights": ["모집 10명 · 신청 2명 (0.2:1)", "인스타그램 릴스", "발표 12.28"],
  "channel": "인스타그램 릴스",
  "condition": "30초 이상·자막 필수",
  "deadline": "2026-12-28",
  "competition": { "capacity": 10, "applicants": 2 },
  "url": "https://원문-주소",
  "linkType": "origin",
  "sourceName": "출처 표기",
  "listedAt": "2026-12-22",
  "checkedAt": "2026-12-22"
}
```

**② 예약 오픈(박물관·과학관) 예시** — `open_rule`, `age_group`, `fee`, `official_url`은 **공식 누리집에서 확인한 값만** 적어요. 확인 못 했으면 아예 넣지 않습니다.
```json
{
  "id": "booking-example",
  "title": "○○어린이박물관 (지역)",
  "provider": "○○박물관",
  "category": "예약 오픈",
  "region": "서울",
  "regionDetail": "○○구 ○○로",
  "summary": "한 줄 소개",
  "highlights": ["회차·운영시간 등"],
  "channel": "공식 누리집 예약",
  "open_rule": "관람일 14일 전 00:00",
  "open_rule_detail": "공식 안내에 적힌 보충 설명",
  "age_group": "5세~9세 주 대상",
  "fee": "무료",
  "official_url": "https://공식-예약-페이지",
  "open_rule_source": "https://규칙이-적힌-공식-페이지",
  "deadline": null,
  "statusLabel": "예약 오픈 규칙",
  "url": "https://공식-예약-페이지",
  "linkType": "official",
  "sourceName": "공식 누리집",
  "listedAt": "2026-12-22",
  "checkedAt": "2026-12-22"
}
```

2. `config.js`의 `asOfDate`를 오늘 날짜(`2026-12-22` 등)로 바꿉니다.
3. 빌드하고 다시 배포:
   ```bash
   python3 tools/build.py
   ```
   → `index.html`(JS 꺼진 크롤러용 기본 목록 포함), `data/items.js`, `llms.txt`, `sitemap.xml`이 자동으로 갱신돼요.

**꼭 지킬 규칙**
- `id`는 겹치면 안 됩니다. (영문 소문자·하이픈 권장)
- `category` 값: `체험단` / `예약 오픈` / `지원금·청약` / `핫딜` / `아이랑 나들이` 중 하나
- `region` 값: `전국` 또는 `서울, 부산, 대구, 인천, 광주, 대전, 울산, 세종, 경기, 강원, 충북, 충남, 전북, 전남, 경북, 경남, 제주` 중 하나
- `url`은 **실제로 열리는 원문 주소**만. 마감일이 지난 공고는 지우거나 `deadline`을 그대로 두세요(자동으로 “마감” 표시).
- `linkType`이 `affiliate`(쿠팡 파트너스)면 `disclosure` 문구를 꼭 넣어요.

### 5-2. 자동 수집으로 늘리기 — 꼭 지킬 주의사항 ⚠️
자동으로 긁어오는 스크립트를 붙일 때는 아래를 꼭 지켜 주세요. 안 지키면 사이트가 차단되거나 법적 문제가 생길 수 있어요.

1. **공개 페이지만, 로그인·우회 없이** — 로그인이 필요한 공고(레뷰 등)는 제목·기간·공개 정리 링크만 쓰고, 로그인 후 내용을 긁지 않습니다.
2. **상대 서버에 부담 주지 않기** — 하루 1~2회, 요청 사이 2~5초 간격, 동시 요청 1개. 새벽 시간대 권장.
3. **robots.txt·이용약관 먼저 확인** — 크롤링을 금지한 사이트는 수집하지 않습니다.
4. **원문 복제 금지** — 제목+한 줄 요약+원문 링크만 저장. 본문·이미지를 그대로 옮기지 않습니다. (저작권·AdSense 정책)
5. **공식 API 우선** —
   - 청약 공고: 청약홈/공공데이터포털(한국부동산원 청약홈 API), LH 청약플러스 공개 공고
   - 지원금: 정부24·보조금24·복지로·각 부처 보도자료(대한민국 정책브리핑)
   - 박물관·과학관 예약: 각 기관 공식 누리집 공지(규칙이 바뀌는 경우가 많아 **주 1회 수동 확인 권장**)
6. **수치·날짜는 수집 시점 표기** — 경쟁률·가격은 변동되니 “수집 시점 기준”을 남기고 `checkedAt`을 업데이트.
7. **규모 제한** — 한 번에 수백 건을 긁지 말고, 신규·마감 임박 항목만 갱신.
8. **사람이 최종 확인** — 자동 수집 결과는 `data/items.json`에 바로 덮어쓰지 말고 임시 파일 → 확인 → 반영.

> 지금 구조는 `data/items.json` 하나만 바꾸면 화면·`llms.txt`·구조화 데이터·사이트맵이 전부 따라오게 되어 있어서, 나중에 수집 스크립트(예: GitHub Actions가 하루 1번 `python3 tools/build.py` 실행)를 붙이기 쉬워요.

---

## 6. Google AdSense 신청 체크리스트

### 승인 전에 준비되어 있어야 하는 것 (이 사이트는 이미 포함)
- [x] **소개 페이지** — `about.html` (운영 주체·운영 원칙·정보 출처)
- [x] **개인정보처리방침** — `privacy.html` (쿠키·광고·제3자 링크·문의처 포함)
- [x] **제보·문의 연락처** — 헤더/푸터 모달 + `about.html#contact` + 이메일
- [x] **면책·출처 안내** — “원문은 해당 플랫폼에 있으며 요약과 원문 링크만 제공”
- [x] **충분한 텍스트 콘텐츠** — 공고 47건(요약·혜택·일정) + 카테고리 안내 + FAQ 5개
- [x] **독자적 요약** — 원문 복사 없이 직접 요약
- [x] **모바일 화면** — 모바일 퍼스트 반응형
- [x] **robots.txt / sitemap.xml / 구조화 데이터**

### 승인 전에 지윤 님이 할 일
1. `config.js`의 `contactEmail`을 공개용 메일로 정하고, 그 메일함을 확인할 수 있게 해 두기
2. 도메인(또는 pages.dev 주소)에 사이트를 먼저 배포하고, **1~4주 정도 공고를 꾸준히 추가**하며 운영 (AdSense는 “가치가 낮은 콘텐츠” 사이트를 거절하는 경우가 많아요. 공고 50건 이상 + 매일 갱신 흔적을 권장)
3. 핫딜의 쿠팡 파트너스 링크에는 대가성 문구가 이미 붙어 있어요. 임의로 지우지 마세요.
4. 아래 주소에서 신청: https://www.adsense.google.com → **사이트** → 사이트 URL 입력 → 소유권 확인
   - 확인 방법 1: `<head>`에 AdSense 코드 넣기 → `config.js`의 `ads.client`에 `ca-pub-...`를 넣고 `ads.enabled: true`로 바꾼 뒤 `python3 tools/build.py` 실행 → 다시 배포 (빌드가 `<head>`에 스크립트를 자동으로 넣어 줘요)
   - 확인 방법 2: `ads.txt` 파일 — 승인 후 Google이 준 `pub-` 번호로 `ads.txt`를 사이트 루트에 추가:
     ```
     google.com, pub-XXXXXXXXXXXXXXXX, DIRECT, f08c47fec0942fa0
     ```
5. 승인되면 `config.js`에서 광고 슬롯을 채웁니다:
   ```json
   "ads": { "enabled": true, "showPlaceholders": false, "client": "ca-pub-XXXXXXXXXXXX",
            "slots": { "top": "1111111111", "mid": "2222222222", "bottom": "3333333333" } }
   ```
   → `python3 tools/build.py` → 재배포. (광고 미리보기만 보고 싶으면 `showPlaceholders: true`)
6. **광고 위치**: 상단(`#ad-top`), 목록 중간(카드 8번째 뒤 `#ad-mid`), 하단(`#ad-bottom`) — 과하지 않게 3개만 준비해 두었어요. 정책 위반(클릭 유도, 오클릭 유도 배치)은 금지!

### 자주 하는 거절 사유 체크
- 콘텐츠가 너무 적거나 원문 복붙으로 보이는 경우 → 공고를 더 모으고 **요약을 직접** 쓰기
- 연락처·소개·개인정보처리방침이 없는 경우 → 이미 있음. 다만 메일이 실제로 답장 가능해야 해요
- 사이트 접속 불가·도메인 불일치 → 배포된 주소와 `baseUrl`이 같은지 확인
- 저작권 이미지 사용 → 이 사이트는 **공고 이미지를 복사해 쓰지 않습니다** (필요하면 직접 만든 이미지만)

---

## 7. 검색 · AI 노출 점검

| 할 일 | 어디서 |
| --- | --- |
| 사이트맵 제출 | 네이버 서치어드바이저, Google Search Console → `https://내주소/sitemap.xml` |
| robots.txt 확인 | `https://내주소/robots.txt` (검색·AI 봇 허용 + sitemap 경로) |
| AI용 요약 확인 | `https://내주소/llms.txt` (예약 오픈 캘린더 표 포함) |
| 구조화 데이터 점검 | https://validator.schema.org/ 에 홈페이지 URL 입력 → WebSite / ItemList / FAQPage 확인 |
| 페이지 속도 | https://pagespeed.web.dev/ (이미지 거의 없음 + 정적 파일이라 빠름) |

**AI 검색 노출 팁**
- “○○ 박물관 예약 언제 열어?” 같은 질문에 답이 되도록, 예약 오픈 항목은 `open_rule`·`age_group`·`fee`·`official_url`을 **공식 확인값으로만** 채우고 `checkedAt`을 꾸준히 갱신하세요.
- 같은 규칙이 `data/items.json` · `llms.txt` · JSON-LD · 화면 표에 **똑같이** 들어 있어야 AI가 믿고 인용합니다. → 그래서 꼭 `tools/build.py`로 빌드하세요.

---

## 8. 문제 해결

- **글꼴이 예쁘게 안 보여요**: Noto Sans KR을 Google Fonts에서 불러옵니다. 인터넷이 되면 자동 적용, 안 되면 기기 기본 글꼴로 보입니다.
- **빌드가 에러를 내요**: 메시지에 적힌 `id`·필드명을 확인하세요. (중복 id, 필수 필드 누락, category/region 오타를 잡아 줍니다)
- **GitHub Pages에서 하위 경로가 깨져요**: `python3 tools/build.py --base https://아이디.github.io/저장소이름` 으로 빌드했는지 확인.
- **수정했는데 사이트가 그대로**: Cloudflare Pages/브라우저 캐시. 재배포 후 새로고침(또는 시크릿 창).
- **index.html이 커요**: 공고 카드가 HTML에 미리 들어가 있어서 그래요(JS 꺼진 AI 크롤러도 읽을 수 있게). 100건 넘으면 2페이지 분할을 고려하세요.

---

### 파일 한눈에 보기

```
moa-site/
├── index.html          ← 홈 (검색·17개 시도 필터·카테고리·정렬·카드/표 보기, JS 꺼진 크롤러용 기본 목록 포함)
├── about.html          ← 소개·운영 원칙·제보·문의
├── privacy.html        ← 개인정보처리방침 (AdSense 필수)
├── styles.css          ← 디자인 (화이트+딥네이비+민트, 다크모드)
├── config.js           ← 사이트 이름·baseUrl·문의 메일·애드센스 설정
├── app.js              ← 필터/검색/정렬/D-day/모달/테마 로직
├── data/items.json     ← 공고 데이터 (여기만 고치면 됨)
├── data/items.js       ← items.json 복제본 (파일로 바로 열 때용 · 자동 생성)
├── assets/og-cover.png ← 카톡·SNS 공유 썸네일 (1200×630)
├── favicon.svg
├── llms.txt            ← AI 크롤러용 구조화 요약 (예약 오픈 캘린더 포함)
├── robots.txt          ← 검색·AI 봇 허용 + sitemap
├── sitemap.xml
├── tools/
│   ├── build.py        ← 수정 후 꼭 실행! (index/about/privacy/items.js/llms/robots/sitemap 재생성)
│   ├── make_og.py      ← 공유 썸네일 다시 만들기 (선택)
│   └── *.template.html
└── DEPLOY_GUIDE.md     ← 이 문서
```
