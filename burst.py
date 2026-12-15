#!/usr/bin/env python3
"""
악플 봇(modbot.yml)을 일정 기간 자주 돌리려고, 정해진 시각마다 modbot.yml 에 workflow_dispatch 를 보낸다.
modbot-burst.yml 에서 쓴다. GitHub job 하나는 최대 6시간이라 시간 구간을 나눠 여러 job 이 이어서 맡는다.

사용 예:
  python burst.py --start <시작 epoch 초> --window 0:300 --plan "30:360,60:1440"

- --plan "30:360,60:1440": 시작부터 360분 동안 30분마다, 이어서 1440분 동안 60분마다 (시작 시각 기준 분)
- --window A:B: 이 job 이 맡을 구간 (시작 후 A분 이상 B분 미만의 실행 시각만)
- 예정 시각보다 LATE_SKIP_MIN 분 넘게 늦었으면 그 회차는 건너뛴다 (job 이 늦게 시작했을 때 한꺼번에 몰아 보내지 않게)
- --dry-run: 기다리거나 보내지 않고 일정만 출력
"""

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
LATE_SKIP_MIN = 10
DISPATCH_TRIES = 3


def offsets(plan: str) -> list[int]:
    """'30:360,60:1440' → [0, 30, ..., 330, 360, 420, ..., 1740] (분)"""
    out, t = [], 0
    for part in plan.split(","):
        every, dur = (int(x) for x in part.strip().split(":"))
        if every <= 0 or dur <= 0:
            raise SystemExit(f"--plan 의 간격·기간은 0보다 커야 함: {part}")
        end = t + dur
        while t < end:
            out.append(t)
            t += every
        t = end
    return out


def kst(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, KST).strftime("%m-%d %H:%M KST")


def dispatch(repo: str, workflow: str, ref: str, token: str, inputs: dict | None = None) -> bool:
    body = {"ref": ref}
    if inputs:
        body["inputs"] = inputs
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"},
    )
    for i in range(1, DISPATCH_TRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                print(f"    실행 요청 보냄 (HTTP {resp.status})", flush=True)
                return True
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"    실행 요청 실패 {i}/{DISPATCH_TRIES}: {e}", flush=True)
            if i < DISPATCH_TRIES:
                time.sleep(20 * i)
    print("    ⚠ 이번 회차는 실행 요청을 보내지 못함 — 다음 회차로 넘어감", flush=True)
    return False


def main():
    p = argparse.ArgumentParser(description="악플 봇 집중 실행 스케줄러")
    p.add_argument("--start", type=int, required=True, help="시작 시각 (epoch 초)")
    p.add_argument("--window", required=True, help="이 job 이 맡을 구간 A:B (분)")
    p.add_argument("--plan", required=True, help="간격(분):기간(분), 쉼표로 이어 붙임")
    p.add_argument("--workflow", default="modbot.yml")
    p.add_argument("--ref", default="main")
    p.add_argument("--limit", type=int, default=0, help="모든 실행 시각이 이 분 안에 있어야 함 (job 구간 합계)")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    a, b = (int(x) for x in args.window.split(":"))
    all_offsets = offsets(args.plan)
    if args.limit and all_offsets[-1] >= args.limit:
        raise SystemExit(f"계획이 너무 김: 마지막 실행이 +{all_offsets[-1]}분인데 job 구간은 {args.limit}분까지만 있음")
    mine = [m for m in all_offsets if a <= m < b]
    print(f"전체 {len(all_offsets)}회 ({kst(args.start)} ~ {kst(args.start + all_offsets[-1] * 60)}), "
          f"이 구간({a}~{b}분) {len(mine)}회", flush=True)
    for m in mine:
        print(f"  예정: +{m}분 = {kst(args.start + m * 60)}", flush=True)
    if args.dry_run:
        return

    repo = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GITHUB_TOKEN"]
    for m in mine:
        target = args.start + m * 60
        now = time.time()
        if now > target + LATE_SKIP_MIN * 60:
            print(f"[+{m}분 {kst(target)}] {int((now - target) / 60)}분 늦어서 건너뜀", flush=True)
            continue
        if target > now:
            time.sleep(target - now)
        print(f"[+{m}분 {kst(target)}] 악플 봇 실행", flush=True)
        dispatch(repo, args.workflow, args.ref, token)


if __name__ == "__main__":
    main()
