import json
import logging
import os
import re

from . import runner

log = logging.getLogger("probe")

FFPROBE = os.environ.get("FFPROBE", "ffprobe")
MKVMERGE = os.environ.get("MKVMERGE", "mkvmerge")

KEEP_LANGS = ("eng", "en", "und")
VIDEO_EXTENSIONS = (".mkv", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".mov", ".wmv")
NAMED_FORCED = re.compile(r"(?<![a-z0-9])(non|not|no|un)?[\s_.-]*forced(?![a-z0-9])", re.IGNORECASE)

BITSTREAM_SAMPLE_FRAMES = 12
MASTERING_SIDE_DATA = "Mastering display metadata"
CONTENT_LIGHT_SIDE_DATA = "Content light level metadata"
CHROMATICITY_TOLERANCE = 1e-4
LUMINANCE_TOLERANCE = 1e-3
FRAME_RATE_TOLERANCE = 0.01
COLOUR_KEYS = ("color_primaries", "color_transfer", "color_space")
COLOUR_UNSTATED = ("", "unknown", "unspecified", "reserved", "n/a")
HDR_DECLARATIONS = ("mastering_display", "content_light", "dolby_vision")
BITSTREAM_KEY = {
    "mastering_display": "mastering_bitstream",
    "content_light": "content_light_bitstream",
    "dolby_vision": "dv_in_bitstream",
}
MASTERING_KEYS = (
    "red_x", "red_y", "green_x", "green_y", "blue_x", "blue_y",
    "white_point_x", "white_point_y", "min_luminance", "max_luminance",
)

DEPTH_BY_PIX_FMT_SUFFIX = (
    ("12le", 12),
    ("12be", 12),
    ("10le", 10),
    ("10be", 10),
)


class ProbeError(RuntimeError):
    pass


#----- Tool invocation
def _run(cmd, timeout=runner.PROBE_TIMEOUT):
    proc = runner.run(cmd, timeout=timeout)
    return proc.returncode, proc.stdout, proc.stderr


def ffprobe_json(path, extra=None, timeout=runner.PROBE_TIMEOUT):
    cmd = [FFPROBE, "-v", "error", "-of", "json"]
    if extra:
        cmd += list(extra)
    cmd.append(str(path))
    rc, out, err = _run(cmd, timeout=timeout)
    if rc != 0:
        raise ProbeError("ffprobe failed on %s: %s" % (path, (err or "").strip()[-400:]))
    try:
        return json.loads(out)
    except ValueError as exc:
        raise ProbeError("ffprobe returned unparseable JSON for %s: %s" % (path, exc))


def mkvmerge_json(path, timeout=runner.PROBE_TIMEOUT):
    rc, out, err = _run([MKVMERGE, "-J", str(path)], timeout=timeout)
    if rc not in (0, 1):
        raise ProbeError("mkvmerge -J failed on %s: %s" % (path, (out or err or "").strip()[-400:]))
    try:
        return json.loads(out)
    except ValueError as exc:
        raise ProbeError("mkvmerge returned unparseable JSON for %s: %s" % (path, exc))


#----- Pixel format and crop geometry
def bit_depth(pix_fmt):
    pix_fmt = (pix_fmt or "").lower()
    for suffix, depth in DEPTH_BY_PIX_FMT_SUFFIX:
        if pix_fmt.endswith(suffix):
            return depth
    return 8


def cropdetect_limit(depth):
    #----- cropdetect reads limit in the source's native bit depth, not normalised to 8-bit.
    limit = 24 * (2 ** (int(depth) - 8))
    log.debug("cropdetect limit %d for %d-bit source", limit, int(depth))
    return limit


def _ratio(text, default=1.0):
    if not text or text in ("N/A", "0:1", "0/1"):
        return default
    sep = ":" if ":" in text else "/"
    try:
        num, den = text.split(sep, 1)
        num = float(num)
        den = float(den)
    except ValueError:
        return default
    if den == 0:
        return default
    return num / den


