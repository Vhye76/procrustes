import logging
import os
import re

from . import probe as probemod, runner

log = logging.getLogger("media")

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
MKVMERGE = os.environ.get("MKVMERGE", "mkvmerge")
MKVPROPEDIT = os.environ.get("MKVPROPEDIT", "mkvpropedit")

KEEP_LANGS = probemod.KEEP_LANGS

TEXT_SUBTITLE_CODECS = ("mov_text", "subrip", "srt", "ass", "ssa", "webvtt", "text")

AVI_DURATION_TOLERANCE_S = 2.0
REMUX_DURATION_TOLERANCE_S = 2.0

GRAIN_SAMPLE_SECONDS = 20
GRAIN_SAMPLE_POSITION = 0.45
GRAIN_THRESHOLD = 0.18
GRAIN_PROBE_CRF = "20"
GRAIN_PROBE_PRESET = "ultrafast"
GRAIN_DENOISE = "hqdn3d=4:3:6:4.5"

CROP_SAMPLE_COUNT = 6
CROP_SAMPLE_SECONDS = 2
CROP_SAMPLE_START = 0.02
CROP_SAMPLE_END = 0.92
CROP_SAMPLE_MAX_GAP = 900
CROP_SAMPLE_SKIP = 1.4
CROP_SAMPLE_ATTEMPTS = 12
CROP_MIN_BARS_PX = 20
CROP_BLACK_LEVEL_FACTOR = 1.5
CROP_BLACK_LEVEL_CAP = 0.13
CROP_PLAUSIBLE_WIDTH_DELTA = 0.015
CROP_PLAUSIBLE_HEIGHT_DELTA = 0.02
CROP_PLAUSIBLE_MIN_WIDTH = 0.5
CROP_PLAUSIBLE_MIN_HEIGHT = 0.6
CROP_SECONDARY_SHARE = 0.06
CROP_SECONDARY_ASPECT_DELTA = 0.15

MASTERING_PROPERTIES = (
    ("red_x", "chromaticity-coordinates-red-x"),
    ("red_y", "chromaticity-coordinates-red-y"),
    ("green_x", "chromaticity-coordinates-green-x"),
    ("green_y", "chromaticity-coordinates-green-y"),
    ("blue_x", "chromaticity-coordinates-blue-x"),
    ("blue_y", "chromaticity-coordinates-blue-y"),
    ("white_point_x", "white-coordinates-x"),
    ("white_point_y", "white-coordinates-y"),
    ("min_luminance", "min-luminance"),
    ("max_luminance", "max-luminance"),
)
CONTENT_LIGHT_PROPERTIES = (
    ("max_content", "max-content-light"),
    ("max_average", "max-frame-light"),
)
#----- ffprobe's color names against the ITU-T H.273 codes Matroska stores.
COLOUR_PROPERTIES = {
    "color_primaries": ("color-primaries", {
        "bt709": 1, "bt470m": 4, "bt470bg": 5, "smpte170m": 6, "smpte240m": 7,
        "bt2020": 9, "smpte428": 10, "smpte431": 11, "smpte432": 12,
    }),
    "color_transfer": ("color-transfer-characteristics", {
        "bt709": 1, "bt470m": 4, "bt470bg": 5, "smpte170m": 6, "smpte240m": 7,
        "bt2020-10": 14, "bt2020-12": 15, "smpte2084": 16, "arib-std-b67": 18,
    }),
    "color_space": ("color-matrix-coefficients", {
        "bt709": 1, "bt470bg": 5, "smpte170m": 6, "smpte240m": 7,
        "bt2020nc": 9, "bt2020c": 10, "ictcp": 14,
    }),
}

_CROP_RE = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")
_YMIN_RE = re.compile(r"lavfi\.signalstats\.YMIN=(\d+)")


class MediaError(RuntimeError):
    pass


#----- Stream counting
def chapter_count(path):
    data = probemod.ffprobe_json(path, ["-show_chapters"])
    return len(data.get("chapters") or [])


