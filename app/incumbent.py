import logging
import os

from . import episodes, titles

log = logging.getLogger("incumbent")


def find(completed, library, identity, kind, skip=None):
    #----- complete/ first:  what is waiting to be promoted is the best copy known.
    found = []
    misses = []
    for root_name, root in (("complete", completed), ("library", library)):
        if not root or not os.path.isdir(root):
            misses.append("no %s %s mounted" % (kind, root_name))
            continue
        if kind == "movie":
            path, route, other_cut = _movie(root, identity)
        else:
            path, route = _episode(root, identity)
            other_cut = False
        if path and skip and os.path.realpath(path) == os.path.realpath(skip):
            log.info("incumbent in %s is the file this title was imported from, comparison skipped", root_name)
            misses.append("the incumbent in %s, %s, is this title's own origin, imported for repair" % (root_name, route))
            continue
        if path:
            found.append((path, route, root_name, other_cut))
        else:
            misses.append("%s: %s" % (root_name, route))
    return found, misses


#----- Provider ids in folder names
def _folder_ids(name):
    found = {}
    for key, pattern in (
        ("tmdb", titles.TMDBID_IN_NAME),
        ("imdb", titles.IMDBID_IN_NAME),
        ("tvdb", titles.TVDBID_IN_NAME),
    ):
        match = pattern.search(name)
        if match:
            found[key] = match.group(1).lower()
    return found


#----- returns (route, conflict);  a differing TMDB id conflicts even when another id agrees.
def _read_folder_ids(identity, name, keys):
    folder_ids = _folder_ids(name)
    shared = [key for key in keys if identity.get(key) and folder_ids.get(key)]
    agreeing = [key for key in shared if str(identity[key]).lower() == folder_ids[key]]
    if "tmdb" in shared and "tmdb" not in agreeing:
        return None, True
    if agreeing:
        return "%sid-%s" % (agreeing[0], identity[agreeing[0]]), False
    return None, bool(shared)


#----- Movies
#----- the same cut, or the folder's plain file as the candidate a claimed edition is checked against.
def _movie_file(folder, identity):
    edition = identity.get("edition")
    wanted = None
    try:
        wanted = titles.movie_filename(
            identity["title"], identity.get("year"), edition=edition,
            folder=os.path.basename(folder) if edition else None,
        )
    except titles.TitleError:
        wanted = None
    entries = sorted(e for e in os.listdir(folder) if e.lower().endswith(".mkv"))
    if wanted and wanted in entries:
        return os.path.join(folder, wanted), None, False
    folder_name = os.path.basename(folder)
    plain = [e for e in entries if not e.startswith(folder_name + " - ")]
    editions = [e for e in entries if e.startswith(folder_name + " - ")]
    if edition:
        candidate = plain[0] if plain else (entries[0] if entries else None)
        if candidate:
            return os.path.join(folder, candidate), "holds no '%s' edition, checked against %s" % (
                edition, candidate), True
        return None, "holds no mkv", False
    if plain:
        return os.path.join(folder, plain[0]), None, False
    if editions:
        return None, "holds only editions (%s); a different cut is not compared" % ", ".join(editions), False
    return None, "holds no mkv", False


def _movie(root, identity):
    prefix = "%s (%s)" % (titles.to_filename(identity["title"]), identity.get("year"))
    by_name = None
    scanned = 0
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if name.startswith(".") or not os.path.isdir(folder):
            continue
        scanned += 1
        matched, conflict = _read_folder_ids(identity, name, ("tmdb", "imdb"))
        if matched:
            found, why, other_cut = _movie_file(folder, identity)
            if found:
                return found, "matched on %s%s" % (matched, ", " + why if why else ""), other_cut
            return None, "folder matched on %s but %s" % (matched, why), False
        if by_name is None and not conflict and name.startswith(prefix):
            by_name = folder
    if by_name is not None:
        found, why, other_cut = _movie_file(by_name, identity)
        if found:
            return found, "matched on folder name, no provider id match%s" % (
                ", " + why if why else ""), other_cut
        return None, "folder matched on name but %s" % why, False
    return None, "scanned %d folder(s), none matched" % scanned, False


#----- Television
def _episode(root, identity):
    prefix = "%s (%s)" % (titles.to_filename(identity.get("show") or ""), identity.get("show_year"))
    season = identity.get("season")
    first = identity.get("episode")
    last = identity.get("episode_last")
    wanted = titles.episode_code(season, first, last)
    by_name = None
    scanned = 0
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if name.startswith(".") or not os.path.isdir(folder):
            continue
        scanned += 1
        matched, conflict = _read_folder_ids(identity, name, ("tvdb", "tmdb"))
        if matched:
            found, code = _episode_file(folder, season, first, last)
            if found:
                return found, "matched on %s as %s" % (matched, code)
            return None, "show matched on %s, %s not present" % (matched, wanted)
        if by_name is None and not conflict and name.startswith(prefix):
            by_name = folder
    if by_name is not None:
        found, code = _episode_file(by_name, season, first, last)
        if found:
            return found, "matched on folder name as %s, no provider id match" % code
    return None, "scanned %d folder(s), none matched" % scanned


def _episode_file(folder, season, first, last=None):
    season_dir = os.path.join(folder, titles.season_folder(season))
    if not os.path.isdir(season_dir):
        return None, None
    low = int(first)
    high = int(last) if last is not None else low
    #----- an equal range wins;  otherwise the first overlapping one, so a range file answers for either of its episodes.
    overlapping = None
    for entry in sorted(e for e in os.listdir(season_dir) if e.lower().endswith(".mkv")):
        parsed = episodes.parse_filename(os.path.splitext(entry)[0])
        if parsed is None or parsed.get("weak") or parsed["season"] != int(season):
            continue
        code = titles.episode_code(parsed["season"], parsed["first"], parsed["last"])
        if (parsed["first"], parsed["last"]) == (low, high):
            return os.path.join(season_dir, entry), code
        if overlapping is None and parsed["first"] <= high and parsed["last"] >= low:
            overlapping = (os.path.join(season_dir, entry), code)
    return overlapping or (None, None)
