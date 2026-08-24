#!/usr/bin/env python3
"""流媒體下載 — personal-use video/audio downloader (yt-dlp + FastAPI)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
import os
import subprocess
import sys
import zipfile
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import yt_dlp
from yt_dlp.utils import DownloadError, ExtractorError

from threads_media import apply_threads_image_patch
from image_extractors import apply_image_extractor_patches

apply_threads_image_patch()
apply_image_extractor_patches()

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR_LABEL = "~/LumenBox-DL"
DOWNLOAD_DIR = Path.home() / "LumenBox-DL"
STATIC_DIR = BASE_DIR / "static"


def download_dir_info() -> dict[str, Any]:
    return {
        "folder": DOWNLOAD_DIR_LABEL,
        "path": str(DOWNLOAD_DIR),
        "exists": DOWNLOAD_DIR.is_dir(),
    }

# Hosts we explicitly support. Anything else is rejected before yt-dlp runs.
PLATFORM_HOSTS: dict[str, tuple[str, ...]] = {
    "youtube": (
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "music.youtube.com",
        "www.youtube-nocookie.com",
        "youtube-nocookie.com",
    ),
    "bilibili": (
        "bilibili.com",
        "www.bilibili.com",
        "m.bilibili.com",
        "b23.tv",
        "www.b23.tv",
        "space.bilibili.com",
    ),
    "x": (
        "twitter.com",
        "www.twitter.com",
        "mobile.twitter.com",
        "x.com",
        "www.x.com",
        "mobile.x.com",
    ),
    "threads": (
        "threads.net",
        "www.threads.net",
        "threads.com",
        "www.threads.com",
    ),
    "tiktok": (
        "tiktok.com",
        "www.tiktok.com",
        "m.tiktok.com",
        "vm.tiktok.com",
        "vt.tiktok.com",
    ),
    "douyin": (
        "douyin.com",
        "www.douyin.com",
        "v.douyin.com",
        "m.douyin.com",
        "iesdouyin.com",
        "www.iesdouyin.com",
    ),
    "instagram": (
        "instagram.com",
        "www.instagram.com",
        "m.instagram.com",
        "instagr.am",
    ),
    "xiaohongshu": (
        "xiaohongshu.com",
        "www.xiaohongshu.com",
        "xhslink.com",
        "www.xhslink.com",
        "rednote.com",
        "www.rednote.com",
    ),
    "facebook": (
        "facebook.com",
        "www.facebook.com",
        "m.facebook.com",
        "web.facebook.com",
        "l.facebook.com",
        "fb.watch",
        "www.fb.watch",
        "fb.com",
        "www.fb.com",
    ),
}

PLATFORM_LABELS = {
    "youtube": "YouTube",
    "bilibili": "Bilibili",
    "x": "X",
    "threads": "Threads",
    "tiktok": "TikTok",
    "douyin": "抖音",
    "instagram": "Instagram",
    "xiaohongshu": "小紅書",
    "facebook": "Facebook",
}

# Prefer H.264 + AAC so macOS QuickTime / Preview can actually show the picture.
# VP9/AV1 often arrive as "best" and play as audio-only on Mac.
_H264 = "vcodec^=avc"
_AAC = "acodec^=mp4a"
QUALITY_FORMATS = {
    "best": (
        f"bestvideo[{_H264}]+bestaudio[{_AAC}]/"
        f"bestvideo[{_H264}]+bestaudio/"
        f"best[{_H264}][acodec!=none]/"
        f"bestvideo*+bestaudio/"
        f"best[acodec!=none]/"
        "best"
    ),
    "1080p": (
        f"bestvideo[{_H264}][height<=1080]+bestaudio[{_AAC}]/"
        f"bestvideo[{_H264}][height<=1080]+bestaudio/"
        f"best[height<=1080][{_H264}][acodec!=none]/"
        f"bestvideo*[height<=1080]+bestaudio/"
        f"best[height<=1080][acodec!=none]/"
        "best[height<=1080]/best"
    ),
    "720p": (
        f"bestvideo[{_H264}][height<=720]+bestaudio[{_AAC}]/"
        f"bestvideo[{_H264}][height<=720]+bestaudio/"
        f"best[height<=720][{_H264}][acodec!=none]/"
        f"bestvideo*[height<=720]+bestaudio/"
        f"best[height<=720][acodec!=none]/"
        "best[height<=720]/best"
    ),
    "480p": (
        f"bestvideo[{_H264}][height<=480]+bestaudio[{_AAC}]/"
        f"bestvideo[{_H264}][height<=480]+bestaudio/"
        f"best[height<=480][{_H264}][acodec!=none]/"
        f"bestvideo*[height<=480]+bestaudio/"
        f"best[height<=480][acodec!=none]/"
        "best[height<=480]/best"
    ),
    "audio": "bestaudio/best",
}

# (needles in lowercased error text, Traditional Chinese message)
_ERROR_RULES: list[tuple[list[str], str]] = [
    (
        ["no downloadable video", "image post", "images are not supported",
         "contains no videos", "no video or image post", "no video or image in this post",
         "沒有可下載的影片或圖片"],
        "此則沒有可下載的影片或圖片。",
    ),
    (
        ["fresh cookies"],
        "抖音這則需要較新的 Cookies。請用 Chrome 開過一次抖音網頁（www.douyin.com），再選 Chrome 解析。",
    ),
    (
        ["login required", "sign in to", "please log in", "not logged in",
         "use --cookies", "cookies-from-browser", "authentication needed",
         "this tweet is unavailable", "join instagram", "restricted video",
         "registered users", "only available for registered"],
        "此內容可能需要登入或 Cookies 才能存取（抖音、Facebook、Instagram、X、Threads 較常見）。請選你已登入的瀏覽器（Windows 用 Chrome 或 Edge；Mac 也可用 Safari）。",
    ),
    (
        ["private video", "this video is private", "private"],
        "此影片為私人內容，無法下載。",
    ),
    (
        ["members-only", "members only", "subscriber only", "paid content"],
        "此內容僅限會員觀看，無法下載。",
    ),
    (
        ["unavailable", "not available", "has been removed", "video has been deleted",
         "this video is no longer available", "account was terminated"],
        "此內容已下架或無法使用。",
    ),
    (
        ["age-restricted", "age restricted", "confirm your age", "age gate"],
        "此內容有年齡限制，目前無法下載。",
    ),
    (
        ["geo", "not available in your country", "blocked in your country"],
        "此內容因地區限制無法存取。",
    ),
    (
        ["copyright", "who has blocked it on copyright"],
        "此內容因版權限制無法下載。",
    ),
    (
        ["live event", "premieres in", "is offline", "livestream"],
        "直播或尚未公開的內容無法下載。",
    ),
    (
        ["cannot parse data"],
        "Facebook 這則暫時解析不到。請確認已選 Chrome（需已登入 Facebook）再按一次解析。",
    ),
    (
        ["could not copy", "could not find", "failed to decrypt", "unable to load cookies",
         "operation not permitted", "could not extract cookies"],
        "讀不到 Chrome Cookies。請用 Chrome 擴充功能匯出 cookies.txt，在下方上傳後再解析。",
    ),
    (
        ["unsupported url", "no suitable extractor", "unsupported"],
        "不支援此網址。請貼上 YouTube、Bilibili、X、Threads、TikTok、抖音、Instagram、小紅書 或 Facebook 的連結。",
    ),
    (
        ["http error 404", "unable to download webpage: http error 404"],
        "找不到此內容（404）。",
    ),
    (
        ["unable to download video data", "http error 403"],
        "YouTube 拒絕了這次串流（403）。請再試一次；若仍失敗，可能需要用瀏覽器 Cookies。",
    ),
    (
        ["unable to download webpage: http error 403"],
        "伺服器拒絕存取（403）。此內容可能需要登入。",
    ),
    (
        ["timed out", "timeout", "temporary failure in name resolution"],
        "連線逾時或網路異常，請稍後再試。",
    ),
    (
        ["no audio track"],
        "這次只抓到畫面、沒有聲音。請稍後再試。",
    ),
    (
        ["invalid url", "malformed"],
        "網址格式不正確。",
    ),
]


def translate_error(exc: BaseException | str) -> str:
    text = str(exc).lower()
    for needles, msg in _ERROR_RULES:
        if any(n in text for n in needles):
            return msg
    # Keep it short; raw yt-dlp traces are not useful in the UI.
    return "解析或下載失敗。請確認連結可公開存取，或稍後再試。"


MAX_ATTEMPTS = 3
RETRY_DELAYS = (4.0, 10.0)
_RETRYABLE = (
    "rehydration",
    "unable to extract",
    "no audio track",
    "timed out",
    "timeout",
    "429",
    "too many",
    "rate-limit",
    "rate limit",
    "temporarily",
    "connection",
    "reset by peer",
    "502",
    "503",
    "504",
    "http error 403",
    "network",
    "ssl",
    "eof",
)
_NOT_RETRYABLE = (
    "cancelled",
    "playlist not supported",
    "private video",
    "this video is private",
    "login required",
    "sign in to",
    "members-only",
    "members only",
    "has been removed",
    "video has been deleted",
    "no longer available",
    "age-restricted",
    "copyright",
    "unsupported url",
    "file missing after download",
    "empty extract_info",
    "no downloadable video",
    "images are not supported",
    "no video or image post",
    "no video or image in this post",
    "沒有可下載的影片或圖片",
    "這些是圖片",
)


def _is_retryable(exc: BaseException | str) -> bool:
    text = str(exc).lower()
    if any(n in text for n in _NOT_RETRYABLE):
        return False
    return any(n in text for n in _RETRYABLE)


def _wait_retry(job: Job, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if job.cancelled:
            return False
        left = max(1, int(end - time.time() + 0.999))
        with job._lock:
            if job.cancelled:
                return False
            job.status = "retrying"
            job.eta = f"{left} 秒後"
            job.speed = None
        time.sleep(0.25)
    return not job.cancelled



def extract_media_url(text: str) -> str | None:
    """Pull the first supported http(s) URL out of share-text (Bilibili copy, etc.)."""
    if not text:
        return None
    raw = text.strip()
    trail = ''.join(['。', ')', '】', '』', '"', "'", ',', '，', '.'])
    if re.match(r'^https?://', raw, re.I):
        first = raw.split()[0].rstrip(trail)
        if detect_platform(first):
            return first
    for cand in re.findall(r'https?://\S+', raw, flags=re.I):
        cand = cand.rstrip(trail)
        if detect_platform(cand):
            return cand
    return None


def detect_platform(url: str) -> str | None:
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host_bare = host[4:]
    else:
        host_bare = host
    for platform, hosts in PLATFORM_HOSTS.items():
        if host in hosts or host_bare in hosts:
            return platform
        # allow foo.tiktok.com style
        if any(host.endswith("." + h) or host == h for h in hosts):
            return platform
    return None


# Single-post carousels (IG sidecar, X multi-photo, XHS 图文, TikTok photo, Threads).
# Channel / playlist dumps stay rejected.
CAROUSEL_PLATFORMS = frozenset({"threads", "instagram", "x", "xiaohongshu", "tiktok", "douyin", "facebook"})
_POST_PATH = {
    "instagram": re.compile(r"/(?:p|tv|reels?)/", re.I),
    "x": re.compile(r"/(?:status|statuses)/", re.I),
    "xiaohongshu": re.compile(r"/(?:explore|discovery/item)/|xhslink\.com|rednote\.com", re.I),
    "facebook": re.compile(r"/(?:share/v|reel|watch|videos|story\.php)/", re.I),
    "tiktok": re.compile(r"/(?:video|photo)/", re.I),
    "douyin": re.compile(r"/(?:video|note|share|discover)/|v\.douyin\.com", re.I),
    "threads": re.compile(r"/post/", re.I),
}


def _is_single_post_carousel(url: str, info: dict[str, Any] | None = None) -> bool:
    if info and (info.get("multi_video") or info.get("_type") == "multi_video"):
        return True
    platform = detect_platform(url)
    if platform not in CAROUSEL_PLATFORMS:
        return False
    pat = _POST_PATH.get(platform)
    return bool(pat and pat.search(url))


def is_probably_playlist(url: str, info: dict[str, Any] | None = None) -> bool:
    """Reject YouTube-style playlists. Allow a single post's image/video carousel."""
    parsed = urlparse(url)
    path = (parsed.path or "").lower()
    if "/playlist" in path and "watch" not in path:
        return True
    if info and info.get("_type") in {"playlist", "multi_video"}:
        if _is_single_post_carousel(url, info):
            return False
        entries = [e for e in (info.get("entries") or []) if e]
        n = info.get("playlist_count") or len(entries)
        return n > 1
    return False


_IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "webp", "gif", "heic"})
_IMAGE_SUFFIXES = frozenset("." + ext for ext in _IMAGE_EXTS)
_VIDEO_EXTS = frozenset({"mp4", "webm", "mkv", "mov", "m4a", "m4v", "avi"})


def _is_image_path(path: Path) -> bool:
    return path.suffix.lower() in _IMAGE_SUFFIXES


def _entry_kind(info: dict[str, Any]) -> str:
    """image if no video formats / ext is a still / all formats are stills."""
    ext = (info.get("ext") or "").lower().lstrip(".")
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    formats = [f for f in (info.get("formats") or []) if isinstance(f, dict)]
    if formats:
        exts = {(f.get("ext") or "").lower() for f in formats}
        if exts and exts <= _IMAGE_EXTS:
            return "image"
        has_video = False
        for fmt in formats:
            fext = (fmt.get("ext") or "").lower()
            vcodec = (fmt.get("vcodec") or "").lower()
            if fext in _IMAGE_EXTS:
                continue
            if fext in _VIDEO_EXTS or (vcodec and vcodec != "none"):
                has_video = True
                break
        if not has_video:
            return "image"
    url = (info.get("url") or "").split("?")[0].lower()
    if any(url.endswith("." + e) for e in _IMAGE_EXTS):
        return "image"
    return "video"