#----- Duration
def usable_duration(video, container=None):
    value = _float_or_none((video or {}).get("duration"))
    if value:
        return value
    value = _float_or_none((container or {}).get("container_duration"))
    if value:
        log.debug("video stream reports no duration, using the container figure %.3f", value)
        return value
    return 0.0


def total_frames(video, container=None):
    count = (video or {}).get("frame_count")
    if count:
        return int(count)
    rate = _float_or_none((video or {}).get("frame_rate"))
    duration = usable_duration(video, container)
    if rate and duration:
        return int(round(rate * duration))
    return None


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_cover_art(stream):
    if (stream.get("codec_name") or "").lower() in ("mjpeg", "png", "bmp", "gif"):
        return True
    return bool((stream.get("disposition") or {}).get("attached_pic"))


#----- The single probe pass
class Probe:
    def __init__(self, path, data, container):
        self.path = str(path)
        self.raw = data
        self.container = container

    @property
    def video(self):
        return self.container.get("video")

    def as_dict(self):
        d = dict(self.container)
        d["path"] = self.path
        return d


def probe(path, keep_langs=None, oshash=False, measure=False):
    keep_langs = tuple(keep_langs or KEEP_LANGS)
    log.debug("probing %s", path)
    data = ffprobe_json(
        path, ["-show_streams", "-show_format", "-show_chapters"]
    )
    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    video = None
    cover_art = []
    audio = []
    subtitles = []
    other = []

    for s in streams:
        kind = s.get("codec_type")
        if kind == "video":
            if _is_cover_art(s):
                cover_art.append(_cover_summary(s))
            elif video is None:
                video = _video_summary(s)
            else:
                other.append(_stream_summary(s))
        elif kind == "audio":
            audio.append(_audio_summary(s))
        elif kind == "subtitle":
            subtitles.append(_subtitle_summary(s))
        else:
            other.append(_stream_summary(s))

    if video is None:
        raise ProbeError("no decodable video stream in %s" % path)

    #----- ffprobe's stream entry reports the container's color over the bitstream's, so a value the bitstream states replaces it.
    video["hdr_declared"] = video["hdr"]
    video["colour_declared"] = {key: video.get(key) for key in COLOUR_KEYS}
    video.update(bitstream_hdr(path, video["index"]))
    video.update(video["colour_bitstream"])
    video["hdr"] = _is_hdr(video)
    video["hdr_format"] = _hdr_format(video)
    video["colour_tagged"] = _is_colour_tagged(video)
    #----- ffprobe surfaces the element only when both values are non-zero;  mkvmerge reports it at any value.
    if video["hdr"] and video["content_light"] is None and "matroska" in (fmt.get("format_name") or ""):
        video["content_light"] = _matroska_content_light(path)
    video["hdr_declaration_gap"] = hdr_declaration_gap(video)

    container = {
        "video": video,
        "cover_art": cover_art,
        "audio": audio,
        "subtitles": subtitles,
        "other": other,
        "chapters": len(data.get("chapters") or []),
        "container_duration": _float_or_none(fmt.get("duration")),
        "format_name": fmt.get("format_name"),
        "segment_title": ((fmt.get("tags") or {}).get("title") or "").strip() or None,
        "size_bytes": int(fmt.get("size") or 0) or _size_on_disk(path),
        "oshash": opensubtitles_hash(path) if oshash else None,
        "audio_channels_max": max([a["channels"] for a in audio], default=0),
        "audio_default_count": sum(1 for a in audio if a["default"]),
        "subtitle_default_count": sum(
            1 for s in subtitles if s["default"] and not s["forced"]
        ),
        "subtitle_forced_count": sum(
            1 for s in subtitles
            if s["forced"] and (s["language"] or "und").lower() in keep_langs
        ),
        "subtitle_forced_default_count": sum(
            1 for s in subtitles
            if s["forced"] and s["default"] and (s["language"] or "und").lower() in keep_langs
        ),
        "foreign_tracks": [
            t["language"]
            for t in audio + subtitles
            if (t["language"] or "und").lower() not in keep_langs
        ],
    }
    if measure:
        measure_packets(path, container, keep_langs)
    log.info(
        "probed %s: %s %sx%s, %ss, %d audio, %d subtitle",
        os.path.basename(str(path)), video.get("codec"),
        video.get("display_width"), video.get("display_height"),
        container["container_duration"], len(audio), len(subtitles),
    )
    log.debug(
        "sar %s, bit depth %s, hdr=%s dv=%s, %d chapter(s), foreign %s",
        video.get("sar"), video.get("bit_depth"), video.get("hdr"),
        video.get("dolby_vision"), container["chapters"],
        container["foreign_tracks"] or "none",
    )
    if video.get("hdr_declaration_gap"):
        log.info(
            "%s misdeclares its HDR metadata: container lacks or contradicts %s carried in the bitstream",
            os.path.basename(str(path)), ", ".join(video["hdr_declaration_gap"]),
        )
    return Probe(path, data, container)


