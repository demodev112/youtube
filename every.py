#!/usr/bin/env python3
"""
악플 봇(modbot.yml)을 정해진 간격으로 계속 돌린다. modbot-every.yml 에서 쓴다.

한 번 실행 = 한 회차:
  예정 시각(--next-at)까지 기다림 → modbot.yml 실행 요청 → 다음 회차(예정 시각 + 간격)로 modbot-every.yml 자신을 실행 요청
이렇게 자기 자신을 이어서 부르므로 따로 끄지 않는 한 계속 돈다.

- --next-at 이 비었으면(처음 시작 · 안전망 cron) 지금 바로 돌린다
- 예정 시각보다 LATE_SKIP_MIN 분 넘게 늦게 시작했으면 지금 돌리고, 다음 회차는 지금 + 간격으로 다시 잡는다
- 다음 회차 실행 요청이 끝내 실패하면 오류로 끝낸다(Actions 에 빨간 표시). modbot-every.yml 의 안전망 cron 이 다시 시작한다
- 멈추려면: Actions → "악플 봇 정기 실행" 워크플로를 Disable (진행 중인 실행은 Cancel)
"""

import argparse
import os
import time

from burst import LATE_SKIP_MIN, dispatch, kst

MIN_INTERVAL, MAX_INTERVAL = 30, 290  # GitHub job 하나는 최대 6시간 — 한 회차가 그 안에 끝나야 함


def main():
    p = argparse.ArgumentParser(description="악플 봇을 정해진 간격으로 계속 돌리기")
    p.add_argument("--interval", type=int, default=180, help="간격(분)")
    p.add_argument("--next-at", default="", help="이번 회차 예정 시각 (epoch 초). 비우면 지금")
    p.add_argument("--workflow", default="modbot.yml")
    p.add_argument("--channels", default="main", help="돌릴 채널, 쉼표로 구분 (main, extra)")
    p.add_argument("--self-workflow", default="modbot-every.yml")
    p.add_argument("--ref", default="main")
    args = p.parse_args()
    if not MIN_INTERVAL <= args.interval <= MAX_INTERVAL:
        raise SystemExit(f"간격은 {MIN_INTERVAL}~{MAX_INTERVAL}분이어야 함: {args.interval}")

    repo = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GITHUB_TOKEN"]
    now = time.time()
    target = float(args.next_at) if args.next_at.strip() else now
    if target > now:
        print(f"이번 회차 {kst(target)} 까지 {int((target - now) / 60)}분 기다림", flush=True)
        time.sleep(target - now)
    elif now - target > LATE_SKIP_MIN * 60:
        print(f"예정({kst(target)})보다 {int((now - target) / 60)}분 늦게 시작 → 지금 돌리고 다음 회차를 다시 잡음", flush=True)
        target = now

    channels = [c.strip() for c in args.channels.split(",") if c.strip()]
    for ch in channels:
        print(f"[{kst(time.time())}] 악플 봇 실행 ({ch})", flush=True)
        dispatch(repo, args.workflow, args.ref, token, {"channel": ch})

    nxt = target + args.interval * 60
    if nxt < time.time() + 60:
        nxt = time.time() + args.interval * 60
    print(f"다음 회차: {kst(nxt)} ({args.interval}분 간격)", flush=True)
    ok = dispatch(repo, args.self_workflow, args.ref, token,
                  {"interval_min": str(args.interval), "next_at": str(int(nxt)), "channels": ",".join(channels)})
    if not ok:
        raise SystemExit("다음 회차 실행 요청 실패 — 안전망 cron 이 다시 시작함")


if __name__ == "__main__":
    main()