def _image_dims_text(info: dict[str, Any]) -> str | None:
    try:
        w, h = int(info["width"]), int(info["height"])
        if w > 0 and h > 0:
            return f"{w}×{h}"
    except (KeyError, TypeError, ValueError):
        pass
    best_w = best_h = 0
    for group in (info.get("formats") or []), (info.get("thumbnails") or []):
        for item in group:
            if not isinstance(item, dict):
                continue
            try:
                iw, ih = int(item.get("width") or 0), int(item.get("height") or 0)
            except (TypeError, ValueError):
                continue
            if iw * ih > best_w * best_h:
                best_w, best_h = iw, ih
    if best_w and best_h:
        return f"{best_w}×{best_h}"
    return None


def _clip_from_entry(entry: dict[str, Any], index: int) -> dict[str, Any]:
    kind = _entry_kind(entry)
    raw_title = (entry.get("title") or "").strip()
    generic = (
        not raw_title
        or raw_title.startswith("Threads video")
        or raw_title.startswith("Video by")
        or raw_title.startswith("Post by")
        or raw_title.startswith("TikTok video")
        or bool(re.fullmatch(r"第 \d+ 支", raw_title))
        or bool(re.search(r" \(part \d+\)$", raw_title))
        or bool(re.search(r" #\d+$", raw_title))
    )
    if kind == "image":
        title = raw_title if raw_title and not generic else f"第 {index} 張"
        duration_text = _image_dims_text(entry) or "圖片"
    else:
        title = raw_title or f"第 {index} 支"
        duration_text = format_duration(entry.get("duration")) or "—"
    return {
        "index": index,
        "title": title,
        "duration_text": duration_text,
        "thumbnail": pick_thumbnail(entry),
        "kind": kind,
    }


def _info_entries(info: dict[str, Any]) -> list[dict[str, Any]]:
    if info.get("_type") in {"playlist", "multi_video"}:
        return [e for e in (info.get("entries") or []) if e]
    return [info]


def format_duration(seconds: Any) -> str | None:
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return None
    if total < 0:
        return None
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def pick_thumbnail(info: dict[str, Any]) -> str | None:
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = info.get("thumbnails") or []
    if not thumbs:
        return None
    # Prefer a mid-size image; last is often largest.
    best = max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))
    return best.get("url")


def _deno_path() -> str | None:
    import shutil

    return shutil.which("deno")


def base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 45,
        "retries": 5,
        "fragment_retries": 8,
        "nocheckcertificate": False,
        "geo_bypass": True,
        "writethumbnail": False,
        "writesubtitles": False,
        "writeinfojson": False,
        # YouTube 2026: skip android_sdkless (often 403) and solve JS challenges with Deno.
        "extractor_args": {
            "youtube": {
                "player_client": ["default", "-android_sdkless"],
            }
        },
    }
    deno = _deno_path()
    if deno:
        opts["js_runtimes"] = {"deno": {"path": deno}}
    return opts


COOKIE_BROWSERS = frozenset({"chrome", "edge", "firefox", "safari"})


def normalize_cookie_browser(value: str | None) -> str | None:
    name = (value or "").strip().lower()
    if name in COOKIE_BROWSERS:
        return name
    return None


COOKIE_FILE = BASE_DIR / "cookies.txt"


_COOKIE_SITES = (
    (("facebook.com", "fb.com", "fb.watch"), "Facebook"),
    (("instagram.com", "cdninstagram.com"), "Instagram"),
    (("threads.com", "threads.net"), "Threads"),
    (("youtube.com", "youtu.be", "googlevideo.com"), "YouTube"),
    (("tiktok.com",), "TikTok"),
    (("douyin.com", "iesdouyin.com"), "抖音"),
    (("twitter.com", "x.com"), "X"),
    (("bilibili.com", "b23.tv"), "Bilibili"),
    (("xiaohongshu.com", "xhscdn.com", "xhslink.com", "rednote.com"), "小紅書"),
)
_TAIPEI = timezone(timedelta(hours=8))


def _cookie_sites_from_text(text: str) -> list[str]:
    hosts: set[str] = set()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split("\t") if "\t" in s else s.split(chr(9))
        if len(parts) < 6:
            continue
        host = parts[0].lstrip(".").lower()
        if host:
            hosts.add(host)
    labels: list[str] = []
    matched: set[str] = set()
    for keys, label in _COOKIE_SITES:
        hit = False
        for h in hosts:
            for k in keys:
                if h == k or h.endswith("." + k):
                    hit = True
                    matched.add(h)
                    break
            if hit:
                break
        if hit:
            labels.append(label)
    return labels