def packet_count(path, stream="v:0"):
    data = probemod.ffprobe_json(
        path, ["-select_streams", stream, "-count_packets", "-show_entries", "stream=nb_read_packets"]
    )
    streams = data.get("streams") or []
    if not streams:
        return 0
    try:
        return int(streams[0].get("nb_read_packets") or 0)
    except (TypeError, ValueError):
        return 0


#----- Container conversion
def is_matroska(container):
    return "matroska" in (container.get("format_name") or "").lower()


#----- the kept-language audio and subtitle streams as explicit maps, with a codec for each kept subtitle.
def stream_selection(container, keep_langs=None):
    keep_langs = tuple(keep_langs or KEEP_LANGS)
    matroska = is_matroska(container)
    maps = []
    subtitle_args = []
    dropped = []
    kept_subtitles = 0
    for kind, key in (("audio", "audio"), ("subtitles", "subtitles")):
        for track in container.get(key) or []:
            lang = (track.get("language") or "und").lower()
            if lang not in keep_langs:
                dropped.append("%s:%s%s" % (kind, lang, " forced" if track.get("forced") else ""))
                continue
            maps += ["-map", "0:%d" % int(track["index"])]
            if kind == "subtitles":
                codec = (track.get("codec") or "").lower()
                #----- ffmpeg encodes a subtitle text to text and never bitmap to text, so a bitmap stream is copied.
                wanted = "srt" if not matroska and codec in TEXT_SUBTITLE_CODECS else "copy"
                subtitle_args += ["-c:s:%d" % kept_subtitles, wanted]
                kept_subtitles += 1
    return {"maps": maps, "subtitle_args": subtitle_args, "dropped": dropped}


def to_matroska(src, dst, container, keep_langs=None):
    src = str(src)
    names = (container.get("format_name") or "").lower().split(",")
    selection = stream_selection(container, keep_langs)
    log.debug("container conversion of %s, format %s", os.path.basename(src), ",".join(names))
    if "avi" in names:
        result = _avi_to_mkv(src, dst, selection)
    else:
        result = _mp4_to_mkv(src, dst, selection)
    result["dropped"] = selection["dropped"]
    if selection["dropped"]:
        log.info(
            "conversion dropped %d foreign track(s): %s",
            len(selection["dropped"]), ", ".join(selection["dropped"]),
        )
    return result


def _mp4_to_mkv(src, dst, selection):
    chapters_in = chapter_count(src)
    tmp = str(dst) + ".part"
    cmd = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v"]
    cmd += selection["maps"]
    cmd += ["-map_chapters", "0", "-c:v", "copy", "-c:a", "copy"]
    cmd += selection["subtitle_args"]
    cmd += [
    #----- a .part temp name gives ffmpeg no muxer to infer, so it is named explicitly.
        "-f", "matroska", tmp,
    ]
    proc = runner.run(cmd)
    if proc.returncode != 0:
        _unlink(tmp)
        raise MediaError("mp4 to mkv remux failed: %s" % (proc.stderr or "").strip()[-400:])
    chapters_out = chapter_count(tmp)
    if chapters_in and chapters_out != chapters_in:
        _unlink(tmp)
        raise MediaError(
            "chapter count changed in remux: %d in, %d out" % (chapters_in, chapters_out)
        )
    result = {"method": "mp4_to_mkv", "chapters": chapters_out}
    try:
        _verify_duration(src, tmp, REMUX_DURATION_TOLERANCE_S)
    except MediaError as exc:
        result["duration_note"] = str(exc)
        log.info("mp4 remux duration note: %s", exc)
    os.replace(tmp, dst)
    log.info("remuxed mp4 to mkv, %d chapter(s) preserved", chapters_out)
    log.debug("chapters in %d, out %d", chapters_in, chapters_out)
    return result


