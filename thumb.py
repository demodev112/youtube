#!/usr/bin/env python3
"""
영상 썸네일을 새 이미지로 바꾼다 (지금 썸네일은 먼저 백업).

사용 예:
  python thumb.py --video <영상 ID 또는 URL> --image <이미지 링크 또는 저장소 안 파일 경로> --expect-title "어깨" [--dry-run]

- 이미지: 바로 받을 수 있는 링크, 구글 드라이브 공유 링크("링크가 있는 모든 사용자" 공유), 드롭박스 링크, 또는 저장소 안 파일
- 확인: JPG/PNG, 2MB 이하(YouTube 제한), 크기(1280×720 권장, 가로 640 미만이면 중단, 16:9 아니면 경고)
- --expect-title: 영상 제목에 이 문구가 없으면 중단 (엉뚱한 영상 방지)
- 바꾸기 전에 지금 썸네일을 thumbs_out/old_<영상ID>.jpg 로 저장한다 (워크플로가 결과물로 올려 되돌릴 때 씀)
- 바꾼 뒤 YouTube 가 주는 썸네일을 다시 받아 옛 것과 달라졌는지 확인한다 (캐시 때문에 앱에는 몇 분 늦게 보일 수 있음)
- --dry-run: 이미지 확인과 백업까지만 하고 바꾸지 않음
"""

import argparse
import os
import re
import struct
import time
import urllib.request

from googleapiclient.http import MediaFileUpload

from modbot import get_authenticated_service, get_my_channel_id, log, parse_video_id

MAX_BYTES = 2 * 1024 * 1024
OUT_DIR = "thumbs_out"
VERIFY_WAITS = (10, 30, 60)


def direct_url(url: str) -> str:
    """공유 링크를 바로 받는 링크로 바꾼다."""
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:.*&)?id=)([A-Za-z0-9_-]{10,})", url)
    if m:
        return f"https://drive.usercontent.google.com/download?id={m.group(1)}&export=download"
    if "dropbox.com" in url:
        return re.sub(r"([?&])dl=0", r"\1dl=1", url) if "dl=0" in url else url + ("&" if "?" in url else "?") + "dl=1"
    return url


def fetch(url: str, timeout: int = 30) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(MAX_BYTES * 4), resp.headers.get("Content-Type", "")


