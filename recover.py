#!/usr/bin/env python3
"""
1회성: 숨김(검토 대기) 목록에도, 공개 목록에도 안 나오는 댓글을
봇의 처리 기록(offender_data.json 의 processed)에서 ID 를 찾아 다시 공개하는 스크립트.
(스튜디오에서 삭제 처리된 댓글 등은 목록 조회로는 안 나오고 ID 로만 상태를 바꿀 수 있음)

사용 예:
  python recover.py --anchor UgzncLXS1jmJLf6MIPF4AaABAg --author @dogkingjedog --dry-run
  python recover.py --anchor UgzncLXS1jmJLf6MIPF4AaABAg --author @dogkingjedog

- anchor: 찾는 댓글과 같은 실행에서 처리된 다른 댓글 ID. 처리 기록에서 그 앞뒤 --window 개를 후보로 봄
- --tail N: anchor 대신 처리 기록의 마지막 N개를 후보로 봄 (가장 최근 실행에서 사라진 댓글을 찾을 때)
- 복구에 성공하면 봇의 누적 기록에서 그 작성자의 차단 표시를 지우고 횟수를 1 줄인다 (--keep-record 면 그대로).
  YouTube 의 "채널에서 숨겨진 사용자" 해제는 API 로 할 수 없어 스튜디오에서 직접 해야 한다
- 후보 중 지금 공개 상태도, 검토 대기 상태도 아닌 ID 만 남김 (= 목록에서 사라진 댓글)
- 하나씩 공개로 바꾼 뒤 작성자를 확인. 작성자가 --author 와 다르면 바로 검토 대기로 되돌림
- 작성자가 직접 지운 댓글은 되살릴 수 없음 (API 가 찾지 못함으로 응답)
- ⚠ 공개로 바꾼 댓글을 다시 검토 대기로 되돌리는 것은 YouTube 가 반영하지 않을 수 있다(unhide.py 참고).
  후보가 여럿이면 먼저 --dry-run 으로 확인할 것
"""

import argparse
import time

from googleapiclient.errors import HttpError

from backfill import fetch_by_ids
from modbot import get_authenticated_service, get_my_channel_id, load_data, log, save_data
from unhide import list_threads


def fix_record(data: dict, off: dict, note: str):
    """봇 누적 기록에서 차단 표시를 지우고 횟수를 1 줄인다."""
    before = {k: off.get(k) for k in ("count", "severe_count", "banned")}
    off["count"] = max(0, off.get("count", 0) - 1)
    off["severe_count"] = max(0, off.get("severe_count", 0) - 1)
    off["banned"] = False
    for k in ("banned_at", "ban_reason", "ban_comment"):
        off.pop(k, None)
    off["unbanned_note"] = note
    save_data(data)
    log.info(f"봇 누적 기록 수정 ({off.get('name')}): {before} → { {k: off.get(k) for k in ('count', 'severe_count', 'banned')} }")
    log.info("⚠ YouTube 의 '채널에서 숨겨진 사용자' 해제는 API 로 할 수 없음 — 스튜디오에서 직접 해제해야 함")