def _avi_to_mkv(src, dst, selection):
    packets_in = packet_count(src)
    tmp = str(dst) + ".part"
    cmd = [
        FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-fflags", "+genpts", "-i", src, "-map", "0:v",
    ]
    cmd += selection["maps"]
    cmd += ["-c:v", "copy", "-c:a", "copy"]
    cmd += selection["subtitle_args"]
    cmd += ["-bsf:v", "mpeg4_unpack_bframes", "-f", "matroska", tmp]
    proc = runner.run(cmd)
    if proc.returncode != 0:
        _unlink(tmp)
        raise MediaError("avi to mkv remux failed: %s" % (proc.stderr or "").strip()[-400:])
    packets_out = packet_count(tmp)
    result = {"method": "avi_to_mkv", "packets_in": packets_in, "packets_out": packets_out}
    if packets_in and packets_out != packets_in:
        _unlink(tmp)
        raise MediaError(
            "packet count changed in remux: %d in, %d out" % (packets_in, packets_out)
        )
    try:
        _verify_duration(src, tmp, AVI_DURATION_TOLERANCE_S)
    except MediaError as exc:
        result["duration_note"] = str(exc)
        log.info("avi remux duration note: %s", exc)
    os.replace(tmp, dst)
    log.info("remuxed avi to mkv, %d packet(s) preserved", packets_out)
    log.debug("packets in %d, out %d", packets_in, packets_out)
    return result


def _verify_duration(src, out, tolerance):
    a = probemod.video_duration(src)
    b = probemod.video_duration(out)
    log.debug("video stream duration in %s, out %s, tolerance %ss", a, b, tolerance)
    if a and b and abs(a - b) > tolerance:
        raise MediaError(
            "video stream duration moved by %.1fs (source %.1f, output %.1f)" % (b - a, a, b)
        )


def _unlink(path):
    try:
        os.remove(path)
    except OSError:
        pass


#----- Language policy and track flags
def strip_foreign(src, dst, keep_langs=None):
    keep_langs = tuple(keep_langs or KEEP_LANGS)
    rows, data = probemod.track_selectors(src)
    keep_audio = []
    keep_subs = []
    dropped = []
    counters = {"audio": 0, "subtitles": 0}
    for track in data.get("tracks") or []:
        kind = track.get("type")
        if kind not in counters:
            continue
        props = track.get("properties") or {}
        lang = (props.get("language") or "und").lower()
        target = keep_audio if kind == "audio" else keep_subs
        if lang in keep_langs:
            target.append(str(track.get("id")))
        else:
            dropped.append("%s:%s%s" % (kind, lang, " forced" if props.get("forced_track") else ""))

    if not dropped:
        log.info("language strip: nothing to drop, every track is %s", " or ".join(keep_langs))
        return {"stripped": 0, "dropped": [], "output": str(src)}

    tmp = str(dst) + ".part"
    cmd = [MKVMERGE, "-o", tmp]
    cmd += ["-a", ",".join(keep_audio)] if keep_audio else ["-A"]
    cmd += ["-s", ",".join(keep_subs)] if keep_subs else ["-S"]
    cmd += [str(src)]
    proc = runner.run(cmd)
    if proc.returncode not in (0, 1):
        _unlink(tmp)
        raise MediaError("language strip failed: %s" % (proc.stdout or "").strip()[-400:])
    _verify_duration(src, tmp, REMUX_DURATION_TOLERANCE_S)
    os.replace(tmp, dst)
    log.info("language strip dropped %d track(s): %s", len(dropped), ", ".join(dropped))
    log.debug("kept audio ids %s, subtitle ids %s", keep_audio or "none", keep_subs or "none")
    return {"stripped": len(dropped), "dropped": dropped, "output": str(dst)}


def flag_edit_args(path, keep_langs=None):
    keep_langs = tuple(keep_langs or KEEP_LANGS)
    rows, _ = probemod.track_selectors(path)
    args = []
    first_audio = None
    first_forced = None
    named = []
    for row in rows:
        if row["type"] == "video":
            if "V_MJPEG" not in (row["codec_id"] or "").upper():
                args += ["--edit", "track:%s" % row["selector"], "--set", "language=eng"]
        elif row["type"] == "audio":
            if first_audio is None:
                first_audio = row["selector"]
            wanted = 1 if row["selector"] == first_audio else 0
            args += [
                "--edit", "track:%s" % row["selector"],
                "--set", "flag-default=%d" % wanted,
            ]
        elif row["type"] == "subtitles":
            #----- the first forced track takes the default, the rule the audio side uses.
            wanted = 0
            forced = row["forced"] or probemod.forced_subtitle(row, keep_langs)
            if forced:
                if first_forced is None:
                    first_forced = row["selector"]
                wanted = 1 if row["selector"] == first_forced else 0
            args += [
                "--edit", "track:%s" % row["selector"],
                "--set", "flag-default=%d" % wanted,
            ]
            if forced and not row["forced"]:
                named.append(row["selector"])
                args += ["--set", "flag-forced=1"]

    edits = sum(1 for a in args if a == "--edit")
    if edits:
        log.info(
            "track flags to repair, %d edit(s), default audio is %s, %s%s",
            edits, first_audio,
            "forced subtitle default is %s" % first_forced if first_forced else "no forced subtitle",
            ", flagged forced from the track name: %s" % ", ".join(named) if named else "",
        )
    return args, {"edits": edits, "named_forced": named}


