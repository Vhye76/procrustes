import logging
import os
import re

from . import probe, tags

log = logging.getLogger("compare")

#----- Verdicts, tolerances and codec weighting
WIN = "win"
LOSS = "loss"
AMBIGUOUS = "ambiguous"

PIXEL_TOLERANCE = 0.05
BITRATE_TOLERANCE = 0.25
EDITION_RUNTIME_TOLERANCE_S = 30
KEEP_LANGS = probe.KEEP_LANGS

CODEC_EFFICIENCY = {
    "h264": 1.0,
    "avc": 1.0,
    "hevc": 1.7,
    "h265": 1.7,
    "av1": 2.2,
    "vc1": 0.9,
    "mpeg4": 0.7,
    "msmpeg4v3": 0.7,
    "mpeg2video": 0.45,
}

PEDIGREE_ORDER = ("web", "encode", "remux")
PEDIGREE_PATTERNS = (
    ("remux", re.compile(r"\bremux\b", re.I)),
    ("web", re.compile(r"\b(?:web-?dl|web-?rip|amzn|nf|dsnp|hmax|atvp)\b", re.I)),
    ("encode", re.compile(r"\b(?:blu-?ray|bdrip|brrip|dvdrip|hdtv|[xh]26[45]|hevc|avc)\b", re.I)),
)


def pedigree(name):
    base = os.path.basename(str(name))
    for label, pattern in PEDIGREE_PATTERNS:
        if pattern.search(base):
            return label
    return None


def normalised_bitrate(bitrate, codec, efficiency=None):
    if not bitrate:
        return None
    table = efficiency or CODEC_EFFICIENCY
    return float(bitrate) * float(table.get(str(codec or "").lower(), 1.0))


def _pedigree_rank(label):
    try:
        return PEDIGREE_ORDER.index(label)
    except ValueError:
        return -1


#----- The measured attribute set
MEASURED = (
    ("path", "file", None),
    ("codec", "video codec", None),
    ("profile", "video profile", None),
    ("dolby_vision", "Dolby Vision", 1),
    ("hdr", "HDR", 1),
    ("hdr_format", "HDR format", None),
    ("mastering_display", "mastering display declared", None),
    ("content_light", "content light level declared", None),
    ("hdr_declaration_gap", "HDR declared short of the bitstream", None),
    ("display_width", "display width", 2),
    ("display_height", "display height", 2),
    ("display_pixels", "display pixels", 2),
    ("display_aspect", "display aspect", None),
    ("stored_width", "stored width", None),
    ("stored_height", "stored height", None),
    ("sar", "sample aspect", None),
    ("picture_pixels", "picture pixels after bars", 3),
    ("letterbox_px", "baked-in letterbox px", 3),
    ("variable_aspect", "variable aspect", None),
    ("audio_channels_max", "audio channels", 4),
    ("audio_codecs", "audio codecs", None),
    ("audio_tracks", "audio tracks", None),
    ("audio_default_count", "default audio tracks", None),
    ("bit_depth", "bit depth", 5),
    ("pix_fmt", "pixel format", None),
    ("video_bitrate", "video bitrate", None),
    ("weighted_video_bitrate", "weighted video bitrate", 6),
    ("pedigree", "source pedigree", 8),
    ("frame_rate", "frame rate", None),
    ("frame_count", "frame count", None),
    ("duration_s", "runtime seconds", None),
    ("missing_s", "seconds missing from the end", None),
    ("gap_s", "longest gap in seconds", None),
    ("short_s", "track shortfall in seconds", None),
    ("colour_primaries", "colour primaries", None),
    ("colour_transfer", "colour transfer", None),
    ("colour_space", "colour space", None),
    ("colour_tagged", "colour tagged", None),
    ("subtitle_codecs", "subtitle codecs", None),
    ("subtitle_tracks", "subtitle tracks", None),
    ("subtitle_default_count", "default subtitle tracks", None),
    ("subtitle_forced_tracks", "forced subtitle tracks", 7),
    ("subtitle_named_forced", "subtitles named forced without the flag", None),
    ("foreign_tracks", "foreign language tracks", None),
    ("chapters", "chapters", None),
    ("cover_art", "cover art tracks", None),
    ("segment_title", "segment title", None),
    ("tag_structure", "tag structure", None),
    ("statistics_ratio", "statistics byte-sum ratio", None),
    ("size_bytes", "file size", None),
)


