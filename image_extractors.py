"""Runtime patches so Instagram, X, Xiaohongshu, TikTok, and Douyin expose stills as formats.

Do not edit site-packages. Same approach as threads_media.py: monkey-patch the
live extractor classes after import. Image formats set acodec=none and leave
vcodec unset so yt-dlp's `best` will select them (vcodec=none+acodec=none is a
storyboard and is skipped).
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from yt_dlp.utils import ExtractorError, int_or_none, update_url_query, url_or_none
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
    query = urlparse(url).query.lower()
    if "format=png" in query or ".png" in path:
        return "png"
    if "format=webp" in query or ".webp" in path:
        return "webp"
    if "format=heic" in query:
        return "heic"
    return "jpg"


def _image_fmt(url: str, width=None, height=None, format_id=None, referer=None) -> dict:
    fmt = {
        "url": url,
        "format_id": format_id or (f"img-{width}" if width else "img"),
        "ext": _ext_from_url(url),
        "width": int_or_none(width),
        "height": int_or_none(height),
        "acodec": "none",
    }
    if referer:
        fmt["http_headers"] = {"Referer": referer}
    return fmt


def _dedupe_image_formats(formats: list[dict]) -> list[dict]:
    best: dict[str, dict] = {}
    extras: list[dict] = []
    for fmt in formats:
        url = fmt.get("url") or ""
        path = url.split("?")[0]
        if not path:
            extras.append(fmt)
            continue
        area = (fmt.get("width") or 0) * (fmt.get("height") or 0)
        prev = best.get(path)
        if prev is None or area > (prev.get("width") or 0) * (prev.get("height") or 0):
            best[path] = fmt
    out = list(best.values()) + extras
    seen_ids: set[str] = set()
    for i, fmt in enumerate(out):
        fid = fmt.get("format_id") or f"img-{i}"
        if fid in seen_ids:
            fid = f"{fid}-{i}"
            fmt["format_id"] = fid
        seen_ids.add(fid)
    return out


def _best_image(formats: list[dict]) -> dict | None:
    image_fmts = [f for f in formats if (f.get("ext") or "").lower() in _IMAGE_EXTS]
    if not image_fmts:
        return None
    return max(image_fmts, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0))


def _stamp_image_entry(entry: dict) -> dict:
    formats = entry.get("formats") or []
    best = _best_image(formats)
    if not best:
        return entry
    if len(formats) == len([f for f in formats if (f.get("ext") or "").lower() in _IMAGE_EXTS]):
        entry["ext"] = best.get("ext") or "jpg"
        if best.get("width"):
            entry["width"] = best["width"]
        if best.get("height"):
            entry["height"] = best["height"]
    return entry


# ---------------------------------------------------------------------------
# X / Twitter
# ---------------------------------------------------------------------------

def _x_photo_formats(media: dict) -> list[dict]:
    media_url = url_or_none(media.get("media_url_https") or media.get("media_url"))
    if not media_url:
        return []
    orig_info = media.get("original_info") or {}
    fallback_w = int_or_none(orig_info.get("width"))
    fallback_h = int_or_none(orig_info.get("height"))
    formats = []
    sizes = dict(media.get("sizes") or {})
    if "orig" not in sizes:
        sizes["orig"] = {"w": fallback_w, "h": fallback_h}
    for name, size in sizes.items():
        if not isinstance(size, dict):
            continue
        w = int_or_none(size.get("w") or size.get("width")) or fallback_w
        h = int_or_none(size.get("h") or size.get("height")) or fallback_h
        url = update_url_query(media_url, {"name": name})
        formats.append(_image_fmt(url, w, h, format_id=f"img-{name}", referer="https://x.com/"))
    if not formats:
        formats.append(_image_fmt(
            update_url_query(media_url, {"name": "orig"}),
            fallback_w, fallback_h, format_id="img-orig", referer="https://x.com/",
        ))
    return _dedupe_image_formats(formats)


def _x_video_entry(ie, media, twid: str) -> dict:
    media_id = traverse_obj(media, "id_str", "id", expected_type=str)
    formats = []
    subtitles = {}
    for variant in traverse_obj(media, ("video_info", "variants", ...)) or []:
        fmts, subs = ie._extract_variant_formats(variant, twid)
        subtitles = ie._merge_subtitles(subtitles, subs)
        formats.extend(fmts)
    thumbnails = []
    media_url = media.get("media_url_https") or media.get("media_url")
    if media_url:
        for name, size in (media.get("sizes") or {}).items():
            if not isinstance(size, dict):
                continue
            thumbnails.append({
                "id": name,
                "url": update_url_query(media_url, {"name": name}),
                "width": int_or_none(size.get("w") or size.get("width")),
                "height": int_or_none(size.get("h") or size.get("height")),
            })
        thumbnails.append({
            "id": "orig",
            "url": update_url_query(media_url, {"name": "orig"}),
            "width": int_or_none(traverse_obj(media, ("original_info", "width"))),
            "height": int_or_none(traverse_obj(media, ("original_info", "height"))),
        })
    return {
        "id": media_id,
        "formats": formats,
        "subtitles": subtitles,
        "thumbnails": thumbnails,
        "duration": float(int_or_none(traverse_obj(media, ("video_info", "duration_millis"))) or 0) / 1000 or None,
        "_format_sort_fields": ("res", "proto:m3u8", "br", "size"),
    }


def _x_media_entry(ie, media, twid: str) -> dict | None:
    if not isinstance(media, dict):
        return None
    if media.get("type") == "photo":
        formats = _x_photo_formats(media)
        if not formats:
            return None
        best = _best_image(formats)
        media_id = traverse_obj(media, "id_str", "id", expected_type=str)
        entry = {
            "id": media_id or twid,
            "formats": formats,
            "thumbnails": [{"id": f.get("format_id"), "url": f["url"],
                            "width": f.get("width"), "height": f.get("height")}
                           for f in formats],
            "ext": (best or {}).get("ext") or "jpg",
            "width": (best or {}).get("width"),
            "height": (best or {}).get("height"),
        }
        return entry
    entry = _x_video_entry(ie, media, twid)
    if not entry.get("formats"):
        return None
    return entry


def _patch_twitter() -> None:
    from yt_dlp.extractor.twitter import TwitterIE
    from yt_dlp.utils import format_field, make_archive_id, truncate_string, unified_timestamp
    import re

    orig = TwitterIE._real_extract

    def _real_extract(self, url):
        twid, selected_index = self._match_valid_url(url).group("id", "index")
        status = self._extract_status(twid)

        media_items = traverse_obj(status, (
            (None, "quoted_status"), "extended_entities", "media", ..., {dict},
        )) or []
        has_photo = any(m.get("type") == "photo" for m in media_items)
        if not has_photo:
            return orig(self, url)

        title = description = traverse_obj(
            status, (("full_text", "text"), {lambda x: x.replace("\n", " ")}), get_all=False,
        ) or ""
        title = truncate_string(re.sub(r"\s+(https?://[^ ]+)", "", title), left=72)
        user = status.get("user") or {}
        uploader = user.get("name")
        if uploader:
            title = f"{uploader} - {title}"
        uploader_id = user.get("screen_name")
        info = {
            "id": twid,
            "title": title,
            "description": description,
            "uploader": uploader,
            "timestamp": unified_timestamp(status.get("created_at")),
            "channel_id": str(status.get("user_id_str") or user.get("id_str") or "") or None,
            "uploader_id": uploader_id,
            "uploader_url": format_field(uploader_id, None, "https://twitter.com/%s"),
            "like_count": int_or_none(status.get("favorite_count")),
            "repost_count": int_or_none(status.get("retweet_count")),
            "comment_count": int_or_none(status.get("reply_count")),
            "age_limit": 18 if status.get("possibly_sensitive") else 0,
            "tags": traverse_obj(status, ("entities", "hashtags", ..., "text")),
        }

        if selected_index and not self._yes_playlist(
            twid, selected_index, video_label="URL-specified video number",
        ):
            desired = traverse_obj(status, (
                (None, "quoted_status"), "extended_entities", "media",
                int(selected_index) - 1, {dict},
            ), get_all=False)
            if not desired:
                raise ExtractorError(f"Media #{selected_index} is unavailable", expected=True)
            data = _x_media_entry(self, desired, twid)
            if not data:
                raise ExtractorError(f"Media #{selected_index} has no downloadable video or image", expected=True)
            return {**info, **data, "display_id": twid}

        entries = []
        for media in media_items:
            data = _x_media_entry(self, media, twid)
            if data:
                entries.append({**info, **data, "display_id": twid})

        if not entries:
            return orig(self, url)

        entries[0]["_old_archive_ids"] = [make_archive_id(self, twid)]
        if len(entries) == 1:
            return entries[0]
        for index, entry in enumerate(entries, 1):
            entry["title"] = f"{title} #{index}"
        return self.playlist_result(entries, **info)

    TwitterIE._real_extract = _real_extract


# ---------------------------------------------------------------------------
# Instagram
# ---------------------------------------------------------------------------

def _ig_image_formats(product_media: dict) -> list[dict]:
    formats = []
    candidates = traverse_obj(product_media, ("image_versions2", "candidates")) or []
    fallback_w = int_or_none(product_media.get("original_width"))
    fallback_h = int_or_none(product_media.get("original_height"))
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        url = url_or_none(cand.get("url"))
        if not url:
            continue
        formats.append(_image_fmt(
            url,
            int_or_none(cand.get("width")) or fallback_w,
            int_or_none(cand.get("height")) or fallback_h,
            format_id=f"img-{cand.get('width') or len(formats)}",
            referer="https://www.instagram.com/",
        ))
    for key in ("display_uri", "display_url", "thumbnail_url"):
        url = url_or_none(product_media.get(key))
        if url:
            formats.append(_image_fmt(
                url, fallback_w, fallback_h,
                format_id=f"img-{key}",
                referer="https://www.instagram.com/",
            ))
    return _dedupe_image_formats(formats)


def _patch_instagram() -> None:
    from yt_dlp.extractor.instagram import InstagramBaseIE, InstagramIE

    orig_media = InstagramBaseIE._extract_product_media
    orig_extract = InstagramIE._real_extract

    def _extract_product_media(self, product_media):
        result = orig_media(self, product_media)
        formats = result.get("formats") or []
        if formats:
            return result
        image_fmts = _ig_image_formats(product_media)
        if not image_fmts:
            return result
        result["formats"] = image_fmts
        return _stamp_image_entry(result)

    def _real_extract(self, url):
        info = orig_extract(self, url)
        if not info:
            return info
        if info.get("_type") == "playlist":
            kept = []
            for entry in info.get("entries") or []:
                if not entry:
                    continue
                if not (entry.get("formats") or entry.get("url")):
                    continue
                kept.append(_stamp_image_entry(entry))
            info["entries"] = kept
            if not kept:
                raise ExtractorError("此則沒有可下載的影片或圖片", expected=True)
            return info
        if not info.get("formats"):
            raise ExtractorError("There is no video or image in this post", expected=True)
        return _stamp_image_entry(info)

    InstagramBaseIE._extract_product_media = _extract_product_media
    InstagramIE._real_extract = _real_extract


# ---------------------------------------------------------------------------
# 小紅書
# ---------------------------------------------------------------------------

def _xhs_image_urls(image_info: dict) -> list[tuple[str, int | None, int | None]]:
    width = int_or_none(image_info.get("width"))
    height = int_or_none(image_info.get("height"))
    found: list[tuple[str, int | None, int | None]] = []
    for key in ("urlDefault", "urlPre", "url", "urlPrv"):
        url = url_or_none(image_info.get(key))
        if url:
            found.append((url, width, height))
    for item in image_info.get("infoList") or []:
        if not isinstance(item, dict):
            continue
        url = url_or_none(item.get("url"))
        if url:
            found.append((
                url,
                int_or_none(item.get("width")) or width,
                int_or_none(item.get("height")) or height,
            ))
    return found


def _patch_xiaohongshu() -> None:
    from yt_dlp.extractor.xiaohongshu import XiaoHongShuIE
    from yt_dlp.utils import float_or_none, js_to_json, urlhandle_detect_ext

    def _real_extract(self, url):
        display_id = self._match_id(url)
        webpage = self._download_webpage(url, display_id)
        initial_state = self._search_json(
            r"window\.__INITIAL_STATE__\s*=", webpage, "initial state",
            display_id, transform_source=js_to_json,
        )
        note_info = traverse_obj(initial_state, ("note", "noteDetailMap", display_id, "note"))
        video_info = traverse_obj(note_info, ("video", "media", "stream", ..., ...))

        formats = []
        for info in video_info or []:
            format_info = traverse_obj(info, {
                "fps": ("fps", {int_or_none}),
                "width": ("width", {int_or_none}),
                "height": ("height", {int_or_none}),
                "vcodec": ("videoCodec", {str}),
                "acodec": ("audioCodec", {str}),
                "abr": ("audioBitrate", {int_or_none(scale=1000)}),
                "vbr": ("videoBitrate", {int_or_none(scale=1000)}),
                "audio_channels": ("audioChannels", {int_or_none}),
                "tbr": ("avgBitrate", {int_or_none(scale=1000)}),
                "format": ("qualityType", {str}),
                "filesize": ("size", {int_or_none}),
                "duration": ("duration", {float_or_none(scale=1000)}),
            })
            formats.extend(traverse_obj(info, (("masterUrl", ("backupUrls", ...)), {
                lambda u: url_or_none(u) and {"url": u, **format_info}})))

        if origin_key := traverse_obj(note_info, ("video", "consumer", "originVideoKey", {str})):
            urlh = self._request_webpage(
                f"https://sns-video-bd.xhscdn.com/{origin_key}", display_id,
                "Checking original video availability", "Original video is not available",
                fatal=False,
            )
            if urlh:
                formats.append({
                    "format_id": "direct",
                    "ext": urlhandle_detect_ext(urlh, default="mp4"),
                    "filesize": int_or_none(urlh.get_header("Content-Length")),
                    "url": urlh.url,
                    "quality": 1,
                })

        common = {
            "title": self._html_search_meta(["og:title"], webpage, default=None),
            **traverse_obj(note_info, {
                "title": ("title", {str}),
                "description": ("desc", {str}),
                "tags": ("tagList", ..., "name", {str}),
                "uploader_id": ("user", "userId", {str}),
            }),
        }
        title = common.get("title") or display_id

        image_entries = []
        for idx, image_info in enumerate(traverse_obj(note_info, ("imageList", ...)) or [], 1):
            img_fmts = []
            for img_url, w, h in _xhs_image_urls(image_info):
                img_fmts.append(_image_fmt(
                    img_url, w, h,
                    format_id=f"img-{w or idx}",
                    referer="https://www.xiaohongshu.com/",
                ))
            img_fmts = _dedupe_image_formats(img_fmts)
            if not img_fmts:
                continue
            best = _best_image(img_fmts)
            image_entries.append(_stamp_image_entry({
                "id": f"{display_id}_{idx}",
                "title": f"{title} (part {idx})",
                "formats": img_fmts,
                "thumbnails": [{"url": f["url"], "width": f.get("width"), "height": f.get("height")}
                               for f in img_fmts],
                "ext": (best or {}).get("ext") or "jpg",
                "width": (best or {}).get("width"),
                "height": (best or {}).get("height"),
                **{k: v for k, v in common.items() if k != "title"},
            }))

        # Video notes stay video. 图文 notes become N image clips.
        if formats:
            thumbnails = []
            for image_info in traverse_obj(note_info, ("imageList", ...)) or []:
                thumb_info = traverse_obj(image_info, {
                    "height": ("height", {int_or_none}),
                    "width": ("width", {int_or_none}),
                })
                for thumb_url in traverse_obj(image_info, (("urlDefault", "urlPre"), {url_or_none})):
                    thumbnails.append({"url": thumb_url, **thumb_info})
            return {
                "id": display_id,
                "formats": formats,
                "thumbnails": thumbnails,
                **common,
            }

        if not image_entries:
            raise ExtractorError("此則沒有可下載的影片或圖片", expected=True)
        if len(image_entries) == 1:
            image_entries[0]["id"] = display_id
            image_entries[0]["title"] = title
            return image_entries[0]
        return self.playlist_result(
            image_entries, playlist_id=display_id, playlist_title=title,
            playlist_description=common.get("description"), multi_video=True,
        )

    # Accept both www and bare host; short links redirect into this pattern.
    _xhs_url = r"https?://(?:www\.)?xiaohongshu\.com/(?:explore|discovery/item)/(?P<id>[\da-f]+)"
    _set_valid_url(XiaoHongShuIE, _xhs_url)
    _patch_lazy_valid_url("XiaoHongShuIE", _xhs_url)
    XiaoHongShuIE._real_extract = _real_extract


# ---------------------------------------------------------------------------
# TikTok
# ---------------------------------------------------------------------------

def _tiktok_images(aweme_detail: dict) -> list[dict]:
    images = traverse_obj(aweme_detail, ("imagePost", "images", ...)) or []
    if images:
        return [img for img in images if isinstance(img, dict)]
    images = traverse_obj(aweme_detail, ("image_post_info", "images", ...)) or []
    if images:
        return [img for img in images if isinstance(img, dict)]
    # Douyin notes sometimes put stills on the aweme itself.
    images = traverse_obj(aweme_detail, ("images", ...)) or []
    return [img for img in images if isinstance(img, dict)]


def _tiktok_image_formats(image: dict, referer: str | None) -> list[dict]:
    urls: list[tuple[str, int | None, int | None]] = []
    width = int_or_none(image.get("imageWidth") or image.get("width"))
    height = int_or_none(image.get("imageHeight") or image.get("height"))

    for url in traverse_obj(image, ("imageURL", "urlList", ..., {url_or_none})) or []:
        urls.append((url, width, height))

    # Douyin notes: stills sit on the image object itself (url_list = no watermark).
    for url in traverse_obj(image, ("url_list", ..., {url_or_none})) or []:
        urls.append((url, width, height))

    for key in ("display_image", "owner_watermark_image", "thumbnail"):
        block = image.get(key) or {}
        if not isinstance(block, dict):
            continue
        w = int_or_none(block.get("width")) or width
        h = int_or_none(block.get("height")) or height
        for url in traverse_obj(block, ("url_list", ..., {url_or_none})) or []:
            urls.append((url, w, h))

    formats = [
        _image_fmt(url, w, h, format_id=f"img-{w or i}", referer=referer)
        for i, (url, w, h) in enumerate(urls)
    ]
    return _dedupe_image_formats(formats)


def _tiktok_playlist(ie, base: dict, images: list[dict], video_id: str, referer: str | None):
    entries = []
    title = base.get("title") or f"TikTok {video_id}"
    for idx, image in enumerate(images, 1):
        fmts = _tiktok_image_formats(image, referer)
        if not fmts:
            continue
        best = _best_image(fmts)
        entry = {
            **{k: v for k, v in base.items() if k not in {"formats", "duration", "ext", "url"}},
            "id": f"{video_id}_{idx}",
            "title": f"{title} (part {idx})",
            "formats": fmts,
            "ext": (best or {}).get("ext") or "jpg",
            "width": (best or {}).get("width"),
            "height": (best or {}).get("height"),
            "duration": None,
            "thumbnails": [{"url": f["url"], "width": f.get("width"), "height": f.get("height")}
                           for f in fmts],
        }
        entries.append(_stamp_image_entry(entry))
    if not entries:
        return None
    if len(entries) == 1:
        entries[0]["id"] = video_id
        entries[0]["title"] = title
        return entries[0]
    return ie.playlist_result(
        entries, playlist_id=video_id, playlist_title=title,
        playlist_description=base.get("description"), multi_video=True,
    )



_IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 "
    "Mobile/15E148 Safari/604.1"
)


def _douyin_note_from_share(ie, note_id: str):
    """www.douyin.com/aweme/v1/web/aweme/detail/ returns images_base for notes.

    The mobile share page still embeds the stills in window._ROUTER_DATA.
    """
    import json
    import re

    html = ie._download_webpage(
        f"https://m.douyin.com/share/note/{note_id}",
        note_id,
        "Downloading Douyin note page",
        headers={
            "User-Agent": _IPHONE_UA,
            "Referer": "https://www.douyin.com/",
        },
    )
    found = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.+?\})\s*;?\s*</script>", html, re.S)
    if not found:
        return None
    try:
        data = json.loads(found.group(1))
    except json.JSONDecodeError:
        return None
    item = None
    loader = (data or {}).get("loaderData") or {}
    for page in loader.values():
        if not isinstance(page, dict):
            continue
        res = page.get("videoInfoRes") or {}
        items = res.get("item_list") or []
        if items and isinstance(items[0], dict):
            item = items[0]
            break
    if not item:
        return None
    images = [img for img in (item.get("images") or []) if isinstance(img, dict)]
    if not images:
        return None
    author = item.get("author") or {}
    title = (item.get("desc") or "").replace("\n", " ").strip() or f"抖音圖文 {note_id}"
    base = {
        "id": note_id,
        "title": title,
        "description": item.get("desc"),
        "uploader": author.get("nickname"),
        "uploader_id": author.get("unique_id") or author.get("short_id"),
        "channel_id": author.get("sec_uid"),
        "webpage_url": f"https://www.douyin.com/note/{note_id}",
    }
    return _tiktok_playlist(ie, base, images, note_id, "https://www.douyin.com/")


def _patch_tiktok() -> None:
    from yt_dlp.extractor.tiktok import TikTokBaseIE, TikTokIE

    orig_web = TikTokBaseIE._parse_aweme_video_web
    orig_app = TikTokBaseIE._parse_aweme_video_app

    def _parse_aweme_video_web(self, aweme_detail, webpage_url, video_id, extract_flat=False):
        info = orig_web(self, aweme_detail, webpage_url, video_id, extract_flat=extract_flat)
        if extract_flat:
            return info
        images = _tiktok_images(aweme_detail)
        if not images:
            return info
        converted = _tiktok_playlist(self, info, images, video_id, webpage_url)
        return converted or info

    def _parse_aweme_video_app(self, aweme_detail):
        info = orig_app(self, aweme_detail)
        images = _tiktok_images(aweme_detail)
        if not images:
            return info
        converted = _tiktok_playlist(self, info, images, info.get("id") or aweme_detail.get("aweme_id"), None)
        return converted or info

    _tt_url = r"https?://www\.tiktok\.com/(?:embed|@(?P<user_id>[\w\.-]+)?/(?:video|photo))/(?P<id>\d+)"
    _set_valid_url(TikTokIE, _tt_url)
    _patch_lazy_valid_url("TikTokIE", _tt_url)
    TikTokBaseIE._parse_aweme_video_web = _parse_aweme_video_web
    TikTokBaseIE._parse_aweme_video_app = _parse_aweme_video_app

    from yt_dlp.extractor.tiktok import DouyinIE
    _dy_url = r"https?://(?:www\.)?douyin\.com/(?:video|note)/(?P<id>\d+)"
    _set_valid_url(DouyinIE, _dy_url)
    _patch_lazy_valid_url("DouyinIE", _dy_url)

    orig_dy = DouyinIE._real_extract

    def _douyin_real_extract(self, url):
        video_id = self._match_id(url)
        if "/note/" in url:
            note = _douyin_note_from_share(self, video_id)
            if note:
                return note
        return orig_dy(self, url)

    DouyinIE._real_extract = _douyin_real_extract


def _set_valid_url(cls, pattern: str) -> None:
    cls._VALID_URL = pattern
    if "_VALID_URL_RE" in cls.__dict__:
        delattr(cls, "_VALID_URL_RE")


def _patch_lazy_valid_url(name: str, pattern: str) -> None:
    """YoutubeDL matches URLs on the lazy stub, not the imported real class."""
    try:
        from yt_dlp.extractor import lazy_extractors
        cls = getattr(lazy_extractors, name, None)
        if cls is not None:
            _set_valid_url(cls, pattern)
    except Exception:
        pass


def apply_image_extractor_patches() -> bool:
    """Patch IG / X / XHS / TikTok / Douyin in-process. Safe to call more than once."""
    global _PATCHED
    if _PATCHED:
        return True
    _patch_twitter()
    _patch_instagram()
    _patch_xiaohongshu()
    _patch_tiktok()
    _PATCHED = True
    return True