def fix_flags_and_language(path, keep_langs=None):
    args, found = flag_edit_args(path, keep_langs)
    if not args:
        log.info("track flags and languages already correct, no edit needed")
        return found
    proc = runner.run([MKVPROPEDIT, str(path)] + args, timeout=runner.EDIT_TIMEOUT)
    if proc.returncode != 0:
        raise MediaError("mkvpropedit flag fix failed %s" % runner.failure(proc))
    log.debug("mkvpropedit args: %s", " ".join(args))
    return found


#----- HDR declaration repair
def _video_selector(rows):
    for row in rows:
        if row["type"] == "video" and "V_MJPEG" not in (row["codec_id"] or "").upper():
            return row["selector"]
    return None


def repair_hdr_declaration(path, video):
    gap = list(video.get("hdr_declaration_gap") or [])
    result = {"edits": 0, "repaired": [], "unrepairable": [], "written": {}}
    if not gap:
        log.info("hdr declaration matches the bitstream, no edit needed")
        return result

    args = []
    written = {}
    if "mastering_display" in gap and video.get("mastering_bitstream"):
        source = video["mastering_bitstream"]
        for key, prop in MASTERING_PROPERTIES:
            value = "%.10g" % float(source.get(key) or 0.0)
            args += ["--set", "%s=%s" % (prop, value)]
            written[prop] = value
        result["repaired"].append("mastering_display")
    if "content_light" in gap and video.get("content_light_bitstream"):
        source = video["content_light_bitstream"]
        for key, prop in CONTENT_LIGHT_PROPERTIES:
            value = str(int(source.get(key) or 0))
            args += ["--set", "%s=%s" % (prop, value)]
            written[prop] = value
        result["repaired"].append("content_light")
    if "colour" in gap:
        stated = video.get("colour_bitstream") or {}
        edits = []
        for key in probemod.colour_mismatch(video):
            prop, codes = COLOUR_PROPERTIES[key]
            edits.append((prop, codes.get(stated[key])))
        #----- a name with no code leaves every color property alone, never a half-repaired set.
        if any(code is None for _, code in edits):
            result["unrepairable"].append("colour")
        else:
            for prop, code in edits:
                args += ["--set", "%s=%d" % (prop, code)]
                written[prop] = str(code)
            result["repaired"].append("colour")
    if "dolby_vision" in gap:
        result["unrepairable"].append("dolby_vision")
        log.warning(
            "container carries no Dolby Vision configuration record for an RPU in the "
            "bitstream, and a header edit cannot add one"
        )

    if not args:
        return result

    rows, _ = probemod.track_selectors(path)
    selector = _video_selector(rows)
    if selector is None:
        raise MediaError("no video track to repair the hdr declaration on")

    proc = runner.run(
        [MKVPROPEDIT, str(path), "--edit", "track:%s" % selector] + args, timeout=runner.EDIT_TIMEOUT,
    )
    if proc.returncode != 0:
        raise MediaError("mkvpropedit hdr declaration repair failed %s" % runner.failure(proc))
    result["edits"] = len(args) // 2
    result["written"] = written
    log.info(
        "hdr declaration repaired from the bitstream: %s, %d propert%s written",
        ", ".join(result["repaired"]), result["edits"], "y" if result["edits"] == 1 else "ies",
    )
    log.debug("mkvpropedit args: %s", " ".join(args))
    return result