def main():
    parser = argparse.ArgumentParser(description="목록에서 사라진 댓글을 처리 기록으로 찾아 복구 (1회성)")
    parser.add_argument("--anchor", default="", help="같은 실행에서 처리된 다른 댓글 ID")
    parser.add_argument("--tail", type=int, default=0, help="anchor 대신 처리 기록의 마지막 N개를 후보로")
    parser.add_argument("--keep-record", action="store_true", help="복구해도 봇의 누적 차단 기록은 그대로 둠")
    parser.add_argument("--fix-record-only", action="store_true",
                        help="댓글은 건드리지 않고, --author 의 봇 누적 차단 기록만 지움")
    parser.add_argument("--author", required=True, help="복구할 댓글의 작성자 표시 이름 (예: @abc)")
    parser.add_argument("--window", type=int, default=30, help="anchor 앞뒤로 살펴볼 처리 기록 개수")
    parser.add_argument("--dry-run", action="store_true", help="후보만 찾고 바꾸지 않음")
    args = parser.parse_args()

    data = load_data()
    if args.fix_record_only:
        hits = [o for o in data.get("offenders", {}).values() if o.get("name") == args.author]
        if len(hits) != 1:
            raise SystemExit(f"봇 누적 기록에서 {args.author} 를 정확히 하나 찾지 못함 ({len(hits)}개)")
        fix_record(data, hits[0], f"운영자 요청으로 {args.author} 차단 기록을 지움")
        return
    processed = data.get("processed", [])
    if bool(args.anchor) == bool(args.tail):
        raise SystemExit("--anchor 와 --tail 중 하나만 줘야 함")
    if args.tail:
        window = processed[-args.tail:]
        log.info(f"처리 기록 {len(processed)}개 중 마지막 {len(window)}개를 후보로 봄")
    else:
        if args.anchor not in processed:
            raise SystemExit(f"처리 기록에 anchor 가 없습니다: {args.anchor}")
        i = processed.index(args.anchor)
        window = [cid for cid in processed[max(0, i - args.window): i + args.window + 1] if cid != args.anchor]
        log.info(f"처리 기록 {len(processed)}개 중 anchor 위치 {i}, 후보 {len(window)}개")

    youtube = get_authenticated_service()
    my_channel = get_my_channel_id(youtube)

    visible = fetch_by_ids(youtube, window)
    held = set()
    for t in list_threads(youtube, my_channel, "heldForReview", 1000):
        held.add(t["snippet"]["topLevelComment"]["id"])
        for r in t.get("replies", {}).get("comments", []):
            held.add(r["id"])
    gone = [cid for cid in window if cid not in visible and cid not in held]
    log.info(f"공개 {len(visible)}개, 검토 대기 {len([c for c in window if c in held])}개 → 목록에서 사라진 후보 {len(gone)}개")
    for cid in gone:
        log.info(f"  후보 id={cid}")

    if args.dry_run or not gone:
        log.info("dry-run 이므로 변경하지 않음" if args.dry_run else "후보가 없습니다")
        return

    for cid in gone:
        try:
            youtube.comments().setModerationStatus(id=cid, moderationStatus="published").execute()
        except HttpError as e:
            log.warning(f"공개로 변경 실패 (삭제됐을 가능성): id={cid} | {e}")
            continue
        now = None
        for wait in (0, 10, 30, 60):  # 바꾼 직후에는 조회에 늦게 반영될 수 있음
            time.sleep(wait)
            now = fetch_by_ids(youtube, [cid]).get(cid)
            if now:
                break
        if not now:
            log.warning(f"공개로 바꿨지만 조회되지 않음: id={cid} — 작성자가 '채널에서 숨겨진 사용자'면 해제 전까지 안 보일 수 있음")
            continue
        sn = now["snippet"]
        author = sn.get("authorDisplayName", "")
        text = sn.get("textOriginal") or sn.get("textDisplay", "")
        if author != args.author:
            youtube.comments().setModerationStatus(id=cid, moderationStatus="heldForReview").execute()
            log.info(f"작성자 다름 → 검토 대기로 되돌림: id={cid} {author} | \"{text[:60]}\"")
            continue
        log.info(f"복구 완료: id={cid} {author} 영상={sn.get('videoId', '')} | \"{text[:80]}\"")
        log.info(f"재숨김 방지용 NEVER_HIDE_IDS 에 추가할 ID: \"{cid}\"")
        acid = sn.get("authorChannelId", {}).get("value", "")
        off = data.get("offenders", {}).get(acid)
        if args.keep_record or not off:
            log.info("봇 누적 기록은 바꾸지 않음" if off else "봇 누적 기록에 이 작성자가 없음")
            return
        fix_record(data, off, f"운영자 요청으로 복구한 댓글 {cid} 의 차단 기록을 지움")
        return
    log.warning(f"{args.author} 의 댓글을 복구하지 못했습니다")


if __name__ == "__main__":
    main()
