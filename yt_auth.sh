#!/usr/bin/env bash
# 채널 로그인 정보를 token.json 으로 준비한다. 워크플로 단계에서 씀.
#   사용: MAIN_TOKEN_JSON='<메인 채널 Secret>' bash yt_auth.sh <main|extra>
#   GITHUB_OUTPUT 에 ready=true/false 를 남긴다.
# - main : 메인 채널 Secret(GOOGLE_TOKEN_JSON) 그대로
# - extra: tokens 브랜치의 암호화된 쇼츠 채널(급진적 과부하 쇼츠) 로그인 정보를 메인 Secret 으로 풀어서 (extra-login.yml 로 로그인해 둬야 함)
set -e
ch="${1:-main}"
out="${GITHUB_OUTPUT:-/dev/null}"
if [ -z "$MAIN_TOKEN_JSON" ]; then echo "MAIN_TOKEN_JSON 이 비어 있음"; exit 1; fi
case "$ch" in
  main)
    printf '%s' "$MAIN_TOKEN_JSON" > token.json
    echo "ready=true" >> "$out"
    ;;
  extra)
    printf '%s' "$MAIN_TOKEN_JSON" > main_token.json
    if git fetch -q --depth 1 origin tokens 2>/dev/null && git show FETCH_HEAD:extra.enc > extra.enc 2>/dev/null; then
      python channel_token.py decrypt --main-token main_token.json --in extra.enc --out token.json
      echo "ready=true" >> "$out"
    else
      echo "::warning::쇼츠 채널(extra) 로그인 정보가 아직 없음 — extra-login.yml 로 먼저 로그인해야 함"
      echo "ready=false" >> "$out"
    fi
    rm -f main_token.json extra.enc
    ;;
  *)
    echo "알 수 없는 채널: $ch (main 또는 extra)"; exit 1 ;;
esac