#----- Crop detection
def _black_level(path, offset):
    proc = runner.run(
        [
            FFMPEG, "-hide_banner", "-nostdin", "-ss", str(offset), "-t", str(CROP_SAMPLE_SECONDS),
            "-i", str(path), "-map", "0:v:0", "-vf", "signalstats,metadata=print:file=-",
            "-f", "null", "-",
        ]
    )
    values = [int(v) for v in _YMIN_RE.findall((proc.stdout or "") + (proc.stderr or ""))]
    if not values:
        return None
    return min(values)


def _crop_positions(duration, sample_count=CROP_SAMPLE_COUNT):
    start = duration * CROP_SAMPLE_START
    end = duration * CROP_SAMPLE_END
    step = (end - start) / (sample_count + 1)
    if step > CROP_SAMPLE_MAX_GAP:
        step = CROP_SAMPLE_MAX_GAP
    return start, end, step


def _plausible(cw, ch, cx, cy, width, height):
    left, right = cx, width - cw - cx
    top, bottom = cy, height - ch - cy
    if abs(left - right) > width * CROP_PLAUSIBLE_WIDTH_DELTA:
        return "bars uneven left %d right %d" % (left, right)
    if abs(top - bottom) > height * CROP_PLAUSIBLE_HEIGHT_DELTA:
        return "bars uneven top %d bottom %d" % (top, bottom)
    if cw < width * CROP_PLAUSIBLE_MIN_WIDTH:
        return "keeps only %d of %d px width" % (cw, width)
    if ch < height * CROP_PLAUSIBLE_MIN_HEIGHT:
        return "keeps only %d of %d px height" % (ch, height)
    return None


def detect_crop_for(path, video, container, profile):
    return detect_crop(
        path, video, container=container,
        sample_count=profile["crop_sample_count"],
        sample_seconds=profile["crop_sample_seconds"],
        sample_attempts=profile["crop_sample_attempts"],
        black_level_factor=profile["crop_black_level_factor"],
        black_level_cap=profile["crop_black_level_cap"],
        secondary_share=profile["crop_secondary_share"],
        min_bars_px=profile["letterbox_bars_px"],
    )