def cookie_file_info() -> dict[str, Any]:
    ok = COOKIE_FILE.is_file() and COOKIE_FILE.stat().st_size > 40
    if not ok:
        return {"ok": False, "name": None, "imported_at": None, "sites": []}
    text = COOKIE_FILE.read_text(encoding="utf-8", errors="replace")
    when = datetime.fromtimestamp(COOKIE_FILE.stat().st_mtime, _TAIPEI)
    return {
        "ok": True,
        "name": COOKIE_FILE.name,
        "imported_at": when.strftime("%Y-%m-%d %H:%M"),
        "sites": _cookie_sites_from_text(text),
    }


def attach_browser_cookies(opts: dict[str, Any], browser: str | None) -> None:
    if cookie_file_info()["ok"]:
        opts["cookiefile"] = str(COOKIE_FILE)
        return
    name = normalize_cookie_browser(browser)
    if not name:
        return
    opts["cookiesfrombrowser"] = (name,)


_FB_STORY_ID = re.compile(r"story_fbid=(\d+)", re.I)
_FB_DIRECT_VIDEO = re.compile(r"/(?:watch/?\?v=|videos/|reel/)(\d+)", re.I)
_FB_POST_VIDEO = re.compile(
    r'"post_id":"(\d+)".{0,1600}?"__typename":"Video","id":"(\d+)"',
    re.S,
)


def resolve_facebook_url(url: str, opts: dict[str, Any]) -> str:
    """share/v and story.php often point at a post, not a video id.

    Facebook's Tahoe API then fails or yt-dlp picks a nearby recommended clip.
    Pull the attachment video id from the logged-in page and use /watch/?v=.
    """
    if detect_platform(url) != "facebook":
        return url
    if _FB_DIRECT_VIDEO.search(url) and "share/" not in url and "story.php" not in url:
        return url
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            resp = ydl.urlopen(url)
            html = resp.read().decode("utf-8", "replace")
            final = str(getattr(resp, "url", None) or url)
    except Exception:
        return url
    story_id = None
    found = _FB_STORY_ID.search(final) or _FB_STORY_ID.search(url)
    if found:
        story_id = found.group(1)
    video_id = None
    if story_id:
        pinned = re.search(
            rf'"post_id":"{re.escape(story_id)}".{{0,1600}}?"__typename":"Video","id":"(\d+)"',
            html,
            re.S,
        )
        if pinned:
            video_id = pinned.group(1)
    if not video_id:
        found = _FB_POST_VIDEO.search(html)
        if found:
            video_id = found.group(2)
    if not video_id:
        return url
    return f"https://www.facebook.com/watch/?v={video_id}"


_DY_VIDEO = re.compile(r"/(?:share/)?video/(\d+)", re.I)
_DY_NOTE = re.compile(r"/note/(\d+)", re.I)


def resolve_douyin_url(url: str, opts: dict[str, Any]) -> str:
    """Expand v.douyin.com short links to /video/<id> so extract does not depend on generic redirect."""
    if detect_platform(url) != "douyin":
        return url
    if _DY_VIDEO.search(url) or _DY_NOTE.search(url):
        return url
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            resp = ydl.urlopen(url)
            final = str(getattr(resp, "url", None) or url)
    except Exception:
        return url
    found = _DY_NOTE.search(final)
    if found:
        return f"https://www.douyin.com/note/{found.group(1)}"
    found = _DY_VIDEO.search(final)
    if found:
        return f"https://www.douyin.com/video/{found.group(1)}"
    return url


def resolve_platform_url(url: str, platform: str | None, opts: dict[str, Any]) -> str:
    if platform == "facebook":
        return resolve_facebook_url(url, opts)
    if platform == "douyin":
        return resolve_douyin_url(url, opts)
    return url


def extract_info_with_retry(url: str, opts: dict[str, Any], attempts: int = 3):
    last = None
    for i in range(max(1, attempts)):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(url, download=False)
        except (DownloadError, ExtractorError) as exc:
            last = exc
            text = str(exc).lower()
            transient = "cannot parse data" in text or "unable to extract" in text
            if not transient or i == attempts - 1:
                raise
            time.sleep(1.2 * (i + 1))
    if last:
        raise last
    return None


class UrlBody(BaseModel):
    url: str = Field(..., min_length=8, max_length=4000)
    cookies_browser: str = Field(default="chrome", max_length=20)


class DownloadBody(BaseModel):
    url: str = Field(..., min_length=8, max_length=4000)
    quality: str = Field(default="best")
    items: list[int] | None = None
    title: str | None = None
    cookies_browser: str = Field(default="chrome", max_length=20)


class Job:
    def __init__(self, job_id: str, url: str, quality: str, platform: str, items: list[int] | None = None, cookies_browser: str | None = None) -> None:
        self.id = job_id
        self.url = url
        self.quality = quality
        self.platform = platform
        self.items = items
        self.cookies_browser = normalize_cookie_browser(cookies_browser)
        self.status = "queued"  # queued | downloading | processing | retrying | done | error | cancelled
        self.progress = 0.0
        self.speed: str | None = None
        self.eta: str | None = None
        self.filename: str | None = None
        self.filepath: Path | None = None
        self.title: str | None = None
        self.error: str | None = None
        self.cancelled = False
        self.no_audio = False
        self.media: dict[str, Any] | None = None
        self.attempt = 1
        self.max_attempts = MAX_ATTEMPTS
        self.created = time.time()
        self._lock = threading.Lock()

    def request_cancel(self) -> None:
        with self._lock:
            if self.status in {"done", "error", "cancelled"}:
                return
            self.cancelled = True
            if self.status in {"queued", "retrying"}:
                self.status = "cancelled"
                self.error = "已取消。"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            done_with_file = self.status == "done" and self.filepath
            download_url = f"/api/files/{self.id}" if done_with_file else None
            reveal_url = f"/api/jobs/{self.id}/reveal" if done_with_file else None
            return {
                "job_id": self.id,
                "status": self.status,
                "progress": round(self.progress, 1),
                "speed": self.speed,
                "eta": self.eta,
                "filename": self.filename,
                "title": self.title,
                "error": self.error,
                "download_url": download_url,
                "folder": DOWNLOAD_DIR_LABEL,
                "reveal_url": reveal_url,
                "platform": self.platform,
                "cancelled": self.cancelled,
                "attempt": self.attempt,
                "max_attempts": self.max_attempts,
                "retries": max(0, self.attempt - 1),
                "max_retries": self.max_attempts - 1,
                "no_audio": self.no_audio,
                "media": self.media,
            }


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()
# Cap concurrent yt-dlp processes so a burst of clicks cannot fork-bomb the box.
_DOWNLOAD_SEM = threading.Semaphore(2)


