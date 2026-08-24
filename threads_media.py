"""Runtime patch for yt-dlp-threads: expose image_versions2 as downloadable formats.

Do not edit site-packages. Pip upgrades wipe that tree; this module monkey-patches
ThreadsIE on import so Lumenbox can download image-only posts and carousel stills.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from yt_dlp.utils import ExtractorError, int_or_none, url_or_none
from yt_dlp.utils.traversal import traverse_obj

_IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "webp", "gif", "heic"})
_PATCHED = False


def _ext_from_url(url: str) -> str:
    path = urlparse(url).path.lower()
    ext = os.path.splitext(path)[1].lstrip(".")
    if ext == "jpeg":
        return "jpg"
    if ext in _IMAGE_EXTS:
        return ext
    if ".webp" in path:
        return "webp"
    if ".png" in path:
        return "png"
    return "jpg"


def _image_formats(media: dict) -> list[dict]:
    formats: list[dict] = []
    candidates = traverse_obj(media, ("image_versions2", "candidates")) or []
    fallback_w = int_or_none(media.get("original_width"))
    fallback_h = int_or_none(media.get("original_height"))
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        url = url_or_none(cand.get("url"))
        if not url:
            continue
        path = url.split("?")[0]
        width = int_or_none(cand.get("width")) or fallback_w
        height = int_or_none(cand.get("height")) or fallback_h
        area = (width or 0) * (height or 0)
        # Same CDN path, different stp= sizes: keep the largest, not the first.
        existing = next((f for f in formats if f["_path"] == path), None)
        if existing:
            if area > (existing.get("width") or 0) * (existing.get("height") or 0):
                existing.update({
                    "url": url,
                    "format_id": f"img-{width}" if width else existing["format_id"],
                    "width": width,
                    "height": height,
                    "ext": _ext_from_url(url),
                })
            continue
        fid = f"img-{width}" if width else f"img-{len(formats)}"
        if any(f.get("format_id") == fid for f in formats):
            fid = f"{fid}-{len(formats)}"
        formats.append({
            "url": url,
            "format_id": fid,
            "ext": _ext_from_url(url),
            "width": width,
            "height": height,
            "acodec": "none",
            # Leave vcodec unset. vcodec=none+acodec=none is treated as a
            # storyboard and yt-dlp's `best` will not select it.
            "http_headers": {"Referer": "https://www.threads.com/"},
            "_path": path,
        })
    for fmt in formats:
        fmt.pop("_path", None)
    return formats


def apply_threads_image_patch() -> bool:
    """Patch ThreadsIE in-process. Safe to call more than once.

    yt-dlp's first plugin load re-execs the extractor module and replaces
    ThreadsIE. Load plugins first so we patch the class YoutubeDL will use.
    """
    global _PATCHED
    if _PATCHED:
        return True
    try:
        from yt_dlp.plugins import all_plugins_loaded, load_all_plugins
        if not getattr(all_plugins_loaded, "value", False):
            load_all_plugins()
    except Exception:
        pass
    try:
        from yt_dlp_plugins.extractor import threads as threads_mod
        from yt_dlp_plugins.extractor.threads import ThreadsIE
    except ImportError:
        return False

    orig_formats = ThreadsIE._formats_from_media
    orig_media_entry = ThreadsIE._media_entry

    def _formats_from_media(self, media, video_id):
        formats = orig_formats(self, media, video_id)
        if formats:
            return formats
        return _image_formats(media)

    def _media_entry(self, media, item_id):
        entry = orig_media_entry(self, media, item_id)
        if not entry:
            return None
        formats = entry.get("formats") or []
        image_fmts = [
            f for f in formats
            if (f.get("ext") or "").lower() in _IMAGE_EXTS
        ]
        if image_fmts and len(image_fmts) == len(formats):
            best = max(
                image_fmts,
                key=lambda f: (f.get("width") or 0) * (f.get("height") or 0),
            )
            entry["ext"] = best.get("ext") or "jpg"
            if best.get("width"):
                entry["width"] = best["width"]
            if best.get("height"):
                entry["height"] = best["height"]
        return entry

    def _real_extract(self, url):
        mobj = self._match_valid_url(url)
        matched_id = mobj.group("id") or mobj.group("share")

        webpage = self._download_webpage(
            url, matched_id, note="Downloading post webpage (crawler UA)",
            headers={"User-Agent": threads_mod._GOOGLEBOT_UA},
        )

        target_code = mobj.group("id")
        if not target_code:
            target_code = self._search_regex(
                r"/post/([\w-]+)",
                self._og_search_property("url", webpage, default="") or "",
                "post id", default=None,
            )

        posts = self._extract_posts(webpage, matched_id)
        if target_code:
            post = next((p for p in posts if p.get("code") == target_code), None)
            if post is None:
                raise ExtractorError(
                    f'Post "{target_code}" was not found in the page data. It may be '
                    "deleted, private, login-gated, or Threads changed its layout.",
                    expected=True,
                )
        else:
            post = next((
                p for p in posts
                if p.get("video_versions")
                or p.get("video_dash_manifest")
                or p.get("image_versions2")
            ), None)
            if post is None:
                raise ExtractorError(
                    "No video or image post found on this page.", expected=True,
                )
            self.report_warning(
                "Could not determine which post this link points to; using the first "
                "media on the page. Pass the canonical @user/post/<id> URL to be sure.",
            )

        video_id = post.get("code") or target_code or matched_id
        user = post.get("user") or {}
        caption = traverse_obj(post, ("caption", "text")) or post.get("accessibility_caption")
        uploader_id = user.get("username") or mobj.group("user")
        common = {
            "description": caption,
            "uploader": user.get("full_name") or uploader_id,
            "uploader_id": uploader_id,
            "uploader_url": f"https://www.threads.com/@{uploader_id}" if uploader_id else None,
            "timestamp": int_or_none(post.get("taken_at")),
            "like_count": int_or_none(post.get("like_count")),
            "webpage_url": url_or_none(post.get("canonical_url")) or url,
        }
        title = (caption or "").split("\n")[0][:72] or (
            f"Threads video by {uploader_id}" if uploader_id else f"Threads video {video_id}"
        )

        carousel = post.get("carousel_media")
        if isinstance(carousel, list) and carousel:
            entries = []
            for idx, item in enumerate(carousel):
                entry = self._media_entry(item, f"{video_id}_{idx + 1}")
                if entry:
                    entry.update(common)
                    entry["title"] = f"{title} (part {idx + 1})"
                    entries.append(entry)
            if not entries:
                raise ExtractorError("此則沒有可下載的影片或圖片", expected=True)
            if len(entries) == 1:
                return entries[0]
            return self.playlist_result(
                entries, playlist_id=video_id, playlist_title=title,
                playlist_description=caption, multi_video=True,
            )

        entry = self._media_entry(post, video_id)
        if entry is None:
            kind = (
                "an image post" if post.get("media_type") == threads_mod._MEDIA_TYPE_IMAGE
                else "a carousel" if post.get("media_type") == threads_mod._MEDIA_TYPE_CAROUSEL
                else "text-only or unsupported"
            )
            raise ExtractorError(
                f'Post "{video_id}" has no downloadable video or image ({kind})',
                expected=True,
            )
        entry.update(common)
        entry["title"] = title
        return entry

    ThreadsIE._formats_from_media = _formats_from_media
    ThreadsIE._media_entry = _media_entry
    ThreadsIE._real_extract = _real_extract
    _PATCHED = True
    return True