def _matroska_content_light(path):
    try:
        tracks = mkvmerge_json(path).get("tracks") or []
    except ProbeError as exc:
        log.debug("mkvmerge could not read %s: %s", path, exc)
        return None
    for track in tracks:
        if track.get("type") != "video":
            continue
        props = track.get("properties") or {}
        if "max_content_light" in props and "max_frame_light" in props:
            return _content_light_from(
                {"max_content": props["max_content_light"], "max_average": props["max_frame_light"]}
            )
        return None
    return None


#----- OpenSubtitles hash:  size plus the first and last 64 KiB as little-endian words, modulo 2^64.
OSHASH_CHUNK = 65536


def opensubtitles_hash(path):
    try:
        size = os.path.getsize(path)
        total = size
        with open(path, "rb") as fh:
            head = fh.read(OSHASH_CHUNK)
            if size > OSHASH_CHUNK:
                fh.seek(max(0, size - OSHASH_CHUNK))
            else:
                fh.seek(0)
            tail = fh.read(OSHASH_CHUNK)
    except OSError as exc:
        log.debug("opensubtitles hash unavailable for %s: %s", path, exc)
        return None
    for chunk in (head, tail):
        for offset in range(0, len(chunk) - len(chunk) % 8, 8):
            total = (total + int.from_bytes(chunk[offset:offset + 8], "little")) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % total


