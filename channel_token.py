#!/usr/bin/env python3
"""
다른 채널(급진적 과부하 쇼츠 — 코드 안에서는 extra 라고 부름)의 구글 로그인 정보를 아이패드 · 폰만으로 받아서 암호화해 저장한다.
extra-login.yml 에서 쓴다. 메인 채널 로그인(token.json)의 앱 정보(client_id · client_secret)를 그대로 쓴다.

순서:
  1) start  — 로그인 링크를 출력한다 (client_id 는 공개돼도 되는 값)
  2) 운영자가 링크를 열어 로그인 → 채널 선택에서 쇼츠 채널 → 허용
     → 마지막에 "연결할 수 없음" 페이지가 뜨면 주소창 주소 전체를 복사
  3) finish — 그 주소를 받아 로그인 코드를 로그인 정보로 바꾸고, 어느 채널인지 확인한 뒤 암호화해 저장
  decrypt  — 봇이 실행할 때 암호화된 로그인 정보를 token 파일로 푼다

암호화 열쇠는 메인 로그인 정보(GitHub Secret GOOGLE_TOKEN_JSON)의 client_secret · refresh_token 에서 만든다.
그래서 암호문은 공개 저장소에 있어도 Secret 없이는 풀 수 없다.
메인 채널 로그인을 새로 받으면(refresh_token 이 바뀌면) 열쇠가 바뀌므로 쇼츠 채널 로그인도 다시 받아야 한다.
"""

import argparse
import base64
import hashlib
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet

SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
REDIRECT_URI = "http://127.0.0.1:8080"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def load_main(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        main = json.load(f)
    for k in ("client_id", "client_secret", "refresh_token"):
        if not main.get(k):
            raise SystemExit(f"메인 로그인 정보에 {k} 가 없음")
    return main


def fernet_for(main: dict) -> Fernet:
    seed = f"{main['client_secret']}|{main['refresh_token']}|channel-token-v1".encode()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(seed).digest()))


def auth_link(client_id: str) -> str:
    q = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent select_account",  # 채널(브랜드 계정) 선택 화면과 refresh_token 을 꼭 받기 위해
        "include_granted_scopes": "true",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(q)}"


def code_from(redirected: str) -> str:
    s = redirected.strip()
    if s.startswith("4/"):  # 코드만 붙여 넣은 경우
        return s
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(s).query)
    if "error" in q:
        raise SystemExit(f"구글이 오류를 돌려줌: {q['error'][0]} — 로그인·허용을 끝까지 했는지 확인하고 start 부터 다시")
    if "code" not in q:
        raise SystemExit("주소에 code= 가 없음 — '연결할 수 없음' 페이지의 주소창 주소 전체를 붙여 넣어야 함")
    return q["code"][0]


def post_form(url: str, data: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(body)
            msg = f"{err.get('error')}: {err.get('error_description', '')}"
        except ValueError:
            msg = body[:200]
        raise SystemExit(f"로그인 코드 교환 실패 ({e.code}) — {msg}. 코드는 몇 분 안에 한 번만 쓸 수 있음: start 부터 다시")


def channel_of(access_token: str) -> tuple[str, str]:
    req = urllib.request.Request("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                                 headers={"Authorization": f"Bearer {access_token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        items = json.loads(resp.read()).get("items", [])
    if not items:
        raise SystemExit("이 로그인에 연결된 YouTube 채널이 없음 — 채널 선택 화면에서 채널을 골라야 함")
    return items[0]["id"], items[0]["snippet"]["title"]


def main():
    p = argparse.ArgumentParser(description="다른 채널 로그인 받기 · 암호화 저장 · 풀기")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--main-token", required=True)
    f = sub.add_parser("finish")
    f.add_argument("--main-token", required=True)
    f.add_argument("--url", required=True, help="'연결할 수 없음' 페이지의 주소창 주소 전체")
    f.add_argument("--not-channel", default="", help="이 채널 ID 면 거부 (메인 채널을 잘못 고른 경우)")
    f.add_argument("--expect-title", default="", help="채널 이름에 이 문구가 없으면 거부")
    f.add_argument("--only-channel", default="", help="이 채널 ID 가 아니면 거부 (이름은 바뀔 수 있어서 ID 로 확인)")
    f.add_argument("--out", required=True)
    d = sub.add_parser("decrypt")
    d.add_argument("--main-token", required=True)
    d.add_argument("--in", dest="src", required=True)
    d.add_argument("--out", required=True)
    args = p.parse_args()

    mainj = load_main(args.main_token)
    if args.cmd == "start":
        print("아래 링크를 Safari 로 여세요 (10분 안에 마무리까지 하는 게 좋음):")
        print(auth_link(mainj["client_id"]))
        return

    if args.cmd == "decrypt":
        with open(args.src, "rb") as fh:
            data = fernet_for(mainj).decrypt(fh.read())
        with open(args.out, "wb") as fh:
            fh.write(data)
        tok = json.loads(data)
        print(f"로그인 정보 풀기 완료 (채널: {tok.get('_channel_title', '?')})")
        return

    code = code_from(args.url)
    resp = post_form(TOKEN_URL, {"code": code, "client_id": mainj["client_id"], "client_secret": mainj["client_secret"],
                                 "redirect_uri": REDIRECT_URI, "grant_type": "authorization_code"})
    if not resp.get("refresh_token"):
        raise SystemExit("refresh_token 을 받지 못함 — start 부터 다시 (동의 화면에서 '허용'까지 눌러야 함)")
    cid, title = channel_of(resp["access_token"])
    print(f"로그인한 채널: {title} ({cid})")
    if args.not_channel and cid == args.not_channel:
        raise SystemExit("메인 채널로 로그인됨 — 채널 선택 화면에서 쇼츠 채널을 골라 처음부터 다시")
    if args.only_channel and cid != args.only_channel:
        raise SystemExit(f"정해 둔 채널({args.only_channel})이 아님 — 채널 선택 화면에서 맞는 채널을 골라 처음부터 다시")
    if args.expect_title and args.expect_title not in title:
        raise SystemExit(f"채널 이름에 '{args.expect_title}' 가 없음 — 다른 채널로 로그인된 것 같음. start 부터 다시")
    expiry = datetime.now(timezone.utc) + timedelta(seconds=int(resp.get("expires_in", 3600)))
    tok = {
        "token": resp["access_token"],
        "refresh_token": resp["refresh_token"],
        "token_uri": TOKEN_URL,
        "client_id": mainj["client_id"],
        "client_secret": mainj["client_secret"],
        "scopes": [SCOPE],
        "universe_domain": "googleapis.com",
        "account": "",
        "expiry": expiry.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "_channel_id": cid,
        "_channel_title": title,
    }
    with open(args.out, "wb") as fh:
        fh.write(fernet_for(mainj).encrypt(json.dumps(tok).encode()))
    print(f"암호화해서 저장: {args.out}")


if __name__ == "__main__":
    sys.exit(main())