def detect_crop(path, video, container=None, sample_count=None, sample_seconds=None,
                sample_attempts=None, black_level_factor=None, black_level_cap=None,
                secondary_share=None, min_bars_px=None):
    sample_count = int(sample_count or CROP_SAMPLE_COUNT)
    sample_seconds = int(sample_seconds or CROP_SAMPLE_SECONDS)
    sample_attempts = int(sample_attempts or CROP_SAMPLE_ATTEMPTS)
    black_level_factor = float(black_level_factor or CROP_BLACK_LEVEL_FACTOR)
    black_level_cap = float(black_level_cap or CROP_BLACK_LEVEL_CAP)
    secondary_share = float(secondary_share or CROP_SECONDARY_SHARE)
    min_bars_px = int(min_bars_px or CROP_MIN_BARS_PX)
    depth = int(video.get("bit_depth") or 8)
    floor = probemod.cropdetect_limit(depth)
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    duration = probemod.usable_duration(video, container)
    if not duration or not height or not width:
        log.warning(
            "cropdetect could not run on %s, no usable duration (%s) or geometry (%sx%s)",
            os.path.basename(str(path)), duration, width, height,
        )
        return None

    start, end, step = _crop_positions(duration, sample_count)
    #----- the limit follows the source's own black, never below the depth-scaled floor.
    black = _black_level(path, int(start))
    cap = int((2 ** depth) * black_level_cap)
    limit = floor
    if black is not None:
        limit = max(floor, min(int(black * black_level_factor), cap))
    log.debug(
        "cropdetect black level %s at %d-bit, limit %d (floor %d, cap %d)",
        black, depth, limit, floor, cap,
    )

    samples = []
    rejected = []
    position = start
    attempts = 0
    while attempts < sample_attempts and position <= end - sample_seconds and len(samples) < sample_count:
        attempts += 1
        offset = int(position)
        proc = runner.run(
            [
                FFMPEG, "-hide_banner", "-nostdin", "-ss", str(offset), "-t", str(sample_seconds),
                "-i", str(path), "-map", "0:v:0",
                "-vf", "cropdetect=limit=%d:round=2:reset=0" % limit,
                "-f", "null", "-",
            ]
        )
        found = _CROP_RE.findall(proc.stderr or "")
        if not found:
            rejected.append((offset, "no crop reported"))
            position += step * CROP_SAMPLE_SKIP
            continue
        cw, ch, cx, cy = (int(v) for v in found[-1])
        why = _plausible(cw, ch, cx, cy, width, height)
        if why:
            log.debug("cropdetect sample at %ds rejected: %s", offset, why)
            rejected.append((offset, why))
            #----- a rejected sample moves the next one off the dark scene rather than re-sampling it.
            position += step * CROP_SAMPLE_SKIP
            continue
        samples.append((offset, cw, ch, cx, cy))
        position += step

    if not samples:
        log.info("cropdetect found no plausible sample on %s (%d rejected)",
                 os.path.basename(str(path)), len(rejected))
        return None

    sar = float(video.get("sar") or 1.0)
    counts = {}
    for _offset, cw, ch, cx, cy in samples:
        counts.setdefault((cw, ch), []).append((cx, cy))
    #----- most frequent geometry first, taller on a tie;  a second shape in enough samples is a variable-aspect film.
    ranked = sorted(counts.items(), key=lambda item: (-len(item[1]), -item[0][1]))
    (cw, ch), offsets = ranked[0]
    cx, cy = offsets[0]
    primary_aspect = (cw * sar) / ch if ch else 0.0

    secondary = None
    for (ow, oh), others in ranked[1:]:
        share = len(others) / float(len(samples))
        aspect = (ow * sar) / oh if oh else 0.0
        if share >= secondary_share and abs(aspect - primary_aspect) >= CROP_SECONDARY_ASPECT_DELTA:
            secondary = {"width": ow, "height": oh, "share": round(share, 3), "aspect": round(aspect, 3)}
            break

    bars = height - ch
    result = {
        "filter": "crop=%d:%d:%d:%d" % (cw, ch, cx, cy),
        "width": cw,
        "height": ch,
        "bars_px": bars,
        "limit": limit,
        "black_level": black,
        "bit_depth": depth,
        "samples": len(samples) + len(rejected),
        "plausible": len(samples),
        "secondary": secondary,
        "picture_pixels": int(round(cw * sar)) * ch,
    }
    if secondary:
        log.info(
            "cropdetect: variable aspect, %dx%d in %d of %d samples and %dx%d in %.0f%%",
            cw, ch, len(offsets), len(samples), secondary["width"], secondary["height"],
            secondary["share"] * 100,
        )
    if bars < min_bars_px:
        log.info("cropdetect found %d px of bars, below the %d px floor, no crop applied",
                 bars, min_bars_px)
        result["filter"] = None
        result["bars_px"] = 0
        result["picture_pixels"] = int(round(width * sar)) * height
        return result if secondary else None
    log.info("cropdetect: %d px of bars, cropping to %dx%d (%d of %d samples agree)",
             bars, cw, ch, len(offsets), len(samples))
    log.debug("crop offsets x=%d y=%d, limit %d at %d-bit", cx, cy, limit, depth)
    return result


#----- Field structure
FIELD_TELECINE_SHARE = 0.10
_IDET_MULTI = re.compile(r"Multi frame detection: TFF:\s*(\d+) BFF:\s*(\d+) Progressive:\s*(\d+) Undetermined:\s*(\d+)")
_IDET_REPEAT = re.compile(r"Repeated Fields: Neither:\s*(\d+) Top:\s*(\d+) Bottom:\s*(\d+)")

FIELDS_PROGRESSIVE = "progressive"
FIELDS_INTERLACED = "interlaced"
FIELDS_TELECINE = "telecine"
FIELD_MODES = (FIELDS_PROGRESSIVE, FIELDS_INTERLACED, FIELDS_TELECINE)


