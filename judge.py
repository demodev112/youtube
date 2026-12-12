#!/usr/bin/env python3
"""
판단만: 댓글 문장들을 악플 봇과 같은 AI · 같은 규칙(1차 판단 + 명백 후보 2차 검수)으로 판단해서 결과만 출력한다.
YouTube 는 건드리지 않는다 (숨김 · 차단 · 처리 기록 없음).
규칙을 바꾼 뒤 예시 문장이 의도대로 나오는지 확인할 때 쓴다.

사용 예:
  python judge.py --texts "1:12 같은 말 두번 반복||편집 개판이네" --expect "OK||HIDE" [--title "영상 제목"]

- --texts: 판단할 최상위 댓글들, || 로 구분
- --expect: 문장마다 기대 결과(OK 또는 HIDE), || 로 구분. 주면 기대와 다른 것을 표시하고 하나라도 다르면 실패로 끝남
"""

import argparse

from modbot import (AI_MODEL, VIDEO_SPECIFIC_RULES, ai_judge_batch, ai_verify_blatant, classify_level,
                    get_anthropic_client, log)


def split(s: str) -> list[str]:
    return [t.strip() for t in (s or "").split("||") if t.strip()]


def main():
    parser = argparse.ArgumentParser(description="댓글 판단만 (YouTube 변경 없음)")
    parser.add_argument("--texts", required=True, help="판단할 댓글, || 로 구분")
    parser.add_argument("--expect", default="", help="기대 결과 OK/HIDE, || 로 구분 (선택)")
    parser.add_argument("--title", default="", help="영상 제목 (맥락용, 선택)")
    parser.add_argument("--video", default="", help="영상 ID — 그 영상의 전용 규칙(VIDEO_SPECIFIC_RULES)이 있으면 함께 적용")
    args = parser.parse_args()

    texts = split(args.texts)
    expects = [e.upper() for e in split(args.expect)]
    if expects and len(expects) != len(texts):
        raise SystemExit(f"--expect 개수({len(expects)})가 --texts 개수({len(texts)})와 다름")
    if any(e not in ("OK", "HIDE") for e in expects):
        raise SystemExit("--expect 는 OK 또는 HIDE 만")

    rule = VIDEO_SPECIFIC_RULES.get(args.video.strip(), {})
    extra = rule.get("rules", "")
    title = args.title or rule.get("title", "")
    if args.video:
        log.info(f"영상 {args.video}: 전용 규칙 {'적용' if extra else '없음'}")
    items = [{"id": i, "label": "[댓글]", "text": t, "video_title": title, "parent_text": "",
              "parent_is_operator": False, "prev_replies": [], "owner_replies": []}
             for i, t in enumerate(texts, 1)]
    ai = get_anthropic_client()
    log.info(f"AI 모델: {AI_MODEL} · 댓글 {len(items)}개 판단 (YouTube 변경 없음)")
    results = {r.get("id"): r for r in ai_judge_batch(ai, items, extra_rules=extra)}
    by_id = {it["id"]: it for it in items}
    candidates = [{**by_id[i], "first_reason": r.get("reason", "")} for i, r in results.items()
                  if i in by_id and r.get("action") == "HIDE" and r.get("severity") == "명백"
                  and r.get("target") in ("운영자", "영상", "제품")]
    verdicts = ai_verify_blatant(ai, candidates, extra_rules=extra) if candidates else {}

    mismatched = 0
    for it in items:
        r = results.get(it["id"])
        if r is None:
            log.error(f"[{it['id']}] AI 결과 없음 | {it['text']!r}")
            mismatched += 1
            continue
        verdict, verify_reason = verdicts.get(it["id"], ("", ""))
        level = classify_level(r, verdict)
        got = "OK" if level == "OK" else "HIDE"
        mark = ""
        if expects:
            want = expects[it["id"] - 1]
            mark = "  ✅" if got == want else f"  ❌ 기대 {want}"
            mismatched += got != want
        extra = f" / 2차: {verdict} {verify_reason}" if verdict else ""
        log.info(f"[{it['id']}] {level} [대상:{r.get('target', '')}]{mark} | {it['text']!r} | {r.get('reason', '')}{extra}")

    if expects:
        log.info(f"기대와 다름 {mismatched}/{len(items)}개")
        if mismatched:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