def _human_speed(bps: float | None) -> str | None:
    if not bps:
        return None
    units = ["B/s", "KB/s", "MB/s", "GB/s"]
    n = float(bps)
    i = 0
    while n >= 1024 and i < len(units) - 1:
        n /= 1024
        i += 1
    return f"{n:.1f} {units[i]}"


def _human_eta(seconds: Any) -> str | None:
    try:
        s = int(seconds)
    except (TypeError, ValueError):
        return None
    if s < 0:
        return None
    if s < 60:
        return f"{s} 秒"
    m, sec = divmod(s, 60)
    if m < 60:
        return f"{m} 分 {sec} 秒"
    h, m = divmod(m, 60)
    return f"{h} 時 {m} 分"


def _cleanup_partials(job_id: str) -> None:
    if not DOWNLOAD_DIR.is_dir():
        return
    for p in DOWNLOAD_DIR.glob(f"{job_id}*"):
        if p.suffix.lower() in {".part", ".ytdl", ".temp"} or p.name.endswith(".part"):
            try:
                p.unlink()
            except OSError:
                pass


def _progress_hook(job: Job):
    def hook(d: dict[str, Any]) -> None:
        with job._lock:
            cancelled = job.cancelled
        if cancelled:
            raise DownloadError("cancelled by user")
        status = d.get("status")
        with job._lock:
            if job.cancelled:
                raise DownloadError("cancelled by user")
            if status == "downloading":
                job.status = "downloading"
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                if total:
                    job.progress = max(0.0, min(99.0, done / total * 100.0))
                else:
                    # Some extractors (HLS) only give fragments.
                    frag_i = d.get("fragment_index")
                    frag_n = d.get("fragment_count")
                    if frag_i and frag_n:
                        job.progress = max(0.0, min(99.0, frag_i / frag_n * 100.0))
                job.speed = _human_speed(d.get("speed"))
                job.eta = _human_eta(d.get("eta"))
            elif status == "finished":
                job.status = "processing"
                job.progress = 99.0
                job.speed = None
                job.eta = None
            elif status == "error":
                job.status = "error"
                job.error = translate_error(d.get("error") or "download error")

    return hook