def field_probe(path, video, container=None, sample_seconds=None, sample_position=None,
                telecine_share=None):
    sample_seconds = int(sample_seconds or GRAIN_SAMPLE_SECONDS)
    sample_position = GRAIN_SAMPLE_POSITION if sample_position is None else float(sample_position)
    telecine_share = float(telecine_share or FIELD_TELECINE_SHARE)
    duration = probemod.usable_duration(video, container)
    if not duration:
        return {"fields": FIELDS_PROGRESSIVE, "reason": "no usable duration, assumed progressive"}
    offset = int(duration * sample_position) if duration >= sample_seconds * 2 else 0
    proc = runner.run(
        [
            FFMPEG, "-nostdin", "-hide_banner", "-ss", str(offset), "-t", str(sample_seconds),
            "-i", str(path), "-map", "0:v:0", "-an", "-sn", "-vf", "idet", "-f", "null", "-",
        ]
    )
    return _field_result(proc.stderr or "", telecine_share)


def _field_result(text, telecine_share):
    multi = _IDET_MULTI.findall(text)
    repeat = _IDET_REPEAT.findall(text)
    if not multi:
        return {"fields": FIELDS_PROGRESSIVE, "reason": "idet reported nothing, assumed progressive"}
    tff, bff, progressive, undetermined = (int(v) for v in multi[-1])
    neither, top, bottom = (int(v) for v in repeat[-1]) if repeat else (0, 0, 0)
    frames = tff + bff + progressive + undetermined
    repeated = top + bottom
    result = {
        "tff": tff, "bff": bff, "progressive": progressive, "undetermined": undetermined,
        "repeated": repeated, "frames": frames,
    }
    #----- 3:2 pulldown repeats one field in five;  interlace without repeats is true 60i.
    if frames and repeated / float(frames) >= telecine_share:
        result["fields"] = FIELDS_TELECINE
        result["reason"] = "%d of %d frames carry a repeated field, 3:2 pulldown" % (repeated, frames)
    elif tff + bff > progressive:
        result["fields"] = FIELDS_INTERLACED
        result["reason"] = "%d interlaced frames against %d progressive" % (tff + bff, progressive)
    else:
        result["fields"] = FIELDS_PROGRESSIVE
        result["reason"] = "%d progressive frames against %d interlaced, %d repeated fields" % (
            progressive, tff + bff, repeated)
    log.info("field probe %s: %s", result["fields"], result["reason"])
    log.debug("idet: tff %d bff %d progressive %d undetermined %d repeated %d of %d",
              tff, bff, progressive, undetermined, repeated, frames)
    return result


#----- Grain measurement
def grain_probe(path, video, workdir, threshold=None, container=None, sample_seconds=None,
                sample_position=None, probe_crf=None, probe_preset=None):
    threshold = GRAIN_THRESHOLD if threshold is None else threshold
    sample_seconds = int(sample_seconds or GRAIN_SAMPLE_SECONDS)
    sample_position = GRAIN_SAMPLE_POSITION if sample_position is None else float(sample_position)
    probe_crf = str(GRAIN_PROBE_CRF if probe_crf is None else probe_crf)
    probe_preset = str(probe_preset or GRAIN_PROBE_PRESET)
    duration = probemod.usable_duration(video, container)
    if not duration:
        log.warning(
            "grain probe could not run on %s, no usable duration",
            os.path.basename(str(path)),
        )
        return {"grain": False, "ratio": None, "reason": "no usable duration"}
    if duration < sample_seconds * 2:
        log.info("grain probe skipped, clip is %.1fs, shorter than twice the sample", duration)
        return {"grain": False, "ratio": None, "reason": "clip too short to sample"}

    offset = int(duration * sample_position)
    clean = os.path.join(workdir, "grain_clean.mkv")
    denoised = os.path.join(workdir, "grain_denoised.mkv")

    sizes = {}
    for label, target, filters in (
        ("clean", clean, None),
        ("denoised", denoised, GRAIN_DENOISE),
    ):
        cmd = [
            FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(offset), "-t", str(sample_seconds), "-i", str(path),
            "-map", "0:v:0", "-an", "-sn",
        ]
        if filters:
            cmd += ["-vf", filters]
        cmd += [
            "-c:v", "libx265", "-preset", probe_preset, "-crf", probe_crf,
            "-x265-params", "log-level=none",
            "-f", "matroska", target,
        ]
        proc = runner.run(cmd)
        if proc.returncode != 0:
            _unlink(clean)
            _unlink(denoised)
            return {
                "grain": False,
                "ratio": None,
                "reason": "probe encode failed: %s" % (proc.stderr or "").strip()[-200:],
            }
        sizes[label] = os.path.getsize(target)

    _unlink(clean)
    _unlink(denoised)
    return _grain_result(sizes, threshold)