def _size_on_disk(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


#----- Per-stream summaries
def _video_summary(s):
    width = int(s.get("width") or 0)
    height = int(s.get("height") or 0)
    sar = _ratio(s.get("sample_aspect_ratio"), 1.0)
    display_width = int(round(width * sar)) if width else 0
    pix_fmt = s.get("pix_fmt") or ""
    depth = bit_depth(pix_fmt)
    dv = _dolby_vision(s)
    return {
        "index": s.get("index"),
        "codec": (s.get("codec_name") or "").lower(),
        "profile": s.get("profile"),
        "width": width,
        "height": height,
        "sar": sar,
        "display_width": display_width,
        "display_height": height,
        "display_pixels": display_width * height,
        "display_aspect": (display_width / height) if height else 0.0,
        "pix_fmt": pix_fmt,
        "bit_depth": depth,
        "cropdetect_limit": cropdetect_limit(depth),
        "field_order": s.get("field_order"),
        "frame_rate": _ratio(s.get("r_frame_rate"), 0.0),
        "avg_frame_rate": _ratio(s.get("avg_frame_rate"), 0.0),
        "frame_count": _frame_count(s),
        "bitrate": _video_bitrate(s),
        "duration": _float_or_none(s.get("duration")),
        "color_primaries": s.get("color_primaries"),
        "color_transfer": s.get("color_transfer"),
        "color_space": s.get("color_space"),
        "language": ((s.get("tags") or {}).get("language") or "und").lower(),
        "hdr": _is_hdr(s),
        "hdr_format": _hdr_format(s),
        "colour_tagged": _is_colour_tagged(s),
        "dolby_vision": dv is not None,
        "dv": dv,
        "mastering_display": _mastering_display(s),
        "content_light": _content_light(s),
        "mastering_bitstream": None,
        "content_light_bitstream": None,
        "dv_in_bitstream": False,
        "hdr_declaration_gap": [],
    }


def _frame_count(s):
    tags = s.get("tags") or {}
    for key in ("NUMBER_OF_FRAMES", "NUMBER_OF_FRAMES-eng", "nb_frames"):
        value = tags.get(key)
        if value:
            try:
                return int(value)
            except (TypeError, ValueError):
                pass
    try:
        return int(s.get("nb_frames"))
    except (TypeError, ValueError):
        return None


def _hms_to_seconds(value):
    try:
        hours, minutes, seconds = str(value).split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (TypeError, ValueError):
        return None


def _video_bitrate(s):
    tags = {str(k).upper(): v for k, v in (s.get("tags") or {}).items()}
    for key in ("BPS", "BPS-ENG"):
        value = tags.get(key)
        if value:
            try:
                return int(value)
            except (TypeError, ValueError):
                pass
    duration = _float_or_none(s.get("duration")) or _hms_to_seconds(tags.get("DURATION"))
    if duration:
        for key in ("NUMBER_OF_BYTES", "NUMBER_OF_BYTES-ENG"):
            value = tags.get(key)
            if value:
                try:
                    return int(round(int(value) * 8 / duration))
                except (TypeError, ValueError, ZeroDivisionError):
                    pass
    try:
        return int(s.get("bit_rate"))
    except (TypeError, ValueError):
        return None


#----- Measurement from the packets
def video_packet_totals(path):
    rc, out, err = _run([
        FFPROBE, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "packet=size", "-of", "csv=p=0", str(path),
    ])
    if rc != 0:
        raise ProbeError("ffprobe failed on %s: %s" % (path, (err or "").strip()[-400:]))
    packets = 0
    total = 0
    for line in out.splitlines():
        try:
            size = int(line.strip().rstrip(","))
        except ValueError:
            continue
        packets += 1
        total += size
    if not packets:
        return None
    return {"packets": packets, "bytes": total}


class _Track:
    __slots__ = ("packets", "bytes", "start", "end", "gap", "gap_at")

    def __init__(self):
        self.packets = 0
        self.bytes = 0
        self.start = None
        self.end = None
        self.gap = 0.0
        self.gap_at = 0.0

    def add(self, stamp, duration):
        if self.end is None:
            self.start = stamp
            self.end = stamp
        #----- packets come in decode order, so a gap opens from the latest end seen and a reordered frame opens none.
        elif stamp - self.end > self.gap:
            self.gap = stamp - self.end
            self.gap_at = self.end
        if stamp < self.start:
            self.start = stamp
        if stamp + duration > self.end:
            self.end = stamp + duration


def _read_tracks(path):
    tracks = {}

    def read(line):
        fields = line.split(",")
        try:
            index = int(fields[0])
            size = int(fields[4])
        except (IndexError, ValueError):
            return
        track = tracks.get(index)
        if track is None:
            track = tracks[index] = _Track()
        track.packets += 1
        track.bytes += size
        stamp = _float_or_none(fields[1])
        #----- an AVI's video packets can carry a decode timestamp alone.
        if stamp is None:
            stamp = _float_or_none(fields[2])
        if stamp is not None:
            track.add(stamp, _float_or_none(fields[3]) or 0.0)

    proc = runner.run_lines(
        [
            FFPROBE, "-v", "error",
            "-show_entries", "packet=stream_index,pts_time,dts_time,duration_time,size",
            "-of", "csv=p=0", str(path),
        ],
        read, timeout=runner.EDIT_TIMEOUT,
    )
    if proc.returncode != 0:
        raise ProbeError("packets unreadable on %s: %s" % (path, runner.failure(proc)))
    return tracks


def measure_packets(path, container, keep_langs):
    video = container["video"]
    tracks = _read_tracks(path)
    shown = tracks.get(video["index"])
    if shown is None or shown.end is None or shown.end <= shown.start:
        raise ProbeError("no timed video packets in %s" % path)
    span = shown.end - shown.start
    stated = container.get("container_duration")
    #----- a remux or a re-encode carries its source's statistics tags forward, so the file's own figures are only claims.
    video["claimed"] = {
        "bitrate": video.get("bitrate"),
        "frame_count": video.get("frame_count"),
        "frame_rate": video.get("frame_rate"),
        "duration": stated,
    }
    video["bitrate"] = int(round(shown.bytes * 8 / span))
    video["frame_count"] = shown.packets
    video["duration"] = round(span, 3)
    rate = shown.packets / span
    #----- a rate the packets confirm keeps the container's exact figure.
    if abs(rate - (video.get("frame_rate") or 0.0)) > FRAME_RATE_TOLERANCE:
        video["frame_rate"] = round(rate, 3)

    kept = [("video", shown)]
    for number, track in enumerate(container.get("audio") or [], 1):
        if track["language"] in keep_langs:
            kept.append(("audio track %d" % number, tracks.get(track["index"])))
    timed = [(name, track) for name, track in kept if track is not None and track.end is not None]
    start = min(track.start for _, track in timed)
    end = max(track.end for _, track in timed)
    gap_track, widest = max(timed, key=lambda item: item[1].gap)
    short_track, short = "video", 0.0
    for name, track in kept:
        #----- a kept track with no packets is absent for the whole span.
        if track is None or track.end is None:
            absent = end - start
        else:
            absent = max(track.start - start, end - track.end)
        if absent > short:
            short_track, short = name, absent
    #----- every track counts here, subtitles included, since the stated duration covers the longest of them.
    last = max(track.end for track in tracks.values() if track.end is not None)
    container["measured"] = {
        "missing_s": round(max(0.0, stated - last), 2) if stated else None,
        "gap_s": round(widest.gap, 2),
        "gap_track": gap_track,
        "gap_at_s": round(widest.gap_at, 2),
        "short_s": round(short, 2),
        "short_track": short_track,
    }
    log.info("%s: %s", os.path.basename(str(path)), describe_measurement(container))


def _clock(seconds):
    seconds = int(seconds)
    return "%d:%02d:%02d" % (seconds // 3600, seconds // 60 % 60, seconds % 60)


def describe_measurement(container):
    video = container.get("video") or {}
    claimed = video.get("claimed") or {}
    measured = container.get("measured") or {}

    def pair(value, claim, form):
        return "%s (%s claimed)" % (form % value, form % claim if claim else "none")

    parts = [
        pair(video["bitrate"] / 1000.0, (claimed.get("bitrate") or 0) / 1000.0, "%.0f kbps"),
        pair(video["frame_count"], claimed.get("frame_count"), "%d frames"),
        pair(video["frame_rate"], claimed.get("frame_rate"), "%.3f fps"),
        pair(video["duration"], claimed.get("duration"), "%.1f s"),
        "longest gap %.2f s in %s at %s" % (
            measured["gap_s"], measured["gap_track"], _clock(measured["gap_at_s"])),
        "%s short by %.2f s" % (measured["short_track"], measured["short_s"]),
    ]
    if measured.get("missing_s") is not None:
        parts.append("%.2f s missing from the end" % measured["missing_s"])
    return "measured " + ", ".join(parts)


#----- Dolby Vision and HDR detection
def _dolby_vision(s):
    for side in s.get("side_data_list") or []:
        if "dv_profile" in side or side.get("side_data_type") == "DOVI configuration record":
            return {
                "dv_profile": side.get("dv_profile"),
                "dv_level": side.get("dv_level"),
                "rpu_present_flag": side.get("rpu_present_flag"),
                "bl_present_flag": side.get("bl_present_flag"),
                "el_present_flag": side.get("el_present_flag"),
            }
    return None


def _is_hdr(s):
    prim = (s.get("color_primaries") or "").lower()
    trc = (s.get("color_transfer") or "").lower()
    spc = (s.get("color_space") or "").lower()
    return (
        prim.startswith("bt2020")
        or spc.startswith("bt2020")
        or trc in ("smpte2084", "arib-std-b67")
    )


#----- HDR declarations, both surfaces
def _hdr_format(s):
    trc = (s.get("color_transfer") or "").lower()
    if trc == "smpte2084":
        return "hdr10"
    if trc == "arib-std-b67":
        return "hlg"
    if _is_hdr(s):
        return "bt2020"
    return "none"


def _side_data(s, side_data_type):
    for side in s.get("side_data_list") or []:
        if side.get("side_data_type") == side_data_type:
            return side
    return None


def _mastering_from(side):
    if not side:
        return None
    return {key: _ratio(str(side.get(key) or ""), 0.0) for key in MASTERING_KEYS}


def _content_light_from(side):
    if not side:
        return None
    try:
        return {
            "max_content": int(side.get("max_content") or 0),
            "max_average": int(side.get("max_average") or 0),
        }
    except (TypeError, ValueError):
        return None


def _mastering_display(s):
    return _mastering_from(_side_data(s, MASTERING_SIDE_DATA))


def _content_light(s):
    return _content_light_from(_side_data(s, CONTENT_LIGHT_SIDE_DATA))


def _same_mastering(a, b):
    if not a or not b:
        return False
    #----- luminance spans 0.0001 to 10000 cd/m2 and compares relatively;  chromaticity is 0 to 1 and compares absolutely.
    for key in MASTERING_KEYS:
        tolerance = LUMINANCE_TOLERANCE if "luminance" in key else CHROMATICITY_TOLERANCE
        if "luminance" in key:
            scale = max(abs(a.get(key) or 0.0), abs(b.get(key) or 0.0), 1e-9)
            if abs((a.get(key) or 0.0) - (b.get(key) or 0.0)) / scale > tolerance:
                return False
        elif abs((a.get(key) or 0.0) - (b.get(key) or 0.0)) > tolerance:
            return False
    return True


def hdr_declaration_gap(video):
    gap = []
    if video.get("hdr"):
        mastering = video.get("mastering_bitstream")
        if mastering and not _same_mastering(mastering, video.get("mastering_display")):
            gap.append("mastering_display")
        light = video.get("content_light_bitstream")
        if light and light != video.get("content_light"):
            gap.append("content_light")
    if video.get("dv_in_bitstream") and not video.get("dolby_vision"):
        gap.append("dolby_vision")
    if (video.get("hdr") or video.get("hdr_declared")) and colour_mismatch(video):
        gap.append("colour")
    return gap


#----- a container that states no color reads as matching, because ffprobe fills its stream entry from the bitstream.
def colour_mismatch(video):
    declared = video.get("colour_declared") or {}
    stated = video.get("colour_bitstream") or {}
    return [key for key in COLOUR_KEYS if key in stated and stated[key] != (declared.get(key) or "").lower()]


def _is_colour_tagged(s):
    prim = (s.get("color_primaries") or "").lower()
    return bool(prim) and prim not in ("unknown", "unspecified", "n/a")


def _cover_summary(s):
    return {
        "codec": (s.get("codec_name") or "").lower(),
        "index": s.get("index"),
        "language": ((s.get("tags") or {}).get("language") or "und").lower(),
    }


def _audio_summary(s):
    disp = s.get("disposition") or {}
    tags = s.get("tags") or {}
    return {
        "index": s.get("index"),
        "codec": (s.get("codec_name") or "").lower(),
        "channels": int(s.get("channels") or 0),
        "channel_layout": s.get("channel_layout"),
        "language": (tags.get("language") or "und").lower(),
        "title": tags.get("title"),
        "default": bool(disp.get("default")),
        "forced": bool(disp.get("forced")),
        "comment": bool(disp.get("comment")),
    }


def _subtitle_summary(s):
    disp = s.get("disposition") or {}
    tags = s.get("tags") or {}
    return {
        "index": s.get("index"),
        "codec": (s.get("codec_name") or "").lower(),
        "language": (tags.get("language") or "und").lower(),
        "title": tags.get("title"),
        "default": bool(disp.get("default")),
        "forced": bool(disp.get("forced")),
    }


def named_forced(name):
    #----- a match whose first group caught a negation ('Non-Forced', 'Unforced') does not count.
    return any(m.group(1) is None for m in NAMED_FORCED.finditer(name or ""))


def forced_subtitle(track, keep_langs):
    if (track.get("language") or "und").lower() not in keep_langs:
        return False
    return bool(track.get("forced")) or named_forced(track.get("title") or track.get("name"))


def _stream_summary(s):
    return {
        "index": s.get("index"),
        "codec_type": s.get("codec_type"),
        "codec": (s.get("codec_name") or "").lower(),
    }


#----- Direct stream queries
def bitstream_hdr(path, index, frames=BITSTREAM_SAMPLE_FRAMES):
    data = ffprobe_json(
        path,
        [
            "-select_streams", str(index),
            #----- '%+#N' reads N frames from the start, enough to meet the SEI without decoding the file.
            "-read_intervals", "%%+#%d" % int(frames),
            "-show_entries", "frame=pts,%s:frame_side_data" % ",".join(COLOUR_KEYS),
        ],
    )
    mastering = None
    light = None
    dv = False
    colour = {}
    for frame in data.get("frames") or []:
        for key in COLOUR_KEYS:
            value = str(frame.get(key) or "").lower()
            if key not in colour and value not in COLOUR_UNSTATED:
                colour[key] = value
        for side in frame.get("side_data_list") or []:
            kind = side.get("side_data_type") or ""
            if kind == MASTERING_SIDE_DATA and mastering is None:
                mastering = _mastering_from(side)
            elif kind == CONTENT_LIGHT_SIDE_DATA and light is None:
                light = _content_light_from(side)
            elif "Dolby Vision" in kind:
                dv = True
    log.debug(
        "bitstream of %s: mastering=%s content_light=%s dolby_vision=%s colour=%s over %d frame(s)",
        os.path.basename(str(path)), mastering is not None, light is not None, dv,
        "/".join(colour.get(key, "unstated") for key in COLOUR_KEYS),
        len(data.get("frames") or []),
    )
    return {
        "mastering_bitstream": mastering,
        "content_light_bitstream": light,
        "dv_in_bitstream": dv,
        "colour_bitstream": colour,
    }


def video_duration(path):
    data = ffprobe_json(path, ["-select_streams", "v:0", "-show_entries", "stream=duration"])
    streams = data.get("streams") or []
    if streams:
        value = _float_or_none(streams[0].get("duration"))
        if value:
            return value
    data = ffprobe_json(path, ["-show_entries", "format=duration"])
    return _float_or_none((data.get("format") or {}).get("duration"))


def track_selectors(path):
    data = mkvmerge_json(path)
    log.debug("deriving type-relative track selectors for %s", os.path.basename(str(path)))
    counters = {}
    rows = []
    for track in data.get("tracks") or []:
        kind = track.get("type")
        prefix = {"video": "v", "audio": "a", "subtitles": "s"}.get(kind)
        if prefix is None:
            continue
        counters[prefix] = counters.get(prefix, 0) + 1
        props = track.get("properties") or {}
        rows.append(
            {
                "selector": "%s%d" % (prefix, counters[prefix]),
                "type": kind,
                "id": track.get("id"),
                "codec_id": props.get("codec_id", ""),
                "language": (props.get("language") or "und").lower(),
                "default": bool(props.get("default_track")),
                "forced": bool(props.get("forced_track")),
                "name": props.get("track_name") or "",
            }
        )
    for row in rows:
        log.debug(
            "selector %s is mkvmerge id %s, %s, lang %s, default=%s forced=%s",
            row["selector"], row["id"], row["type"],
            row["language"], row["default"], row["forced"],
        )
    return rows, data