#----- Measuring one file
def _mastering_summary(md):
    if not md:
        return None
    return "L %g-%g cd/m2" % (md.get("min_luminance") or 0.0, md.get("max_luminance") or 0.0)


def _content_light_summary(cl):
    if not cl:
        return None
    return "MaxCLL %s, MaxFALL %s" % (cl.get("max_content"), cl.get("max_average"))


def _joined(values):
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return ", ".join(seen) or None


def _forced_count(subtitles, keep_langs):
    return sum(1 for s in subtitles if probe.forced_subtitle(s, keep_langs))


def _named_forced_count(subtitles):
    return sum(
        1 for s in subtitles
        if not s.get("forced") and probe.named_forced(s.get("title"))
    )


def attributes(container, path=None, crop=None, tag_structure=None, statistics_ratio=None,
               keep_langs=None, efficiency=None):
    keep_langs = tuple(keep_langs or KEEP_LANGS)
    video = container.get("video") or {}
    audio = container.get("audio") or []
    subtitles = container.get("subtitles") or []
    duration = video.get("duration") or container.get("container_duration")
    measured = container.get("measured") or {}
    return {
        "path": str(path) if path else None,
        "codec": video.get("codec"),
        "profile": video.get("profile"),
        "hdr": bool(video.get("hdr")),
        "dolby_vision": bool(video.get("dolby_vision")),
        "display_width": int(video.get("display_width") or 0),
        "display_height": int(video.get("display_height") or 0),
        "display_pixels": int(video.get("display_pixels") or 0),
        "display_aspect": round(float(video.get("display_aspect") or 0.0), 3) or None,
        "stored_width": int(video.get("width") or 0),
        "stored_height": int(video.get("height") or 0),
        "sar": round(float(video.get("sar") or 0.0), 4) or None,
        "bit_depth": int(video.get("bit_depth") or 8),
        "pix_fmt": video.get("pix_fmt"),
        "video_bitrate": video.get("bitrate"),
        "weighted_video_bitrate": normalised_bitrate(video.get("bitrate"), video.get("codec"), efficiency),
        "frame_rate": round(float(video.get("frame_rate") or 0.0), 5) or None,
        "frame_count": int(video.get("frame_count") or 0) or None,
        "duration_s": round(float(duration), 3) if duration else None,
        "missing_s": measured.get("missing_s"),
        "gap_s": measured.get("gap_s"),
        "short_s": measured.get("short_s"),
        "colour_primaries": video.get("color_primaries"),
        "colour_transfer": video.get("color_transfer"),
        "colour_space": video.get("color_space"),
        "colour_tagged": bool(video.get("colour_tagged")),
        "hdr_format": video.get("hdr_format"),
        "mastering_display": _mastering_summary(video.get("mastering_display")),
        "content_light": _content_light_summary(video.get("content_light")),
        "hdr_declaration_gap": _joined(video.get("hdr_declaration_gap") or []),
        "audio_channels_max": int(container.get("audio_channels_max") or 0),
        "audio_codecs": _joined([a.get("codec") for a in audio]),
        "audio_tracks": len(audio),
        "audio_default_count": int(container.get("audio_default_count") or 0),
        "subtitle_codecs": _joined([s.get("codec") for s in subtitles]),
        "subtitle_tracks": len(subtitles),
        "subtitle_default_count": int(container.get("subtitle_default_count") or 0),
        "subtitle_forced_tracks": _forced_count(subtitles, keep_langs),
        "subtitle_named_forced": _named_forced_count(subtitles),
        "foreign_tracks": _joined(container.get("foreign_tracks") or []),
        "chapters": int(container.get("chapters") or 0),
        "cover_art": len(container.get("cover_art") or []),
        "segment_title": container.get("segment_title"),
        "picture_pixels": (crop or {}).get("picture_pixels"),
        "letterbox_px": (crop or {}).get("bars_px"),
        "variable_aspect": _variable_aspect((crop or {}).get("secondary")),
        "tag_structure": tag_structure,
        "statistics_ratio": statistics_ratio,
        "pedigree": pedigree(path) if path else None,
        "size_bytes": int(container.get("size_bytes") or 0),
    }


