#!/usr/bin/env python3
"""Generate a Korean dinner recommendation and an illustration with Cloudflare Workers AI."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "output"
IMAGE_DIR = ROOT / "assets" / "daily"
TEXT_MODEL = "@cf/zai-org/glm-4.7-flash"
IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
SEOUL = ZoneInfo("Asia/Seoul")


def api_post(url: str, token: str, payload: dict) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "my-dinner-github-action",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=180) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Cloudflare API returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not reach Cloudflare API: {exc}") from exc

    if not result.get("success", False):
        raise RuntimeError(f"Cloudflare API error: {result.get('errors', result)}")
    return result.get("result", {})


def call_workers_ai(account_id: str, api_key: str, model: str, payload: dict) -> dict:
    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}"
        f"/ai/run/{model}"
    )
    return api_post(url, api_key, payload)


def extract_text(result: dict) -> str:
    """Normalize the response shapes returned by Workers AI text models."""
    response = result.get("response")
    if isinstance(response, str) and response.strip():
        return response.strip()

    choices = result.get("choices", [])
    if isinstance(choices, list) and choices:
        choice = choices[0] if isinstance(choices[0], dict) else {}
        text = choice.get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()

        message = choice.get("message", {})
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()

    return ""


def is_valid_recommendation(text: str) -> bool:
    """Reject empty or obviously corrupted/repetitive model output."""
    if not text or len(text) < 100:
        return False
    if not any("\uac00" <= char <= "\ud7a3" for char in text):
        return False
    # The previous model incident returned long runs of meaningless parenthetical tokens.
    if re.search(r"(?:\([^)]{1,24}\)\s*){8,}", text):
        return False
    words = re.findall(r"[가-힣A-Za-z0-9]{2,}", text)
    if len(words) >= 20 and len(set(words)) / len(words) < 0.25:
        return False
    return True


def generate_text_recommendation(
    account_id: str, api_key: str, prompt: str
) -> str:
    messages = [
        {
            "role": "system",
            "content": (
                "당신은 한국어로 답변하는 실용적인 저녁 메뉴 큐레이터입니다. "
                "요청한 형식에 맞춰 자연스럽고 일관된 Markdown을 작성하세요."
            ),
        },
        {"role": "user", "content": prompt},
    ]

    for attempt in range(2):
        text_result = call_workers_ai(
            account_id,
            api_key,
            TEXT_MODEL,
            {
                "messages": messages,
                # GLM-4.7-Flash enables reasoning by default. Disable it so the
                # completion budget is spent on the user-facing recommendation.
                "chat_template_kwargs": {"enable_thinking": False},
                "max_completion_tokens": 1200,
                "temperature": 0.5 if attempt == 0 else 0.3,
            },
        )
        recommendation = extract_text(text_result)
        if is_valid_recommendation(recommendation):
            return recommendation

        choices = text_result.get("choices", [])
        first_choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        usage = text_result.get("usage", {})
        print(
            "Text model returned unusable final content "
            f"(attempt {attempt + 1}/2, "
            f"finish_reason={first_choice.get('finish_reason', 'unknown')}, "
            f"completion_tokens={usage.get('completion_tokens', 'unknown')}); "
            "retrying once with a lower temperature.",
            file=sys.stderr,
        )

    # Never include the raw model response here: reasoning fields must not be
    # copied into Actions logs or published as the recommendation.
    choices = text_result.get("choices", [])
    first_choice = choices[0] if choices and isinstance(choices[0], dict) else {}
    usage = text_result.get("usage", {})
    raise RuntimeError(
        "Text model returned no valid final recommendation after 2 attempts "
        f"(finish_reason={first_choice.get('finish_reason', 'unknown')}, "
        f"completion_tokens={usage.get('completion_tokens', 'unknown')}, "
        f"response_keys={','.join(sorted(text_result.keys()))})."
    )


def generate() -> None:
    account_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    api_key = os.environ.get("CF_API_KEY", "").strip()
    if not account_id or not api_key:
        raise RuntimeError(
            "CF_ACCOUNT_ID and CF_API_KEY must be configured as GitHub Actions secrets."
        )

    today = datetime.now(SEOUL)
    date_text = today.strftime("%Y-%m-%d")
    weekday = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"][today.weekday()]
    preference = os.environ.get("MENU_PREFERENCE", "").strip()

    prompt = f"""
