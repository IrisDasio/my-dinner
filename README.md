# my-dinner

Cloudflare Workers AI가 매일 저녁 메뉴를 추천하고 음식 이미지를 생성한 뒤, GitHub Issue로 발행하는 자동화 프로젝트입니다.

## 동작 방식

1. GitHub Actions가 매일 오전 9시(한국 시간)에 실행됩니다.
2. Cloudflare Workers AI의 GLM-4.7-Flash가 한국어 저녁 메뉴와 레시피를 작성합니다. 이 작업에서는 모델의 기본 추론(thinking)을 비활성화해 출력 토큰이 내부 추론에 소진되지 않도록 합니다.
3. FLUX.1 schnell이 추천 메뉴를 바탕으로 음식 이미지를 생성합니다.
4. 이미지를 `assets/daily/YYYY-MM-DD.jpg`에 커밋합니다.
5. 해당 이미지와 추천 내용을 포함한 GitHub Issue를 생성합니다. 같은 날짜에 다시 실행하면 기존 Issue를 갱신합니다.

수동 실행은 **Actions → Daily Dinner Recommendation → Run workflow**에서 할 수 있습니다. 선택적으로 메뉴 취향이나 조건을 입력할 수 있습니다.

## 사용 모델

| 목적 | 모델 |
| --- | --- |
| 메뉴 추천 | `@cf/zai-org/glm-4.7-flash` (thinking 비활성화, `max_completion_tokens=1200`) |
| 이미지 생성 | `@cf/black-forest-labs/flux-1-schnell` |

Workers AI Free 플랜은 하루 10,000 Neurons를 제공합니다. 텍스트 및 이미지 모델 호출은 같은 일일 할당량을 사용하며, 초과 시 요청이 실패할 수 있습니다.

## GitHub 설정

Repository **Settings → Secrets and variables → Actions → New repository secret**에서 다음 Secrets를 등록하세요.

| 이름 | 값 |
| --- | --- |
| `CF_ACCOUNT_ID` | Cloudflare Account ID |
| `CF_API_KEY` | Workers AI 실행 권한이 있는 Cloudflare API Token |

Cloudflare API Token에는 해당 계정의 **Workers AI - Read** 권한을 부여하세요. API 호출에 필요한 최소 권한으로 구성하고, Global API Key 대신 API Token을 사용하는 것을 권장합니다.

GitHub Actions의 기본 `GITHUB_TOKEN`은 별도 Secret 등록 없이 사용합니다. Workflow의 `permissions`에서 `contents: write`, `issues: write`를 허용합니다. 조직 정책 또는 저장소 설정에서 Actions의 읽기 전용 권한이 강제되어 있다면 **Settings → Actions → General → Workflow permissions**에서 쓰기 권한을 허용하세요.

## 실행 시간 변경

현재 스케줄은 UTC 00:00, 한국 시간 오전 9시입니다. `.github/workflows/daily-menu.yml`의 cron을 수정하면 됩니다.

## 로컬 실행

Python 3.11 이상에서 실행할 수 있습니다.

```bash
export CF_ACCOUNT_ID="your-account-id"
export CF_API_KEY="your-api-token"
python scripts/generate_menu.py
```

이미지와 추천 결과는 각각 `assets/daily/`, `output/`에 생성됩니다. GitHub Issue 발행은 Actions 환경에서 수행하도록 설계되어 있습니다.