def with_crop(attrs, crop):
    out = dict(attrs)
    out["picture_pixels"] = (crop or {}).get("picture_pixels")
    out["letterbox_px"] = (crop or {}).get("bars_px")
    out["variable_aspect"] = _variable_aspect((crop or {}).get("secondary"))
    return out


def _variable_aspect(secondary):
    if not secondary:
        return None
    return "%dx%d in %.0f%% of samples" % (secondary["width"], secondary["height"], secondary["share"] * 100)


def measure(path, crop=None, keep_langs=None, efficiency=None, container=None):
    if container is None:
        container = probe.probe(path, keep_langs=keep_langs).container
    #----- copied, so the figures filled in below never reach the caller's container.
    container = dict(container)
    video = dict(container.get("video") or {})
    container["video"] = video
    #----- only a container probed without 'measure' can lack these.
    if not video.get("frame_count") or not video.get("bitrate"):
        totals = None
        try:
            totals = probe.video_packet_totals(path)
        except probe.ProbeError as exc:
            log.debug("video packets unreadable on %s: %s", path, exc)
        if totals:
            if not video.get("frame_count"):
                video["frame_count"] = totals["packets"]
            if not video.get("bitrate"):
                duration = video.get("duration") or container.get("container_duration")
                if duration:
                    video["bitrate"] = int(round(totals["bytes"] * 8 / float(duration)))
                log.debug(
                    "video packets on %s: %d packets, %d bytes over %s s, bitrate %s",
                    path, totals["packets"], totals["bytes"], duration, video.get("bitrate"),
                )
    structure = None
    ratio = None
    try:
        structure = "flattened" if tags.is_flattened(tags.read_tags(path)) else "targeted"
    except Exception as exc:
        log.debug("tag structure unreadable on %s: %s", path, exc)
    try:
        ratio = round(tags.byte_sum_ratio(path), 4)
    except Exception as exc:
        log.debug("byte-sum ratio unreadable on %s: %s", path, exc)
    return attributes(
        container, path, crop=crop, tag_structure=structure, statistics_ratio=ratio,
        keep_langs=keep_langs, efficiency=efficiency,
    )


#----- Same cut, or not
def same_cut(incoming, incumbent, tolerance_s=EDITION_RUNTIME_TOLERANCE_S):
    #----- frame counts first, since a PAL speed-up of one cut runs 4 percent shorter with every frame present.
    new_frames = incoming.get("frame_count")
    old_frames = incumbent.get("frame_count")
    if new_frames and old_frames:
        return abs(int(new_frames) - int(old_frames)) <= 1
    new_duration = incoming.get("duration_s")
    old_duration = incumbent.get("duration_s")
    if new_duration and old_duration:
        return abs(float(new_duration) - float(old_duration)) <= float(tolerance_s)
    return None


#----- Frame rate across the pair
def speed_mismatch(incoming, incumbent):
    new_frames = incoming.get("frame_count")
    old_frames = incumbent.get("frame_count")
    new_rate = incoming.get("frame_rate")
    old_rate = incumbent.get("frame_rate")
    if not (new_frames and old_frames and new_rate and old_rate):
        return None
    if abs(new_frames - old_frames) > 1:
        return None
    if abs(new_rate - old_rate) < 0.01:
        return None
    faster, slower = (
        ("incoming", "incumbent") if new_rate > old_rate else ("incumbent", "incoming")
    )
    ratio = max(new_rate, old_rate) / min(new_rate, old_rate)
    return (
        "the %s carries the same frame count at %.3f fps against %.3f, a %.1f%% speed-up;"
        " the %s runs at the correct rate"
        % (
            faster,
            max(new_rate, old_rate),
            min(new_rate, old_rate),
            (ratio - 1.0) * 100.0,
            slower,
        )
    )