def image_info(data: bytes) -> tuple[str, int, int]:
    """(형식, 가로, 세로). JPG/PNG 가 아니면 형식 ''."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return "png", w, h
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return "jpg", w, h
            i += 2 + seg_len
        return "jpg", 0, 0
    return "", 0, 0


def load_image(src: str) -> bytes:
    if re.match(r"https?://", src):
        url = direct_url(src)
        data, ctype = fetch(url)
        log.info(f"이미지 받음: {len(data):,} bytes ({ctype or '형식 정보 없음'})")
        if "text/html" in ctype:
            raise SystemExit("링크가 이미지가 아니라 웹페이지를 줌 — 공유 설정('링크가 있는 모든 사용자')이나 링크를 확인")
        return data
    if os.path.isfile(src):
        with open(src, "rb") as f:
            return f.read()
    raise SystemExit(f"이미지를 찾지 못함: {src}")


def best_thumb_url(snippet: dict) -> str:
    thumbs = snippet.get("thumbnails", {})
    for k in ("maxres", "standard", "high", "medium", "default"):
        if k in thumbs:
            return thumbs[k]["url"]
    return ""


def main():
    p = argparse.ArgumentParser(description="영상 썸네일 바꾸기")
    p.add_argument("--video", required=True, help="영상 ID 또는 URL")
    p.add_argument("--image", required=True, help="이미지 링크 또는 저장소 안 파일 경로")
    p.add_argument("--expect-title", default="", help="영상 제목에 반드시 들어 있어야 하는 문구")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    v = args.video.strip()
    m = re.search(r"/(?:shorts|live)/([A-Za-z0-9_-]{11})", v)
    video_id = m.group(1) if m else (parse_video_id(v) if ("/" in v or "=" in v) else v)

    data = load_image(args.image.strip())
    fmt, w, h = image_info(data)
    log.info(f"새 이미지: {fmt or '알 수 없는 형식'} {w}×{h}, {len(data):,} bytes")
    if not fmt:
        raise SystemExit("JPG 또는 PNG 가 아님")
    if len(data) > MAX_BYTES:
        raise SystemExit(f"2MB 넘음 ({len(data) / 1024 / 1024:.2f}MB) — YouTube 가 받지 않음. 용량을 줄여서 다시")
    if w and w < 640:
        raise SystemExit(f"가로 {w}px — 너무 작음 (YouTube 최소 640, 권장 1280×720)")
    if w and h and abs(w / h - 16 / 9) > 0.02:
        log.warning(f"16:9 가 아님 ({w}×{h}) — YouTube 가 위아래나 양옆을 검게 채울 수 있음")

    youtube = get_authenticated_service()
    my_channel = get_my_channel_id(youtube)
    items = youtube.videos().list(part="snippet,status", id=video_id).execute().get("items", [])
    if not items:
        raise SystemExit(f"영상을 찾지 못함: {video_id}")
    sn, st = items[0]["snippet"], items[0]["status"]
    log.info(f"대상 영상 {video_id} | {st.get('privacyStatus')} | {sn.get('title')} | 채널 {sn.get('channelTitle', '')}")
    if sn.get("channelId") and sn["channelId"] != my_channel:
        raise SystemExit(f"이 영상은 로그인한 채널의 영상이 아님 ({sn.get('channelTitle', '')}) — channel 입력(main/extra)을 확인")
    if args.expect_title and args.expect_title not in sn.get("title", ""):
        raise SystemExit(f"영상 제목에 '{args.expect_title}' 가 없음 — 중단")

    os.makedirs(OUT_DIR, exist_ok=True)
    old_url = best_thumb_url(sn)
    old = b""
    if old_url:
        try:
            old, _ = fetch(old_url)
            with open(f"{OUT_DIR}/old_{video_id}.jpg", "wb") as f:
                f.write(old)
            ofmt, ow, oh = image_info(old)
            log.info(f"지금 썸네일 백업: {OUT_DIR}/old_{video_id}.jpg ({ow}×{oh}, {len(old):,} bytes) ← {old_url}")
        except Exception as e:  # noqa: BLE001 — 백업 실패는 알리고 계속 (dry-run 이 아니면 아래에서 멈춤)
            log.warning(f"지금 썸네일 백업 실패: {e}")
    new_path = f"{OUT_DIR}/new_{video_id}.{fmt}"
    with open(new_path, "wb") as f:
        f.write(data)

    if args.dry_run:
        log.info("dry-run 이므로 바꾸지 않음")
        return
    if old_url and not old:
        raise SystemExit("지금 썸네일을 백업하지 못해서 바꾸지 않음 (되돌릴 수 없게 되므로)")

    mime = "image/png" if fmt == "png" else "image/jpeg"
    resp = youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(new_path, mimetype=mime)).execute()
    urls = {k: v.get("url") for k, v in (resp.get("items") or [{}])[0].items()}
    log.info(f"썸네일 교체 요청 성공: {urls}")

    check_url = urls.get("maxres") or urls.get("standard") or urls.get("high") or old_url
    for wait in VERIFY_WAITS:
        time.sleep(wait)
        try:
            now, _ = fetch(f"{check_url}?t={int(time.time())}")
        except Exception as e:  # noqa: BLE001
            log.info(f"  확인용 다운로드 실패 ({wait}초 뒤): {e}")
            continue
        if now and now != old:
            nfmt, nw, nh = image_info(now)
            log.info(f"교체 확인: YouTube 가 새 썸네일을 줌 ({nw}×{nh}). 앱에는 캐시 때문에 몇 분 늦게 보일 수 있음")
            return
        log.info(f"  아직 옛 썸네일이 보임 ({wait}초 뒤)")
    log.warning("교체 요청은 성공했지만 1~2분 안에는 새 썸네일이 확인되지 않음 — 캐시일 수 있으니 잠시 뒤 다시 확인")


if __name__ == "__main__":
    main()