당신은 한국 가정식과 외식 메뉴에 능숙한 친절한 푸드 큐레이터입니다.
오늘은 {date_text} ({weekday})입니다.
오늘 저녁에 실제로 먹기 좋은 메뉴 한 가지를 한국어로 추천하세요.
사용자 추가 조건: {preference or "특별한 조건 없음"}

다음 기준을 지키세요.
- 메인 메뉴는 구체적인 음식 이름으로 하나만 선정합니다.
- 재료를 구하기 어렵지 않고 조리 난이도와 예상 소요 시간을 현실적으로 안내합니다.
- 추천 이유, 주요 재료, 간단한 조리 순서, 곁들이기 좋은 반찬/음료를 포함합니다.
- 알레르기나 식단 조건을 임의로 추정하지 않습니다.
- 과장된 건강 효능을 주장하지 않습니다.
- 결과는 읽기 쉬운 한국어 Markdown으로 작성합니다.
- 첫 줄은 메뉴 이름을 포함한 짧은 제목으로 시작합니다.
- 마지막에는 오늘의 한 줄 추천평을 덧붙입니다.
""".strip()

    recommendation = generate_text_recommendation(account_id, api_key, prompt)

    image_prompt = (
        "Photorealistic editorial food photography of a beautifully plated "
        "Korean dinner dish inspired by this menu: "
        + recommendation[:1200]
        + ". Appetizing natural window light, realistic ingredients, "
          "top-down three-quarter composition, clean table setting, "
          "no text, no letters, no watermark, landscape 4:3."
    )
    image_result = call_workers_ai(
        account_id,
        api_key,
        IMAGE_MODEL,
        {"prompt": image_prompt, "steps": 4},
    )
    image_base64 = image_result.get("image")
    if not isinstance(image_base64, str) or not image_base64:
        raise RuntimeError("Image model did not return a base64 image.")

    try:
        image_bytes = base64.b64decode(image_base64, validate=True)
    except ValueError as exc:
        raise RuntimeError("Image model returned invalid base64 data.") from exc

    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    image_path = IMAGE_DIR / f"{date_text}.jpg"
    image_path.write_bytes(image_bytes)

    (OUTPUT_DIR / "recommendation.md").write_text(
        recommendation.strip() + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "date.txt").write_text(date_text, encoding="utf-8")
    print(f"Generated recommendation for {date_text}: {image_path.relative_to(ROOT)}")


def github_request(method: str, url: str, token: str, payload: dict | None = None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "my-dinner-github-action",
        },
        method=method,
    )
    try:
        with urlopen(request, timeout=30) as response:
            content = response.read()
            return json.loads(content.decode("utf-8")) if content else {}
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API returned HTTP {exc.code}: {detail}") from exc


def publish() -> None:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repository or "/" not in repository:
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY are required.")

    date_text = (OUTPUT_DIR / "date.txt").read_text(encoding="utf-8").strip()
    recommendation = (OUTPUT_DIR / "recommendation.md").read_text(encoding="utf-8").strip()
    image_url = (
        f"https://raw.githubusercontent.com/{repository}/"
        f"{os.environ.get('GITHUB_REF_NAME', 'main')}/assets/daily/{date_text}.jpg"
    )
    title = f"🍽️ 오늘의 저녁 메뉴 추천 | {date_text}"
    body = (
        f"![오늘의 추천 메뉴]({image_url})\n\n"
        f"{recommendation}\n\n"
        "---\n"
        "🤖 이 이슈는 GitHub Actions와 Cloudflare Workers AI로 자동 생성되었습니다."
    )

    api_base = f"https://api.github.com/repos/{repository}/issues"
    issues = github_request("GET", api_base + "?state=all&per_page=100", token)
    existing = next(
        (issue for issue in issues if issue.get("title") == title and "pull_request" not in issue),
        None,
    )
    if existing:
        result = github_request(
            "PATCH", f"{api_base}/{existing['number']}", token,
            {"body": body, "state": "open"},
        )
        print(f"Updated existing issue: {result.get('html_url')}")
    else:
        result = github_request(
            "POST", api_base, token,
            {"title": title, "body": body},
        )
        print(f"Created issue: {result.get('html_url')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        publish() if args.publish else generate()
    except Exception as error:
        print(f"::error::{error}", file=sys.stderr)
        raise