#----- The verdict
class Comparison:
    def __init__(self, verdict, gate, reason, incoming, incumbent, notes=None, votes=None):
        self.verdict = verdict
        self.gate = gate
        self.reason = reason
        self.incoming = incoming
        self.incumbent = incumbent
        self.notes = list(notes or [])
        self.votes = list(votes or [])

    @property
    def gates(self):
        if self.votes:
            return [v["gate"] for v in self.votes]
        return [self.gate] if self.gate else []

    @property
    def is_loss(self):
        return self.verdict == LOSS

    def table(self, output=None):
        rows = []
        for key, label, gate in MEASURED:
            new = self.incoming.get(key)
            old = self.incumbent.get(key)
            row = {
                "attribute": key,
                "label": label,
                "gate": gate,
                "decided": gate is not None and gate in self.gates,
                "incoming": new,
                "incumbent": old,
                "differs": new != old,
                "measurable": new is not None and old is not None,
            }
            if output is not None:
                row["output"] = output.get(key)
            rows.append(row)
        return rows

    def as_dict(self, output=None):
        return {
            "verdict": self.verdict,
            "gate": self.gate,
            "gates": self.gates,
            "votes": self.votes,
            "reason": self.reason,
            "notes": self.notes,
            "incoming_path": self.incoming.get("path"),
            "incumbent_path": self.incumbent.get("path"),
            "output_path": (output or {}).get("path"),
            "table": self.table(output),
        }

    def __repr__(self):
        return "<Comparison %s gate=%s>" % (self.verdict, self.gate)


#----- The gates, tallied
def _cast(votes, gate, reason, new, old):
    verdict = WIN if new > old else LOSS
    votes.append({
        "gate": gate,
        "verdict": verdict,
        "reason": reason % ("incoming" if verdict == WIN else "incumbent"),
        "incoming": new,
        "incumbent": old,
    })
    log.debug("gate %s votes %s: incoming %s versus incumbent %s", gate, verdict, new, old)