def _grain_result(sizes, threshold):
    if not sizes.get("clean"):
        return {"grain": False, "ratio": None, "reason": "probe produced an empty sample"}

    ratio = (sizes["clean"] - sizes["denoised"]) / float(sizes["clean"])
    log.info("grain probe ratio %.4f against threshold %s: %s",
             ratio, threshold, "grainy" if ratio >= threshold else "clean")
    log.debug("sample sizes clean %d bytes, denoised %d bytes",
              sizes["clean"], sizes["denoised"])
    return {
        "grain": ratio >= threshold,
        "ratio": round(ratio, 4),
        "threshold": threshold,
        "clean_bytes": sizes["clean"],
        "denoised_bytes": sizes["denoised"],
        "reason": "denoise removed %.1f%% of the encoded size" % (ratio * 100),
    }


#----- one decode split three ways when both probes run on a clip long enough to sample;  otherwise each runs alone.
def sample_probes(path, video, workdir, want_grain=True, want_fields=True, threshold=None, container=None,
                  sample_seconds=None, sample_position=None, probe_crf=None, probe_preset=None,
                  telecine_share=None):
    seconds = int(sample_seconds or GRAIN_SAMPLE_SECONDS)
    duration = probemod.usable_duration(video, container)
    if not (want_grain and want_fields and duration and duration >= seconds * 2):
        grain = None
        fields = None
        if want_grain:
            grain = grain_probe(
                path, video, workdir, threshold=threshold, container=container, sample_seconds=sample_seconds,
                sample_position=sample_position, probe_crf=probe_crf, probe_preset=probe_preset,
            )
        if want_fields:
            fields = field_probe(
                path, video, container=container, sample_seconds=sample_seconds,
                sample_position=sample_position, telecine_share=telecine_share,
            )
        return grain, fields

    threshold = GRAIN_THRESHOLD if threshold is None else threshold
    position = GRAIN_SAMPLE_POSITION if sample_position is None else float(sample_position)
    crf = str(GRAIN_PROBE_CRF if probe_crf is None else probe_crf)
    preset = str(probe_preset or GRAIN_PROBE_PRESET)
    share = float(telecine_share or FIELD_TELECINE_SHARE)
    offset = int(duration * position)
    clean = os.path.join(workdir, "grain_clean.mkv")
    denoised = os.path.join(workdir, "grain_denoised.mkv")
    encoder = [
        "-c:v", "libx265", "-preset", preset, "-crf", crf,
        "-x265-params", "log-level=none", "-f", "matroska",
    ]
    graph = "[0:v:0]split=3[clean][pre][scan];[pre]%s[denoised];[scan]idet[fields]" % GRAIN_DENOISE
    cmd = [
        FFMPEG, "-nostdin", "-hide_banner", "-y",
        "-ss", str(offset), "-t", str(seconds), "-i", str(path), "-filter_complex", graph,
        "-map", "[clean]",
    ]
    cmd += encoder + [clean, "-map", "[denoised]"] + encoder + [denoised, "-map", "[fields]", "-f", "null", "-"]
    proc = runner.run(cmd)
    text = proc.stderr or ""
    if proc.returncode != 0:
        _unlink(clean)
        _unlink(denoised)
        grain = {"grain": False, "ratio": None, "reason": "probe encode failed: %s" % text.strip()[-200:]}
        return grain, _field_result(text, share)
    sizes = {"clean": os.path.getsize(clean), "denoised": os.path.getsize(denoised)}
    _unlink(clean)
    _unlink(denoised)
    return _grain_result(sizes, threshold), _field_result(text, share)