def _needs_mac_compat(path: Path) -> bool:
    """True if video/audio codecs will not play in QuickTime."""
    if _is_image_path(path):
        return False
    import json
    import shutil
    import subprocess

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return False
    try:
        raw = subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name",
                "-of",
                "json",
                str(path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (subprocess.SubprocessError, OSError):
        return False
    data = json.loads(raw or b"{}")
    v = a = None
    for s in data.get("streams") or []:
        if s.get("codec_type") == "video" and v is None:
            v = (s.get("codec_name") or "").lower()
        elif s.get("codec_type") == "audio" and a is None:
            a = (s.get("codec_name") or "").lower()
    ok_v = v in {"h264", "avc1", "hevc", "h265"} if v else True
    ok_a = a in {"aac", "mp4a", "mp3"} if a else True
    return not (ok_v and ok_a)



def _human_size(n: int | float) -> str:
    size = float(n)
    units = ["B", "KB", "MB", "GB"]
    i = 0
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    if i == 0:
        return f"{int(size)} {units[i]}"
    return f"{size:.1f} {units[i]}"


_CODEC_LABEL = {
    "h264": "H.264",
    "avc1": "H.264",
    "hevc": "HEVC",
    "h265": "HEVC",
    "vp9": "VP9",
    "av1": "AV1",
    "aac": "AAC",
    "mp4a": "AAC",
    "mp3": "MP3",
    "opus": "Opus",
}


def _probe_media(path: Path) -> dict[str, Any]:
    import json
    import shutil
    import subprocess

    if path.is_dir():
        files = [p for p in path.iterdir() if p.is_file() and not p.name.startswith(".")]
        total = sum(p.stat().st_size for p in files)
        return {
            "duration_text": None,
            "size_text": _human_size(total) if files else None,
            "container": f"{len(files)} 個檔案",
            "video_text": None,
            "audio_text": None,
            "no_audio": False,
        }
    size_text = _human_size(path.stat().st_size) if path.exists() else None
    container = (path.suffix.lstrip(".") or "").upper() or None
    media: dict[str, Any] = {
        "duration_text": None,
        "size_text": size_text,
        "container": container,
        "video_text": None,
        "audio_text": None,
        "no_audio": False,
    }
    if path.suffix.lower() == ".zip":
        return media
    if _is_image_path(path):
        label = "JPEG" if container == "JPG" else (container or "IMAGE")
        w, h = _probe_image_dims(path)
        dim = f"{w}×{h}" if w and h else None
        media["container"] = label
        media["duration_text"] = dim
        media["video_text"] = None
        media["no_audio"] = False
        return media
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return media
    try:
        raw = subprocess.check_output(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration,size,format_name",
                "-show_entries", "stream=codec_type,codec_name,width,height,channels,sample_rate",
                "-of", "json", str(path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except (subprocess.SubprocessError, OSError):
        return media
    data = json.loads(raw or b"{}")
    fmt = data.get("format") or {}
    if fmt.get("duration"):
        media["duration_text"] = format_duration(fmt.get("duration"))
    if fmt.get("size"):
        try:
            media["size_text"] = _human_size(int(float(fmt["size"])))
        except (TypeError, ValueError):
            pass
    names = (fmt.get("format_name") or "").split(",")
    if names and names[0]:
        media["container"] = names[0].split("_")[0].upper()
        if media["container"] == "MOV":
            media["container"] = "MP4"
    v = a = None
    for s in data.get("streams") or []:
        if s.get("codec_type") == "video" and v is None:
            v = s
        elif s.get("codec_type") == "audio" and a is None:
            a = s
    if v:
        label = _CODEC_LABEL.get((v.get("codec_name") or "").lower(), (v.get("codec_name") or "").upper())
        w, h = v.get("width"), v.get("height")
        media["video_text"] = f"{label} {w}×{h}" if w and h else label
    if a:
        label = _CODEC_LABEL.get((a.get("codec_name") or "").lower(), (a.get("codec_name") or "").upper())
        ch = a.get("channels")
        ch_txt = {1: "單聲道", 2: "立體聲"}.get(ch, f"{ch} 聲道" if ch else None)
        sr = a.get("sample_rate")
        try:
            sr_txt = f"{int(sr) // 1000} kHz" if sr else None
        except (TypeError, ValueError):
            sr_txt = None
        media["audio_text"] = " ".join(x for x in (label, ch_txt, sr_txt) if x)
        media["no_audio"] = False
    else:
        media["no_audio"] = True
    return media


def _probe_image_dims(path: Path) -> tuple[int | None, int | None]:
    import json
    import shutil
    import subprocess

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None, None
    try:
        raw = subprocess.check_output(
            [
                ffprobe, "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-of", "json", str(path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError):
        return None, None
    data = json.loads(raw or b"{}")
    for stream in data.get("streams") or []:
        try:
            w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
        except (TypeError, ValueError):
            continue
        if w > 0 and h > 0:
            return w, h
    return None, None


def _has_audio(path: Path) -> bool:
    if _is_image_path(path):
        return True
    import json
    import shutil
    import subprocess

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return True
    try:
        raw = subprocess.check_output(
            [
                ffprobe, "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=codec_name", "-of", "json", str(path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except (subprocess.SubprocessError, OSError):
        return True
    data = json.loads(raw or b"{}")
    return bool(data.get("streams"))


def _transcode_to_h264(src: Path) -> Path:
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return src
    dest = src.with_name(src.stem + ".playable.mp4")
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    return src



_GENERIC_TITLES = frozenset({
    "facebook", "youtube", "instagram", "tiktok", "threads", "twitter", "x",
    "bilibili", "download", "video", "已驗證帳號",
})


def _safe_filename_stem(title: str, fallback: str = "download") -> str:
    text = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", title or "")
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text.casefold() in _GENERIC_TITLES:
        text = (fallback or "download").strip() or "download"
        text = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", text)
        text = re.sub(r"\s+", " ", text).strip(" .") or "download"
    return text[:80]


def _pick_save_title(job: "Job", info: dict[str, Any]) -> str:
    uploader = (
        info.get("uploader")
        or info.get("channel")
        or info.get("creator")
        or ""
    )
    candidates = [
        (job.title or "").strip(),
        (info.get("title") or "").strip(),
        (uploader or "").strip(),
    ]
    for cand in candidates:
        stem = _safe_filename_stem(cand, "")
        if stem and stem.casefold() not in _GENERIC_TITLES and stem != "download":
            return stem
    if uploader:
        title = (info.get("title") or "").strip()
        mixed = f"{uploader} {title}".strip()
        stem = _safe_filename_stem(mixed, uploader)
        if stem:
            return stem
    return job.id[:8]


def _unique_dest_file(folder: Path, stem: str, suffix: str) -> Path:
    suffix = suffix if suffix.startswith(".") else f".{suffix}"
    dest = folder / f"{stem}{suffix}"
    if not dest.exists():
        return dest
    n = 2
    while True:
        cand = folder / f"{stem} {n}{suffix}"
        if not cand.exists():
            return cand
        n += 1


def _unique_dest_dir(base: Path, name: str) -> Path:
    name = name.strip() or "download"
    dest = base / name
    if not dest.exists():
        dest.mkdir(parents=True)
        return dest
    n = 2
    while True:
        cand = base / f"{name} {n}"
        if not cand.exists():
            cand.mkdir(parents=True)
            return cand
        n += 1


def _run_download(job: Job) -> None:
    if not DOWNLOAD_DIR.is_dir():
        with job._lock:
            job.status = "error"
            job.error = "請先建立資料夾後再下載。"
        return
    quality = job.quality if job.quality in QUALITY_FORMATS else "best"
    outtmpl = str(DOWNLOAD_DIR / f"{job.id}.%(ext)s")
    opts = base_ydl_opts()
    attach_browser_cookies(opts, job.cookies_browser)
    job.url = resolve_platform_url(job.url, job.platform, opts)
    opts.update(
        {
            "outtmpl": outtmpl,
            "progress_hooks": [_progress_hook(job)],
            "merge_output_format": "mp4",
            "restrictfilenames": True,
        }
    )
    if job.platform in CAROUSEL_PLATFORMS:
        opts["noplaylist"] = False
        opts["outtmpl"] = str(
            DOWNLOAD_DIR / f"{job.id}%(playlist_index&_|)s%(playlist_index|)s.%(ext)s"
        )
        if job.items:
            opts["playlist_items"] = ",".join(str(i) for i in job.items)
    if quality == "audio":
        opts["format"] = QUALITY_FORMATS["audio"]
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
    else:
        opts["format"] = QUALITY_FORMATS[quality]

    while True:
        if job.cancelled:
            with job._lock:
                job.status = "cancelled"
                job.error = "已取消。"
            return
        acquired = _DOWNLOAD_SEM.acquire(timeout=180)
        if not acquired:
            with job._lock:
                job.status = "error"
                job.error = "目前下載佇列已滿，請稍後再試。"
            return
        if job.cancelled:
            _DOWNLOAD_SEM.release()
            with job._lock:
                job.status = "cancelled"
                job.error = "已取消。"
            _cleanup_partials(job.id)
            return

        outcome = "error"
        fail_exc: BaseException | None = None
        try:
            with job._lock:
                job.status = "downloading"
                job.error = None
                if job.progress and job.progress < 1:
                    job.progress = 0.0
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(job.url, download=True)
                if job.cancelled:
                    raise DownloadError("cancelled by user")
                if not info:
                    raise DownloadError("empty extract_info")
                if is_probably_playlist(job.url, info):
                    raise DownloadError("playlist not supported")
                title = _pick_save_title(job, info)
                candidates = [
                    p
                    for p in DOWNLOAD_DIR.glob(f"{job.id}*")
                    if p.suffix.lower() not in {".part", ".ytdl", ".temp", ".zip"}
                    and p.is_file()
                ]
                if not candidates:
                    prepared = Path(ydl.prepare_filename(info))
                    if quality == "audio":
                        prepared = prepared.with_suffix(".mp3")
                    if prepared.exists():
                        candidates = [prepared]
                if not candidates:
                    raise DownloadError("file missing after download")
                videos = [p for p in candidates if not _is_image_path(p)]
                missing_audio = quality != "audio" and bool(videos) and not any(_has_audio(p) for p in videos)
                if quality != "audio":
                    if job.cancelled:
                        raise DownloadError("cancelled by user")
                    with job._lock:
                        job.status = "processing"
                        job.progress = 99.0
                    candidates = [
                        _transcode_to_h264(p) if (not _is_image_path(p) and _needs_mac_compat(p)) else p
                        for p in candidates
                    ]
                safe_title = _safe_filename_stem(title, job.id[:8])
                if len(candidates) > 1:
                    dest_dir = _unique_dest_dir(DOWNLOAD_DIR, safe_title)
                    moved: list[Path] = []
                    for i, item in enumerate(sorted(candidates), 1):
                        dest = _unique_dest_file(dest_dir, f"{safe_title}_{i}", item.suffix)
                        item.replace(dest)
                        moved.append(dest)
                    path = dest_dir
                    display_name = dest_dir.name
                    candidates = moved
                else:
                    src = candidates[0]
                    dest = _unique_dest_file(DOWNLOAD_DIR, safe_title, src.suffix or ".bin")
                    if dest.resolve() != src.resolve():
                        src.replace(dest)
                    path = dest
                    display_name = dest.name
                with job._lock:
                    job.title = title
                    job.filepath = path
                    job.filename = display_name
                    job.status = "done"
                    job.progress = 100.0
                    job.speed = None
                    job.eta = None
                    job.media = _probe_media(path)
                    job.no_audio = bool(job.media.get("no_audio")) if quality != "audio" else False
                outcome = "done"
        except Exception as exc:  # noqa: BLE001
            fail_exc = exc
            msg = str(exc).lower()
            _cleanup_partials(job.id)
            if job.cancelled or "cancelled" in msg:
                with job._lock:
                    job.status = "cancelled"
                    job.error = "已取消。"
                outcome = "cancelled"
            elif "playlist" in msg:
                with job._lock:
                    job.status = "error"
                    job.error = "目前版本不支援播放清單，請貼上單一影片或貼文連結。"
                outcome = "error"
            elif _is_retryable(exc) and job.attempt < job.max_attempts:
                outcome = "retry"
            else:
                with job._lock:
                    job.status = "error"
                    job.error = translate_error(exc)
                    if job.attempt > 1:
                        job.error += f" 已重試 {job.attempt - 1}/{job.max_attempts - 1}。"
                outcome = "error"
        finally:
            _DOWNLOAD_SEM.release()

        if outcome != "retry":
            return
        delay = RETRY_DELAYS[min(job.attempt - 1, len(RETRY_DELAYS) - 1)]
        with job._lock:
            job.attempt += 1
            job.status = "retrying"
            job.progress = 0.0
            job.speed = None
            job.eta = f"{int(delay)} 秒後"
            job.error = None
        if not _wait_retry(job, delay):
            with job._lock:
                job.status = "cancelled"
                job.error = "已取消。"
            return


app = FastAPI(title="流媒體下載", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "stream-dl", **download_dir_info()}


@app.get("/api/cookies")
def cookies_status() -> dict[str, Any]:
    return cookie_file_info()


@app.post("/api/cookies")
async def upload_cookies(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=400, detail="檔案太大。")
    try:
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        raise HTTPException(status_code=400, detail="讀不到這個檔。") from exc
    if "# netscape" not in text.lower() and chr(9) not in text:
        raise HTTPException(status_code=400, detail="這不是 cookies.txt。請用 Chrome 擴充功能 Get cookies.txt LOCALLY 匯出。")
    COOKIE_FILE.write_text(text, encoding="utf-8")
    return {"ok": True, **cookie_file_info()}


@app.delete("/api/cookies")
def clear_cookies() -> dict[str, Any]:
    if COOKIE_FILE.exists():
        COOKIE_FILE.unlink()
    return {"ok": True, **cookie_file_info()}


@app.get("/api/download-dir")
def get_download_dir() -> dict[str, Any]:
    return download_dir_info()


@app.post("/api/download-dir/create")
def create_download_dir() -> dict[str, Any]:
    expected = (Path.home() / "LumenBox-DL").resolve()
    if DOWNLOAD_DIR.resolve() != expected:
        raise HTTPException(status_code=400, detail="無法建立此資料夾。")
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return {"ok": True, **download_dir_info()}


@app.post("/api/parse")
def parse_url(body: UrlBody) -> dict[str, Any]:
    url = extract_media_url(body.url) or ""
    if not url:
        raise HTTPException(status_code=400, detail="請貼上媒體網址，或整段含連結的分享文字。")
    platform = detect_platform(url)
    if not platform:
        raise HTTPException(
            status_code=400,
            detail="不支援此網站。目前僅支援 YouTube、Bilibili、X、Threads、TikTok、抖音、Instagram、小紅書、Facebook。",
        )
    if is_probably_playlist(url):
        raise HTTPException(status_code=400, detail="目前版本不支援播放清單，請貼上單一影片或貼文連結。")

    opts = base_ydl_opts()
    attach_browser_cookies(opts, body.cookies_browser)
    opts["skip_download"] = True
    if platform in CAROUSEL_PLATFORMS:
        opts["noplaylist"] = False
    url = resolve_platform_url(url, platform, opts)
    try:
        info = extract_info_with_retry(url, opts, attempts=3 if platform in {"facebook", "douyin"} else 1)
    except (DownloadError, ExtractorError) as exc:
        raise HTTPException(status_code=422, detail=translate_error(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=translate_error(exc)) from exc

    if not info:
        raise HTTPException(status_code=422, detail="無法取得此內容的資訊。")
    if is_probably_playlist(url, info):
        raise HTTPException(status_code=400, detail="目前版本不支援播放清單，請貼上單一影片或貼文連結。")

    clip_count = 1
    if info.get("_type") in {"playlist", "multi_video"}:
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise HTTPException(status_code=422, detail="無法取得此內容的資訊。")
        clip_count = len(entries)
        first = entries[0]
        title = info.get("title") or first.get("title") or "未命名"
        uploader = first.get("uploader") or info.get("uploader") or first.get("uploader_id") or "未知"
        durations = [e.get("duration") for e in entries if e.get("duration")]
        duration = sum(int(d) for d in durations) if durations else first.get("duration")
        thumbnail = pick_thumbnail(first)
        webpage_url = info.get("webpage_url") or first.get("webpage_url") or url
        is_live = any(bool(e.get("is_live")) for e in entries)
        clips = [_clip_from_entry(e, i) for i, e in enumerate(entries, 1)]
    else:
        title = info.get("title") or "未命名"
        uploader = (
            info.get("uploader")
            or info.get("channel")
            or info.get("creator")
            or info.get("uploader_id")
            or "未知"
        )
        duration = info.get("duration")
        thumbnail = pick_thumbnail(info)
        webpage_url = info.get("webpage_url") or url
        is_live = bool(info.get("is_live"))
        clips = [_clip_from_entry(info, 1)]
        if clips[0]["kind"] == "image" and (
            not title
            or title.startswith("Threads video")
            or title.startswith("Video by")
            or title.startswith("Post by")
            or title.startswith("TikTok video")
        ):
            title = clips[0]["title"]

    image_count = sum(1 for c in clips if c.get("kind") == "image")
    video_count = sum(1 for c in clips if c.get("kind") != "image")
    if image_count and not video_count:
        duration_text = clips[0]["duration_text"] if clips else "圖片"
    else:
        duration_text = format_duration(duration) or "—"

    return {
        "ok": True,
        "platform": platform,
        "platform_label": PLATFORM_LABELS[platform],
        "title": title,
        "uploader": uploader,
        "duration": duration,
        "duration_text": duration_text,
        "thumbnail": thumbnail,
        "webpage_url": webpage_url,
        "is_live": is_live,
        "clip_count": clip_count,
        "image_count": image_count,
        "video_count": video_count,
        "clips": clips,
    }


@app.post("/api/download")
def start_download(body: DownloadBody) -> dict[str, Any]:
    url = extract_media_url(body.url) or ""
    quality = body.quality if body.quality in QUALITY_FORMATS else "best"
    if not url:
        raise HTTPException(status_code=400, detail="請貼上媒體網址，或整段含連結的分享文字。")
    platform = detect_platform(url)
    if not platform:
        raise HTTPException(
            status_code=400,
            detail="不支援此網站。目前僅支援 YouTube、Bilibili、X、Threads、TikTok、抖音、Instagram、小紅書、Facebook。",
        )
    if is_probably_playlist(url):
        raise HTTPException(status_code=400, detail="目前版本不支援播放清單，請貼上單一影片或貼文連結。")
    if not DOWNLOAD_DIR.is_dir():
        raise HTTPException(status_code=400, detail="請先建立資料夾後再下載。")

    items = None
    if body.items:
        items = sorted({i for i in body.items if isinstance(i, int) and i >= 1})
        if not items:
            raise HTTPException(status_code=400, detail="請至少選一項。")
        if len(items) > 30:
            raise HTTPException(status_code=400, detail="一次最多選 30 項。")

    if quality == "audio" and platform in CAROUSEL_PLATFORMS:
        opts = base_ydl_opts()
        attach_browser_cookies(opts, body.cookies_browser)
        opts["skip_download"] = True
        opts["noplaylist"] = False
        try:
            peek_url = resolve_platform_url(url, platform, opts)
            peek = extract_info_with_retry(peek_url, opts, attempts=2 if platform in {"facebook", "douyin"} else 1)
        except Exception:
            peek = None
        if peek:
            entries = _info_entries(peek)
            chosen = entries
            if items:
                chosen = [entries[i - 1] for i in items if 1 <= i <= len(entries)]
            if chosen and all(_entry_kind(e) == "image" for e in chosen):
                raise HTTPException(status_code=400, detail="這些是圖片，無法轉成 MP3。")

    job_id = uuid.uuid4().hex
    job = Job(job_id, url, quality, platform, items=items, cookies_browser=body.cookies_browser)
    if body.title:
        job.title = body.title.strip()[:120]
    with JOBS_LOCK:
        JOBS[job_id] = job
    t = threading.Thread(target=_run_download, args=(job,), daemon=True, name=f"dl-{job_id[:8]}")
    t.start()
    return {"ok": True, "job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到此下載任務。")
    return job.snapshot()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到此下載任務。")
    job.request_cancel()
    return job.snapshot()


@app.post("/api/jobs/{job_id}/reveal")
def reveal_job(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job or job.status != "done" or not job.filepath:
        raise HTTPException(status_code=404, detail="檔案尚未就緒或不存在。")
    if not DOWNLOAD_DIR.is_dir():
        raise HTTPException(status_code=404, detail="檔案不存在。")
    path = job.filepath
    if not path.exists() or not path.resolve().is_relative_to(DOWNLOAD_DIR.resolve()):
        raise HTTPException(status_code=404, detail="檔案不存在。")
    reveal_in_file_manager(path)
    return {"ok": True}


def reveal_in_file_manager(path: Path) -> None:
    """Open the download in Finder (macOS), Explorer (Windows), or the folder (Linux)."""
    target = str(path.resolve())
    if sys.platform == "win32":
        if path.is_dir():
            subprocess.run(["explorer", target], check=False)
        else:
            subprocess.run(["explorer", "/select,", target], check=False)
        return
    if sys.platform == "darwin":
        if path.is_dir():
            subprocess.run(["open", target], check=False)
        else:
            subprocess.run(["open", "-R", target], check=False)
        return
    folder = str(path if path.is_dir() else path.parent)
    subprocess.run(["xdg-open", folder], check=False)


@app.get("/api/files/{job_id}")
def fetch_file(job_id: str) -> FileResponse:
    job = JOBS.get(job_id)
    if not job or job.status != "done" or not job.filepath:
        raise HTTPException(status_code=404, detail="檔案尚未就緒或不存在。")
    if not DOWNLOAD_DIR.is_dir():
        raise HTTPException(status_code=404, detail="檔案不存在。")
    path = job.filepath
    if not path.exists() or not path.resolve().is_relative_to(DOWNLOAD_DIR.resolve()):
        raise HTTPException(status_code=404, detail="檔案不存在。")
    return FileResponse(
        path,
        filename=job.filename or path.name,
        media_type="application/octet-stream",
    )


# FastAPI HTTPException.detail is already a string; the frontend reads `detail`.
# Provide a consistent JSON shape for unexpected errors.


@app.exception_handler(HTTPException)
async def http_exc_handler(request, exc: HTTPException):  # type: ignore[no-untyped-def]
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=exc.status_code, content={"ok": False, "detail": exc.detail})