def compare(incoming, incumbent, profile=None):
    profile = profile or {}
    pixel_tolerance = float(profile.get("pixel_tolerance", PIXEL_TOLERANCE))
    bitrate_tolerance = float(profile.get("bitrate_tolerance", BITRATE_TOLERANCE))
    efficiency = profile.get("codec_efficiency") or CODEC_EFFICIENCY
    notes = []
    votes = []
    log.debug(
        "comparing %s against %s",
        incoming.get("path"), incumbent.get("path"),
    )

    speed = speed_mismatch(incoming, incumbent)
    if speed:
        notes.append(speed)
        log.info("comparison speed check: %s", speed)

    new_hv = incoming["dolby_vision"] or incoming["hdr"]
    old_hv = incumbent["dolby_vision"] or incumbent["hdr"]
    if new_hv != old_hv:
        if not new_hv:
            reason = (
                "only the incumbent carries HDR or Dolby Vision,"
                " losing it is never an upgrade"
            )
            log.info("comparison loss at gate 1: %s", reason)
            return Comparison(
                LOSS, 1, reason, incoming, incumbent, notes,
                [{
                    "gate": 1,
                    "verdict": LOSS,
                    "reason": reason,
                    "incoming": int(new_hv),
                    "incumbent": int(old_hv),
                }],
            )
        _cast(votes, 1, "only the %s carries HDR or Dolby Vision", int(new_hv), int(old_hv))

    new_px = incoming["display_pixels"]
    old_px = incumbent["display_pixels"]
    new_bars = incoming.get("letterbox_px") or 0
    old_bars = incumbent.get("letterbox_px") or 0
    if new_bars or old_bars:
        notes.append(
            "baked-in bars present, incoming %d px and incumbent %d px, "
            "gate 2 deferred to gate 3" % (new_bars, old_bars)
        )
        log.debug(
            "gate 2 deferred, bars incoming %d px, incumbent %d px", new_bars, old_bars
        )
    elif new_px and old_px:
        if abs(new_px - old_px) / float(max(new_px, old_px)) > pixel_tolerance:
            _cast(votes, 2, "the %s has the larger display resolution", new_px, old_px)
    else:
        notes.append("display pixel count unavailable on one side, gate 2 skipped")

    new_pic = incoming.get("picture_pixels")
    old_pic = incumbent.get("picture_pixels")
    if new_pic and old_pic:
        if abs(new_pic - old_pic) / float(max(new_pic, old_pic)) > pixel_tolerance:
            _cast(
                votes, 3,
                "the %s has the larger real picture area once baked-in bars are discounted",
                new_pic, old_pic,
            )
    else:
        notes.append("cropdetect not run on both sides, gate 3 skipped")

    new_ch = incoming["audio_channels_max"]
    old_ch = incumbent["audio_channels_max"]
    if new_ch != old_ch and new_ch and old_ch:
        _cast(votes, 4, "the %s has the higher audio channel count", new_ch, old_ch)

    new_depth = incoming["bit_depth"]
    old_depth = incumbent["bit_depth"]
    if new_depth != old_depth:
        _cast(votes, 5, "the %s has the greater bit depth", new_depth, old_depth)

    new_rate = normalised_bitrate(incoming.get("video_bitrate"), incoming.get("codec"), efficiency)
    old_rate = normalised_bitrate(incumbent.get("video_bitrate"), incumbent.get("codec"), efficiency)
    if new_rate and old_rate:
        if abs(new_rate - old_rate) / float(max(new_rate, old_rate)) > bitrate_tolerance:
            _cast(
                votes, 6,
                "the %s has the higher video bitrate once weighted for codec efficiency",
                int(round(new_rate)), int(round(old_rate)),
            )
    else:
        notes.append("video bitrate unavailable on one side, gate 6 skipped")

    #----- counted before the strip, so only a kept-language forced track can win the vote.
    new_forced = int(incoming.get("subtitle_forced_tracks") or 0)
    old_forced = int(incumbent.get("subtitle_forced_tracks") or 0)
    if new_forced != old_forced:
        _cast(votes, 7, "the %s carries a forced subtitle track", new_forced, old_forced)

    wins = [v for v in votes if v["verdict"] == WIN]
    losses = [v for v in votes if v["verdict"] == LOSS]

    if wins and losses:
        detail = "; ".join(
            "gate %d favours the %s"
            % (v["gate"], "incoming" if v["verdict"] == WIN else "incumbent")
            for v in votes
        )
        reason = "the gates disagree (%s), a human decision is required" % detail
        log.info(
            "comparison contradictory across %d gates, holding for review: %s",
            len(votes), detail,
        )
        return Comparison(AMBIGUOUS, None, reason, incoming, incumbent, notes, votes)

    if votes:
        verdict = WIN if wins else LOSS
        decided = votes[0]
        reason = decided["reason"]
        if len(votes) > 1:
            reason = "%s (%d gates agree)" % (reason, len(votes))
        log.info("comparison %s at gate %d: %s", verdict, decided["gate"], reason)
        return Comparison(
            verdict, decided["gate"], reason, incoming, incumbent, notes, votes
        )

    new_rank = _pedigree_rank(incoming.get("pedigree"))
    old_rank = _pedigree_rank(incumbent.get("pedigree"))
    if new_rank >= 0 and old_rank >= 0 and new_rank != old_rank:
        notes.append("decided on release naming, which is a weak signal")
        _cast(votes, 8, "the %s has the better source pedigree", new_rank, old_rank)
        decided = votes[0]
        log.info("comparison %s at gate 8: %s", decided["verdict"], decided["reason"])
        return Comparison(
            decided["verdict"], 8, decided["reason"], incoming, incumbent, notes, votes
        )

    log.info("comparison ambiguous, no gate produced a clear difference")
    return Comparison(
        AMBIGUOUS,
        None,
        "no gate produced a clear difference, a human decision is required",
        incoming,
        incumbent,
        notes,
        votes,
    )
