# 템플릿 필드 설명

## capture.md (캡처 노트)

| 필드 | 값 | 누가 채우나 |
|---|---|---|
| `id` | `YYYYMMDD-HHMMSS` | 툴 |
| `game` | 리뷰 노트 링크 `[[게임명]]` | 툴 |
| `session` | 세션 날짜 | 툴 |
| `section` | `미분류` · `훅` · `핵심 재미` · `차별점` · `장점` · `아쉬운 점` | Claude / 사람 |
| `section_by` | `none`(미분류) · `manual`(오버레이 Alt+1~5) · `claude` · `user`(보드 뷰에서 옮김) | 툴 / Claude |
| `star` | ★ 배울점 여부 | 사람 (Ctrl+B) |
| `area` | `UI/UX` · `시스템/경제/BM` · `레벨/전투/조작감` · `아트/사운드` | Claude |
| `status` | `inbox`(분류 전) · `sorted`(리뷰 노트에 반영됨) | 툴 / Claude |
| `media` | `screenshot` · `clip` · `recording` | 툴 |
| `marks` | `[{n: 1, x: 0.512, y: 0.334}]` (0~1 정규화 좌표) | 툴 |
| `game_resolution` / `output_resolution` | `1920x1080` | 툴 |
| `exe_path` | 게임 실행 파일 경로 (스팀 앱 ID 확인용). 폰 화면으로 캡처한 안드로이드 게임은 `android:<패키지>` | 툴 |

본문 = 마크를 새긴 이미지 + 코멘트 (그대로 둠).

플레이 후 리뷰에서 나온 블록(`review`가 있는 캡처 노트)은 다음 필드가 더 있습니다. `media`는 그림이 있으면 `web`, 글만 있으면 `note`.

| 필드 | 값 | 누가 채우나 |
|---|---|---|
| `review` | 근거가 된 리뷰 원문 id (`reviews/<id>.md`) | 툴 |
| `quote` | 원문에서 그대로 옮긴 구절 | Claude |
| `source_kind` | `store` · `trailer` · `youtube` · `web` · `capture` | 툴 |
| `source_label` | 그림 출처 표시 (예: `트레일러 장면 0:42`) | 툴 |
| `source_url` | 그림 원본 주소 | 툴 |
| `source_cand` | 그림 후보 id (`media/cands/cands.json`) | 툴 |
| `image_by` | `claude`(Claude가 고름) · `user`(위키에서 바꿈, 다시 정리해도 유지) | 툴 |

## reviews/*.md (플레이 후 리뷰 원문)

`Games/<게임>/reviews/<YYYYmmdd-HHMMSS>.md`. frontmatter: `type: review`, `id`, `game`, `play_status`(플레이 중·완료·중단), `score`, `sources`(그림 출처), `state`(`draft` 임시 저장 · `pending` 정리 대기 · `organized` 정리됨), `created`, `updated`. 본문 = 사람이 쓴 글 그대로. Claude가 나눈 결과는 옆의 `<id>.plan.json`에 남습니다.

그림 후보는 `Games/<게임>/media/cands/` (`cNN.jpg` + `cands.json`, 후보 모음 이미지 `sheets/`).

## game-review.md (리뷰 노트)

- `<!-- auto:… -->` … `<!-- /auto:… -->` 사이만 자동으로 수정됩니다.
- 훅/핵심 재미/차별점/장점/아쉬운 점 블록과 점수 줄은 **캡처 노트로부터 다시 만들어집니다** (`python tools/review_sync.py`). 분류를 고치려면 캡처 노트의 `section`을 바꾸거나 위키 보드 뷰에서 카드를 끌어 옮기세요.
- **요약 평가**와 마커 밖의 내용은 직접 쓰는 영역입니다.
- 같은 내용이 `vault/_wiki/`에 게임 도서관 위키(HTML)로도 만들어집니다.
- 항목별 캡처 줄 형식:

```markdown
- ![[20261203-213045-marked.png|240]] 코멘트 첫 줄 ★ · `UI/UX` · [[20261203-213045|원본]]
```
