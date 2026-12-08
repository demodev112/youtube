#!/usr/bin/env python3
"""
읽기 전용: 채널의 모든 영상(공개·미등록·비공개)에서 운영자 본인 댓글(고정 댓글 포함)과 영상 설명에 들어 있는
링크 중 패턴에 맞는 것을 찾아 출력한다. 아무것도 바꾸지 않는다.

사용 예:
  python links.py --pattern "drive.google|docs.google"

- 영상 목록: 업로드 · 쇼츠 · 롱폼 · 라이브 재생목록 + 내 영상 검색(비공개 포함)을 합친다
  (업로드 재생목록 하나만 읽으면 영상이 많을 때 빠지는 게 있었다 — shorts.py 와 같은 방식)
- 댓글: 영상마다 관련성 순 앞쪽 댓글(고정 댓글이 맨 앞에 옴)에서 운영자 본인 최상위 댓글만 본다
- 공개 링크면 문서 제목도 읽어 본다 (비공개 문서는 제목을 못 읽음)
"""

import argparse
import html
import re
import urllib.request

from googleapiclient.errors import HttpError

from modbot import get_authenticated_service, get_my_channel_id, log
from shorts import playlist_video_ids, search_my_videos

URL_RE = re.compile(r"https?://[^\s)\]}>\"']+")
TOP_COMMENTS = 20


def all_video_ids(youtube, channel_id: str) -> list[str]:
    ch = youtube.channels().list(part="contentDetails", id=channel_id).execute()["items"][0]
    sources = {"업로드": ch["contentDetails"]["relatedPlaylists"]["uploads"],
               "쇼츠": "UUSH" + channel_id[2:], "롱폼": "UULF" + channel_id[2:], "라이브": "UULV" + channel_id[2:]}
    ids: list[str] = []
    for name, pid in sources.items():
        try:
            got = playlist_video_ids(youtube, pid)
        except HttpError as e:
            log.warning(f"{name} 재생목록 읽기 실패: {e}")
            got = []
        log.info(f"{name} 재생목록 {len(got)}개")
        ids += got
    found = search_my_videos(youtube)
    log.info(f"내 영상 검색(비공개 포함) {len(found)}개")
    ids += found
    return list(dict.fromkeys(ids))


def video_meta(youtube, ids: list[str]) -> dict[str, dict]:
    meta = {}
    for i in range(0, len(ids), 50):
        resp = youtube.videos().list(part="snippet,status", id=",".join(ids[i:i + 50])).execute()
        for v in resp.get("items", []):
            meta[v["id"]] = v
    return meta


def operator_top_comments(youtube, video_id: str, channel_id: str) -> list[dict]:
    resp = youtube.commentThreads().list(part="snippet", videoId=video_id, maxResults=TOP_COMMENTS,
                                         order="relevance", textFormat="plainText").execute()
    out = []
    for t in resp.get("items", []):
        top = t["snippet"]["topLevelComment"]
        if top["snippet"].get("authorChannelId", {}).get("value") == channel_id:
            out.append(top)
    return out


def doc_title(url: str) -> str:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            final = resp.geturl()
            body = resp.read(300_000).decode("utf-8", "replace")
        if "accounts.google.com" in final or "ServiceLogin" in final:
            return "(로그인 필요 — 공개 문서가 아님)"
        m = re.search(r"<title>(.*?)</title>", body, re.S)
        return html.unescape(m.group(1)).strip() if m else "(제목 없음)"
    except Exception as e:  # noqa: BLE001 — 제목은 참고용, 실패해도 계속
        return f"(제목 못 읽음: {type(e).__name__})"


def main():
    parser = argparse.ArgumentParser(description="운영자 댓글·영상 설명에서 링크 찾기 (읽기 전용)")
    parser.add_argument("--pattern", default=r"drive\.google|docs\.google", help="찾을 링크 정규식")
    parser.add_argument("--show", default="", help="제목이 이 정규식에 맞는 영상은 운영자 댓글 전문과 설명 속 링크를 전부 출력")
    args = parser.parse_args()
    pat = re.compile(args.pattern, re.I)
    show_re = re.compile(args.show) if args.show else None

    youtube = get_authenticated_service()
    channel_id = get_my_channel_id(youtube)
    ids = all_video_ids(youtube, channel_id)
    meta = video_meta(youtube, ids)
    log.info(f"영상 {len(ids)}개 (정보를 읽은 것 {len(meta)}개)")

    hits = []  # (video_id, where, url, text)
    failed = []
    for n, vid in enumerate(ids, 1):
        m = meta.get(vid, {})
        desc = m.get("snippet", {}).get("description", "")
        for url in URL_RE.findall(desc):
            if pat.search(url):
                hits.append((vid, "영상 설명", url, desc))
        title = m.get("snippet", {}).get("title", "")
        shown = bool(show_re and show_re.search(title))
        if shown:
            log.info(f"◆ {vid} | {m.get('status', {}).get('privacyStatus')} | 게시 {m.get('snippet', {}).get('publishedAt', '')[:10]} | {title}")
            for url in URL_RE.findall(desc):
                log.info(f"    설명 속 링크: {url}")
        try:
            ops = operator_top_comments(youtube, vid, channel_id)
            if shown:
                log.info(f"    운영자 최상위 댓글 {len(ops)}개 (관련성 순 앞 {TOP_COMMENTS}개 중)")
                for c in ops:
                    for ln in [x for x in c["snippet"].get("textOriginal", "").splitlines() if x.strip()][:40]:
                        log.info(f"      | {ln[:160]}")
            for c in ops:
                text = c["snippet"].get("textOriginal", "")
                for url in URL_RE.findall(text):
                    if pat.search(url):
                        hits.append((vid, f"운영자 댓글 {c['id']}", url, text))
        except HttpError as e:
            failed.append((vid, str(e)[:120]))
            if shown:
                log.info(f"    댓글 못 읽음: {str(e)[:100]}")
        if n % 100 == 0:
            log.info(f"  {n}/{len(ids)}개 확인")

    log.info(f"댓글을 읽지 못한 영상 {len(failed)}개 (댓글 사용 안 함 · 비공개 등)")
    for vid, err in failed[:30]:
        sn, st = meta.get(vid, {}).get("snippet", {}), meta.get(vid, {}).get("status", {})
        log.info(f"  {vid} | {st.get('privacyStatus')} | {sn.get('title', '')[:50]} | {err}")

    titles = {u: doc_title(u) for u in dict.fromkeys(u for _, _, u, _ in hits)}
    log.info(f"■ 패턴에 맞는 링크 {len(hits)}건, 서로 다른 링크 {len(titles)}개")
    for url, t in titles.items():
        log.info(f"  [문서] {t} | {url}")
    for vid, where, url, text in hits:
        sn, st = meta.get(vid, {}).get("snippet", {}), meta.get(vid, {}).get("status", {})
        log.info(f"■ {vid} | {st.get('privacyStatus')} | 게시 {sn.get('publishedAt', '')[:10]} | {sn.get('title', '')}")
        log.info(f"    {where}: {url}  → 문서 제목: {titles[url]}")
        lines = text.splitlines()
        if where.startswith("운영자 댓글"):
            show = [ln for ln in lines if ln.strip()][:30]  # 운영자 댓글은 짧아서 전부 (링크 이름이 앞줄에 있는 경우가 많음)
        else:
            show = []
            for i, ln in enumerate(lines):
                if url in ln:
                    if i > 0 and lines[i - 1].strip():
                        show.append(lines[i - 1])
                    show.append(ln)
        for ln in show:
            log.info(f"      | {ln[:150]}")


if __name__ == "__main__":
    main()
