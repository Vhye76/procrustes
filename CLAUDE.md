# procrustes - operating ruleset for this repository

## 1.  What this file is

THIS FILE IS THE SOURCE OF TRUTH FOR THIS REPOSITORY:  what the container must do, what it must never do, and the constraint each rule rests on.

The full media library standards, covering the workstation scripts, the NAS layout, library-wide audits and the music library, live in a separate CLAUDE.md alongside those tools.

## 2.  Hard boundaries

THE CONTAINER NEVER WRITES TO A MEDIA LIBRARY.  Libraries are mounted read only at the container boundary, a stronger guarantee than any check in Python.  The guards in 'app/paths.py' stay anyway as defence in depth.

PROMOTION INTO THE LIBRARIES IS MANUAL, ALWAYS.  The pipeline ends at 'complete/'.  No code in this repository moves a finished title into a library, and none should be added.

NOTHING THAT MATTERS IS EVER DELETED.  A failure holds;  a rejected file and a completed source go to quarantine.  Nothing in a library, nothing incoming and nothing in 'complete/' is ever removed.  Three exceptions.  The encode area:  intermediates are removed once their successor exists, and a job directory no running title holds is reclaimed, per section 19.  An empty folder under 'import/', 'hold/' or 'complete/':  'paths.prune_empty_folders' removes a vacated file's parent folders upward while each is empty, stopping at the root or the first folder with anything left, passing the write guard at every step and removing directories only.  And a file in 'complete/' that a later arrival beat under section 8:  it is moved to '.quarantine' when the winner publishes, and its row moves to QUARANTINED naming the title that superseded it.

A PROVIDER ID IS NEVER GUESSED, AND NOTHING PASSES IDENTIFICATION UNIDENTIFIED.  A title that cannot be resolved holds, and an identification hold is not forceable:  it leaves only when the operator confirms an identity, the best match or one entered by hand, or discards it.  A manual identity carries only what the operator entered and is named with the absent parts dropped, per section 10.

## 3.  Repository layout

README.md carries the module tree.  Two things it does not say:  'app/static/' is vanilla JS with no framework, its four signed-in pages sharing 'common.js' and 'common.css', which 'webui.SHARED_ASSETS' serves without a session, and 'app/data/' holds FileBot's release-group and media-source lists, CC0, and the Moby word list, public domain, each vendored with SOURCES.

'app/' is a single Python package with two third-party dependencies and no more.  The standard library is sufficient for everything else and the HTTP client is hand-rolled on urllib.  KEEP IT THAT WAY.  No requests, no npm, no framework, no CDN.

THE TWO EXCEPTIONS ARE NAMED, AND EACH DOES ONE THING THE STANDARD LIBRARY CANNOT.  'argon2-cffi' is argon2id password hashing;  'hashlib' has no Argon2.  'qrcode' renders the authenticator enrolment as an SVG.  Both are Alpine community packages, 'py3-argon2-cffi' and 'py3-qrcode', never fetched from an index at build or run time;  the build gate in section 22 asserts both import, and the CI validate job installs the same two from PyPI because 'import app.main' runs there on a bare runner.  'app/auth.py' is the only module that imports either.  Every dependency is a supply chain, an upgrade treadmill and an audit burden, so a third needs the same case:  a capability the standard library cannot supply, and an Alpine package that supplies it.

One process holds everything:  the assessment workers, one pool of threads per encoder plus one for passthrough, the import watcher, the library auditor and the web UI.

## 4.  Mount contract

ONE REQUIRED MOUNT.  Host paths are a deployment detail and appear only in the reference compose file.  README.md carries the mount table.

FOUR DIRECTORIES ARE DERIVED FROM THE ROOT AND ARE NOT CONFIGURABLE:

```
<root>/import
<root>/complete
<root>/complete/.quarantine
<root>/hold
```

THAT IS LOAD BEARING.  A move between two paths under one mount is a rename:  instant, no data copied.  Split them onto separate mounts and every move becomes a copy at best and fails outright at worst, per section 21.

ONLY ENCODE AND CONFIG ARE OVERRIDABLE, because they benefit from faster storage and neither is a rename target.  Left unset they are subdirectories of the root.

THE PIPELINE IS IMPORT, ENCODE, COMPLETE.  'hold/' and 'config/' are not stages.

```
import/       drop zone, the only watched entry point
encode/       the entire per-title work area, one directory per running job
complete/     TERMINAL, collected by hand
complete/.quarantine/   retired sources and rejected incoming files
hold/         needs a decision
config/       state.db, the instance lock, provider cache, cached posters, logs, the generated certificate
```

QUARANTINE LIVES UNDER 'complete/', a dotted directory beside finished work, which the only readers of 'complete/', the section 8 incumbent lookup and '_close_collected''s per-row checks, never reach.

A MISSING ROOT IS A STARTUP ERROR.  'MEDIA_ENCODE' and 'MEDIA_CONFIG' are validated only when set explicitly;  unset, 'Layout.ensure' creates them under the root.  'config/' has to be persistent wherever it lands:  it holds the SQLite store and the flock that section 19's single-instance guarantee depends on.

THE ENTRYPOINT TAKES OWNERSHIP OF THE WRITABLE MOUNT POINTS BEFORE DROPPING PRIVILEGES, because Docker creates a missing '-v' host directory as root:root.  It chowns 'MEDIA_ROOT', 'MEDIA_ENCODE' and 'MEDIA_CONFIG' to PUID:PGID when they differ, the mount point only, never recursively, which would walk the whole share and fail on the read-only mounts.

DEGRADE, DO NOT FAIL, APPLIES TO THE LIBRARIES ONLY.  Without a library mount the incumbent comparison is skipped and every title is treated as new, logged at startup and shown in the UI.

EVERY FILE THE PIPELINE WRITES FOR A TITLE IS WRITTEN ON THE ENCODE MOUNT, AND WRITTEN THERE ONCE.  The encode mount is the fast storage and the one that wears, so each title takes one full-file write and every later step is a header edit or a read:

```
passthrough, Matroska, nothing to drop      one copy
passthrough, Matroska, foreign tracks       one mkvmerge strip, read straight from import/
passthrough, other container                one ffmpeg conversion from import/, dropping foreign tracks as it goes
encode                                      one ffmpeg run from import/:  conversion, strip and encode together
flags, HDR declaration, tags, statistics    header edits, plus one full read for the statistics
packet measurement                          one full read of the source and one of each file it is compared against
packet count verification                   one full read of the source and one of the output
```

The source in 'import/' is read where it lies and never modified, so the first rewrite stands in for a copy, and an encode-bound title has no pre-encode work file, per section 6.  A second write happens in one case:  a conversion whose output mkvmerge still reads as carrying a foreign track, which 'media.strip_foreign' then drops.  Startup compares 'os.stat().st_dev' of the encode mount against the complete mount and warns when they match.

STAGING HAPPENS BEHIND THE ENCODER SLOT.  A job directory is written by the pool thread that claimed the title, so at most 'cpu_slots + gpu_slots + 1' exist at once whatever 'max_jobs' says, and section 19's reclaim holds the disk to that.

Admission control requires 'encode_headroom' times the source size free before a job starts, beyond what running jobs are still owed:  each admitted job reserves its need in 'orchestrator._reserved', and an admission subtracts every other job's reservation less what its directory already holds.  The default of 3.0 overstates the one-write need, which is at most the source size;  it is the operator's figure.  There is no memory guard:  a memory limit is the operator's call, set in Extra Parameters or its compose and 'docker run' equivalents, and none ships;  an OOM kill mid encode is an accepted failure mode.

## 5.  Configuration

TWO SURFACES, BY WHAT THEY DESCRIBE.  The environment is the deployment surface, read once at startup, validated, and echoed into the log and onto '/api/status'.  Everything the pipeline decides with is a setting in the 'settings' table of 'state.db', edited on the Application Settings or Media Standards page and read at the point of use.

README.md carries the environment table.  Adding a variable means adding it to 'Config.as_dict()' and to that table;  NOTHING ENFORCES THAT, and one missing from 'as_dict()' silently vanishes from the banner and the status endpoint.

VARIABLES THAT BECAME SETTINGS ARE NOT READ FROM THE ENVIRONMENT.  'config.REMOVED' names them;  one present is listed in 'Config.ignored' and 'main' logs a warning naming it and the settings page.  Nothing seeds a setting from the environment.

### Settings

'app/settings.py' IS THE ONE REGISTRY.  'SETTINGS' declares every setting once:  key, group, label, help, type, default, whether it is per kind, and its bounds, choices or pattern.  The default of a setting that replaced a module constant is that constant.  README.md carries the table.

A GROUP NAMES THE PAGE THAT RENDERS IT.  Each 'GROUPS' entry carries a page, 'settings', 'standards' or 'account', emitted by 'describe()';  'settings.html' serves '/settings' and '/standards' and filters groups by its path.  The Media standards group renders as section 7's rule rows, and the Access group ('auth_enabled', 'session_hours') on User Settings only.  'auth_enabled' has one write route, 'POST /api/account/auth';  'Settings.update' and 'reset' refuse it from '/api/settings' with 'set from the User Settings page', and 'Auth' writes it with 'internal=True'.

A PER-KIND SETTING HAS ONE VALUE FOR MOVIES AND ONE FOR TELEVISION, stored as 'key.movie' and 'key.tv'.  Everything under Encoding is per kind except 'passthrough_codecs' and 'x265_dv_vbv_kbps', and so are the grain threshold and the display and runtime floors.  'Settings.profile(kind)' resolves one kind into a flat dict with the derived 'threads_per_job', handed by the orchestrator to 'encode', 'standards', 'compare', 'media', 'probe' and 'tags', which never read the settings object.  'provider.Provider' and 'provider.Client' hold the settings object and read per call.

A CHANGE APPLIES AT THE NEXT READ, AND A ROUTED TITLE KEEPS ITS PARAMETERS.  'Settings.update' validates every value in the batch, runs the cross-key rules ('poll_interval' below 'mtime_quiet', the two slot counts not both zero, the resolution class widths and heights each ascending) against the merged result, and writes the whole batch in one transaction or nothing.  '_route' snapshots 'encode.encoder_params(profile)' into the decision as 'params', stored in 'decision_json', and '_encode' builds the command from that snapshot;  a decision without 'params' goes back to assessment.  The sidecar 'encode.job' still wins per title.

THE POOLS RESIZE LIVE.  'orchestrator.Pools' carries a target per pool;  a worker runs while its index is below its pool's target, checked between titles, so a shrink never interrupts an encode.  '_ensure_workers' starts a thread for every index below the target with no live thread, called by 'apply_settings' when a pool size changed.  A WORKER THAT DIES IS RESTARTED:  each runs under 'Orchestrator._guarded', which logs whatever escapes, and the watcher calls '_ensure_workers' on every poll.  '_run' guards its own FAILED write, so a store error recording a failure does not end the thread.  'Pools.snapshot' carries the targets beside the live counts.

THE ENDPOINTS.  'GET /api/settings' returns 'Settings.describe()' with the pool snapshot;  'POST /api/settings' takes '{"set": {key: value}}' and '{"reset": [keys]}', returns the same body with 'changed' on success, and 400 with '{"errors": {key: why}}' having written nothing.  A link to '/settings#f-<key>' lands on that field:  the page renders its fields after load, so it scrolls to and focuses the hash target itself once they exist.

A SETTING CAN BE SECRET, AND THEN ITS VALUE NEVER LEAVES THE STORE.  'banner', 'as_dict' and the change log show 'set' or 'unset' through 'Settings.display';  'describe' carries 'is_set' and an empty value;  'profile' omits it;  the page's password field changes nothing when empty.  A setting's 'check' runs in 'Settings.update' on a changed, non-empty value before the write, its answer being the key's error.

THE TMDb API KEY IS REQUIRED, AND NOTHING GOES WITHOUT IT.  'tmdb_api_key' is secret, takes the v3 API Key or the Read Access Token per section 11, and its 'check' is 'provider.check_key', a call to '/3/authentication':  a rejected key or an unreachable TMDb refuses the save.  While 'Settings.tmdb_key_set' is false, the watcher poll, the assessment workers, the three pools and the audit sweep wait, a sweep in progress stops without pruning, the decision endpoint and the audit Import answer 409, '/api/status' carries 'tmdb_key_set' false, the dashboard shows 'NO TMDB KEY' in red as a link to the key field, alone in the TMDb group at the top of Application Settings, and 'Orchestrator.ready' logs each change of state once.  The job reclaim and the queue reorder run regardless.

### Read outside Config

Read at import time in the module named, NOT validated, absent from the banner and '/api/status';  seams for substituting a binary.

```
FFPROBE      ffprobe       probe.py
FFMPEG       ffmpeg        media.py
MKVMERGE     mkvmerge      probe.py, media.py
MKVPROPEDIT  mkvpropedit   media.py, tags.py
MKVEXTRACT   mkvextract    tags.py
VAINFO       vainfo        gpu.py
OPENSSL      openssl       tls.py
```

'RENDER_NODE' is read by Config alone:  'gpu.probe' takes the cfg, and the encode command takes the node from the decision's stored 'params'.

EVERY TOOL RUNS THROUGH 'app/runner.py'.  'runner.run' is the one captured subprocess call, with 'PROBE_TIMEOUT' for a probe, 'EDIT_TIMEOUT' for a header edit and no timeout for a full-file rewrite;  'runner.run_lines' streams a packet listing to a callback under 'EDIT_TIMEOUT', since a lossless audio track lists millions of packets;  'runner.run_cancellable' is the tracked encode of section 19;  'runner.failure' is the one rendering of an exit code with the tail of both streams, since mkvpropedit reports on stdout.

## 6.  The chain

```
DETECTED     size stable across two polls, mtime quiet
PROBED       one ffprobe pass and one packet read, classify movie or tv
SCREENED     minimum standards           fail -> collected, see below
IDENTIFIED   provider ID resolution      fail -> collected; transient -> retry with backoff
COMPARED     against complete/ and the library   loss -> QUARANTINE, ambiguous or in-flight sibling -> collected
ROUTED       encoder chosen, waiting for a slot on its pool
STAGED       passthrough only:  the one write into the job directory, a copy, a strip or a conversion
REMUXED      passthrough only:  flag repair and the HDR declaration repair
TAGGED       passthrough only:  movie MOVIE block, or the three-level TV hierarchy
READY        passthrough only:  the readiness gate           fail -> HELD, forceable
ENCODING     encode only:  the encoder is running from import/, frames done of total and ETA on /api/status
ENCODED      the encode finished and its output is tagged, or the title passed through
VERIFIED     duration, packets, chapters, statistics, readiness, HDR   fail -> HELD, forceable
PUBLISHED    move to complete/, TERMINAL as far as a user is concerned
CLEANUP      source to quarantine, encode job directory wiped
```

ASSESSMENT AND ENCODING ARE TWO HALVES ON SEPARATE THREADS.  'max_jobs' assessment workers take a title from DETECTED through ROUTED;  the title is then eligible for one or more of three pools by its decision, 'cpu' with 'cpu_slots' threads, 'gpu' with 'gpu_slots', or 'passthrough' with one, and the pool thread that claims it does everything from staging to cleanup.

THE STORE IS THE QUEUE, AND THE ORDER IS THE OPERATOR'S.  There is no in-memory queue.  Every row whose stage is neither stopped (HELD, QUARANTINED, FAILED) nor complete (PUBLISHED, CLEANUP) is queued, ordered by 'queue_order', and a worker takes the first unclaimed row that belongs to it:  an assessment worker one in an assessment stage, a pool thread one whose stored decision lists its pool, and an HEVC decision under section 14's 'both' lists two.  A claim is an entry in 'orchestrator._claims' under one lock, held from the pick to the end of the worker's run, in memory because section 19 guarantees one process.  An idle worker waits on 'orchestrator._wake', woken by every store transition through 'Store.on_change', a generation counter closing the gap between a failed pick and the wait;  'IDLE_WAIT' is the fallback.  The pick reads 'Store.queue_rows', the queue columns and the decision alone.  A later-stage row with no stored decision is re-assessed by the assessment pick.  Resume is the same pick loop on startup;  a PUBLISHED row is not queued and is not re-run, a cleanup failure notwithstanding.

'Store.place' gives a row its place when it enters or re-enters the queue, writing only the rows whose order changes:  detection, reimport, retry, force, identify and an expired backoff put it at the back;  an episode joins the end of its show's block, and 'place' runs again at IDENTIFIED once the show is known, so a show's queued episodes are always contiguous.  'POST /api/queue' takes the whole unlocked order as '{"id": n}' and '{"show": name}' items, a show item standing for its queued episodes in order, and refuses a batch that omits a queued row, repeats one, or names a row any worker holds.  Forget refuses a held row:  'Orchestrator.forget' checks the claim and deletes under the claims lock.  'queue_view' gives a claimed row 'slot', its pool, and 'processing', its claim order, and numbers waiting rows from 1 by 'queue_order';  '/api/titles' carries 'queue_position', 'processing_position', 'locked' and 'slot'.  EVERY TITLE IS IN ONE DASHBOARD BOX.  A title a worker holds is in Processing whatever its stage;  a waiting title is in Queue, draggable, an episode grouped under its show;  Held and Ready to promote take only rows no worker holds.

A STAGE TRANSITION IS ONE TRANSACTION.  'Store.advance' writes the row and its history lines together, 'notes' ahead of the stage's own, so a hold lands its moved path, reasons and history at once.  'state.db' runs WAL with 'synchronous=NORMAL':  a host power loss can drop the last commits and leave a row a step behind its files, and cannot corrupt the store;  a process crash loses nothing.

EVERY LIST READ OF THE STORE IS CAPPED AT 1000 ROWS, NEWEST 'updated_at' FIRST.  '/api/titles' reads light rows, without the probe, the comparison tables, the candidates and the output probe, which the detail endpoint carries;  'comparison' and 'sibling_comparison' are true on a light row that has one.  'Store.all' carries the cap, inherited by '/api/titles' and through it the dashboard's boxes, counts and reorder body, and per stage by '/api/held' and '_close_collected'.  A running encode stamps no 'updated_at', its progress being in memory, so past the cap the Processing tiles are the first rows the dashboard loses.

THE THREE ASSESSMENT STAGES RUN THROUGH BEFORE ANYTHING HOLDS.  SCREENED, IDENTIFIED and COMPARED are read-only, so a failure in one records its reasons and the next still runs, and the title holds once with everything the three found;  a clear comparison loss quarantines immediately.  STAGED, REMUXED and ENCODING cost hours and disk, so they are not run speculatively, and a title can hold a second time at READY or VERIFIED.

PUBLISHED IS THE END OF THE PIPELINE FOR A PERSON;  CLEANUP IS HOUSEKEEPING, and a CLEANUP failure must never present a published title as failed.  'state.COMPLETE' is the pair, and the dashboard reads it as one figure.

A TITLE IS IN THE PIPELINE UNTIL IT IS PROMOTED, AND THE WATCHER NEVER RECYCLES A ROW THAT IS.  'state.in_pipeline', true for every stage but QUARANTINED, is read by 'report.import_state', 'repair.RepairCopies.start' and the reappearance branch in 'orchestrator.scan', which skips a published, unpromoted path with one log line until Forget.

A ROW'S SOURCE PATH FOLLOWS ITS FILE.  'source_path' is unique across rows, so '_quarantine' and '_retire' set it to the quarantine destination beside 'quarantine_path', and a new file at a quarantined or retired title's old path is a new row;  the reappearance branch meets only a row whose file is still there, a DRY_RUN quarantine or a failed retire.

A ROW LEAVES READY TO PROMOTE WHEN ITS OUTPUT LEAVES 'complete/', AND LEAVES QUARANTINED WHEN ITS FILE LEAVES '.quarantine'.  'orchestrator._close_collected', on every poll outside DRY_RUN, moves a PUBLISHED or CLEANUP row whose 'output_path' is gone to QUARANTINED while its retired source remains, and forgets it, or a QUARANTINED row, once no file remains at any of its paths.  The test is 'state.files_present', reported by 'webui.annotate' as 'files_gone'.  Nothing on disk is touched.

PROGRESS IS COUNTED IN ITS OWN UNIT, NEVER A PERCENTAGE FROM A PROXY.  ffmpeg's progress 'out_time' is the lowest last-muxed timestamp across the output streams, so a copied forced subtitle track parks it at its last cue.  'orchestrator._progress_handler' reads 'frame=' against 'probe.total_frames', the measured frame count or duration times frame rate;  the row carries 'frame', 'total_frames', 'fps' and 'eta_s', and the tile reads 'x / y frames'.  The repair copy reports 'copied_bytes' against 'total_bytes', and a copy stage the growing file's size against the source.  A running title carries a live phase in '_progress' from 'Orchestrator._phase', which 'webui.annotate' shows as 'display_stage' in place of the stored stage, the last step completed.

THE TWO PATHS OUT OF ROUTED SHARE NOTHING BEFORE VERIFIED.  A passthrough title is staged, flag-repaired, tagged and checked at READY, each step acting on the work file its one write produced.  An encode-bound title has no work file until the encoder has run, per section 4:  it goes from ROUTED to ENCODING, what READY checks is checked inside VERIFIED, and the one check that would fall between, a Dolby Vision RPU with no container record, is made at routing from the PROBED probe, per section 12.

THE TAG BLOCK OF AN ENCODE IS WRITTEN ONCE, AFTER IT.  ffmpeg's demuxer renders a targeted tag as 'TARGETTYPE/NAME' and the muxer writes it back untargeted, so '-map_metadata 0' flattens any block written before the encode into section 12's defect.  'tags.carry_forward' reads the scraped tags from the encoded output and skips every name containing a slash.

ONE MKVPROPEDIT RUN FINISHES A FILE.  'tags.write_tags' carries the track flag edits of 'media.flag_edit_args', the tag block, the segment title and a trailing '--add-track-statistics-tags' in one invocation, since each statistics pass is a full read of the file.  It re-checks the byte-sum ratio afterwards and runs the statistics alone once more when it comes back zero, per section 12.

TWO ORDERINGS ARE LOAD BEARING.  IDENTIFICATION AND THE COMPARISON HAPPEN BEFORE ANY ENCODE, so a title that cannot be identified or that clearly loses costs no encoder time.  THE LANGUAGE POLICY IS APPLIED IN THE PASS THAT WRITES THE FILE:  'media.stream_selection' maps only the kept-language audio and subtitle tracks, for the container conversion and the encode alike, so a dropped track is never written.

'/media/import' is the only watched entry point.  A file must be size-stable across two polls AND untouched for 'mtime_quiet' seconds;  files ending in '.part' and files beginning with a dot are ignored.  A stable file whose extension is in 'probe.VIDEO_EXTENSIONS' ('.mkv .mp4 .m4v .avi .ts .m2ts .mov .wmv') becomes a title.

EVERY OTHER STABLE FILE IN 'import/' GOES TO QUARANTINE AT ONCE.  Nothing reads an '.nfo', an external subtitle or artwork, and a folder holding one could never be pruned.  'orchestrator._quarantine_leftover' moves the file to 'complete/.quarantine' at its path relative to 'import/' ('paths.leftover_path') and prunes the folder.  The stability test is the video's own, so a partial download left quiet under a name neither '.part' nor dotted is quarantined as it stands.  Under DRY_RUN nothing moves.

'encode.job' IS THE ONE NON-VIDEO FILE THE PIPELINE READS, AND ITS VALUES LIVE ON THE ROW.  'orchestrator._override' parses a sidecar beside the source into the row's 'override' at detection, routing and encoding, and returns the stored values when none is there, so the overrides hold across every hold, retry and force.  The file is left alone while its folder holds a video or a '.part', and is quarantined like any other file once it does not.  'reset_for_reimport' clears the stored values.  A transfer paused longer than the quiet window produces a truncated file, which section 7's missing-end rule holds.

'poll_interval' IS BELOW 'mtime_quiet', ENFORCED by 'Settings.update', because the size condition compares against a PREVIOUS poll, so the quiet window has to contain one.

## 7.  Minimum standards

The first gate.  It decides whether a file is worth any identification or encoding effort at all.

```
BOTH KINDS
  ffprobe readable, at least one video stream
  at least one audio track tagged eng or und
  not a 25 fps PAL speed-up of film material
  baked-in letterbox no worse than 20 px
  not a sample or extras file
  weighted video bitrate at least 1000 / 2000 / 4000 / 8000 kbps for SD / 720p / 1080p / 2160p
  packets end no more than 5 s before the duration the container states
  no gap over 5 s inside the video or a kept audio track
  video and kept audio start and end within 30 s of each other

MOVIES
  display resolution at least 1920x800, computed width * SAR / height
  runtime at least 40 min

TELEVISION
  SD accepted, since no HD master exists for much of the library
  runtime at least 15 min
```

THE GATE IS THE MINIMUM STANDARDS RULE SET, AND THE FIGURES ABOVE ARE ITS DEFAULTS.  'rules.RULES' is the one list:  every Library Quality Report column carries a rule with a fixed method ('at least', 'at most', 'above', 'is', 'absent', 'present', or 'passes' off the audit's check rows), a standard stored as a setting, and an ignore flag, 'ignore_<rule>'.  An ignored rule is still measured and shown, and neither highlights nor gates.  'standards.screen' is 'rules.evaluate' over 'standards.values' with only the gating rules, so the gate and the report share one implementation.  The display and runtime floors are per-kind settings, 'min_display_width', 'min_display_height' and 'min_runtime_min', 0 meaning no floor, rendered as a movie row and an episode row;  'letterbox_bars_px' and 'keep_langs' are global.  A rule with no documented standard ships ignored with an empty standard.

AN ARRIVAL IS MEASURED FROM ITS PACKETS, NEVER FROM ITS STATISTICS TAGS, because a re-encode or a remux carries its source's tags forward unchanged.  'probe.probe' with 'measure' lists every packet once, on the stream index the probe chose, since 'v:0' can be cover art, and replaces the video bitrate, frame count, frame rate and duration with the measured ones.  A frame rate within 'FRAME_RATE_TOLERANCE' of the container's keeps the container's exact figure.  The replaced figures stay in 'video.claimed', and the PROBED history line shows both.  The arrival, every incumbent and an in-flight sibling are measured, so one method produces both sides of a comparison;  the audit and the output probe read the tags, the output's being written by this pipeline.  A file whose packets cannot be read lands in FAILED and never falls back to the tags.

THREE COMPLETENESS RULES READ THAT MEASUREMENT.  'missing_s' is the stated duration less the end of the last packet of any track, 'gap_s' the longest stretch without a packet inside the video or a kept audio track, and 'short_s' the most that one of those tracks starts late or ends early against the others.  Subtitles are exempt from the last two, being sparse by nature.  The shortfall limit is the loosest because complete releases carry audio that ends seconds before or after the picture.  The three limits are unmeasured, and the columns are blank in the report.  A TRUNCATED AVI OR TS PASSES 'missing_s', because ffprobe derives their duration from the data present.

A RULE IS REPAIRABLE OR IT GATES, NEVER BOTH.  A repairable rule is section 27's repair set, which the passthrough path corrects, so it marks a library file red and never holds an arrival.  Every other rule marks a library file yellow and holds an arrival at SCREENED, except the two that need the library:  'Episodes in file' reads the season folder, and 'Dolby Vision record' is held by section 12 instead.  A rule switched on from ignored gates like any other.  The letterbox rule reads cropdetect, which does not run at SCREENED, so it fires in the report only.

A FILE'S RESOLUTION CLASS IS THE HIGHEST WHOSE WIDTH OR HEIGHT IT REACHES.  'rules.resolution_class' against 'class_720_width' / 'class_720_height' (1100, 700), 'class_1080_*' (1600, 900) and 'class_2160_*' (3200, 1800), so a scope master classes by width and a 4:3 master by height.  It is the one SD predicate:  the bitrate floors, router gate 2 and the SDR stamp all read it.  The bitrate compared is gate 6's video-track figure weighted by 'codec_efficiency' into h264 terms;  the floors are unmeasured.  'File size', 10 GB, ships ignored, because section 14 makes it a guide.

THE HEIGHT FLOOR IS 800, NOT 1080, AND THE WIDTH FLOOR IS WHAT REJECTS SD.  A 2.40:1 scope master is 1920x800 and a 2.35:1 is 1920x818, so a 1080 floor rewards the file with bars.  The width floor of 1920 rejects 720p, NTSC and PAL DVD.

The 40 minute movie floor exists because a bonus featurette can qualify as a disc's main feature;  section 26 records the ARM setting that is the first line of defence.

THE EXTRAS CHECK IS A VOCABULARY IN TWO STRENGTHS, KEYED ON POSITION.  'standards.EXTRAS_WORDS' ('sample', 'featurette') flag anywhere in the file name as whole tokens.  'EXTRAS_SEGMENT_WORDS' ('bonus', 'short') are ordinary words, so they flag only as a trailing segment after the year or a hyphen, as the whole stem, or as the parent folder's name;  an episode's title portion after a strong marker is exempt, and one after a weak number is not.  The vocabulary is guessit's.

A HOLD MOVES THE FILE, AND SO DOES EVERY EXIT FROM HOLD.  'orchestrator._hold', the one route into HELD, moves the source under 'hold/' at its path relative to 'import/', so the folders the ladder reads travel with it, reserves the name through quarantine's exclusive-create loop, prunes the vacated folders, and rewrites 'source_path'.  'orchestrator.release_from_hold' is the inverse:  Retry, Force, Identify and an expired backoff move the file back under 'import/' at the same relative path, prune the vacated 'hold/' folders and rewrite 'source_path' before the row returns to DETECTED, so the watcher, which never scans 'hold/', finds the row already claiming the path;  Discard quarantines it.  'hold/' therefore holds exactly the titles awaiting a decision.  'paths.prune_source_folders' picks the root a departing source is under, 'import/' or 'hold/'.  Under DRY_RUN nothing moves.

A RETRY HOLD IS THE ONLY HOLD THAT RELEASES ITSELF.  'Store.hold_for_retry' writes 'retry_after' and counts 'attempts', and 'due_for_retry' releases any HELD row whose 'retry_after' has passed.  'Store.hold' therefore clears 'retry_after', so the give-up hold and every gate hold wait for the operator, and Retry, Force and Identify reset both fields.

THE OVERRIDE CLEARS EVERY GATE IT CAN REACH, AND A HELD TITLE STATES EVERY REASON IT WAS HELD.  Every gate evaluates in full and collects its verdicts, and 'overridden' is read at seven gates:

```
_screen     standards bypassed
_route      an encode-bound title whose Dolby Vision RPU has no container record proceeds, noted on the decision
_compare    comparison bypassed, including a clear LOSS, and the in-flight sibling hold with it
_ready      proceeds, the readiness problems recorded in the stage history
_verify     proceeds, the verification problems recorded in the stage history
_publish    a destination collision publishes beside it under a unique name, never over it
_remux      the mp4-path duration drift is a recorded note, as the avi path is
```

FOUR STOP POINTS STAY OUT OF REACH, AND THAT IS PHYSICAL RATHER THAN POLICY.  An unreadable probe, a non-zero ffmpeg or mkvmerge in the remux, a non-zero encoder, and an I/O failure at publish each mean no output file exists, and land in FAILED:  the decision endpoint refuses 'override' there and the UI offers Retry instead of Force.  Every HELD title is forceable except an identification hold, which section 11's Identify and Retry leaves without 'overridden', so every later gate runs, the comparison included.

A held title's reasons are a list on the row and in the detail dialog, the one-line 'reason' their joined summary.  Every gate a forced title bypassed is written into its stage history.  A clear LOSS and a failed verification are forceable alike, since promotion stays manual.

## 8.  New versus incumbent comparison

Runs after identification and before any encode.  EVERY GATE IS EVALUATED AND THE VOTES ARE TALLIED.  The first difference does not decide.

THE INCUMBENT IS LOOKED FOR IN 'complete/' FIRST, THEN IN THE LIBRARY, AND EVERY ONE FOUND IS COMPARED, a file in 'complete/' being the operator's next promotion.  'incumbent.find' scans both roots through one folder match, recording the root and route, and '_compare' runs the gates against each in that order.  A loss to either quarantines;  an inconclusive verdict against either holds;  a win against every one proceeds, and a win against a 'complete/' file is recorded in the row's 'supersedes' so '_publish' retires that file to '.quarantine' before taking its name, per section 2.  The library's absence is one route line in the COMPARED detail, not a skipped comparison.

A SAME-IDENTITY ARRIVAL STILL IN THE PIPELINE HOLDS THE LATER ONE, WITH BOTH TABLES ON IT.  After the incumbent loop, 'Store.sibling_in_flight' looks for another row of the same identity, 'tmdb' for a movie, 'tvdb', season and an overlapping episode range for television, that is neither complete nor quarantined and is either lower in id, or higher in id and already past COMPARED.  The incumbent verdict stands first:  a loss to 'complete/' or the library quarantines, and a win over a 'complete/' file is in 'supersedes'.  Found, '_compare_sibling' runs the gates source against source, stores the table as 'sibling_comparison' (the Compare sibling button), and the title holds naming the sibling, its stage and the pair verdict beside whatever the incumbent loop collected.  THE PAIR VERDICT IS INFORMATIONAL:  a pair loss never quarantines;  the operator settles the pair.  Retry re-runs it once the sibling is in 'complete/', and every run regenerates both tables.  The lowest-id sibling is compared, so three arrivals settle pairwise in id order, and the pair table lands on the later arrival only.  The two-sided test means exactly one of a pair assessed at once proceeds;  both crossing COMPARED in the same instant lands on the PUBLISHED collision hold.  Edition is not part of the key, a manual identity with no id has no key, and an overridden title skips the check.

```
1  HDR or Dolby Vision present    losing it is never an upgrade, asymmetric, see below
2  display pixel count            w * SAR / h, never stored dimensions
3  baked-in letterbox             larger real picture area wins, gate 2 defers to it
4  audio maximum channel count    5.1 beats 2.0
5  bit depth                      10-bit beats 8-bit
6  video bitrate                  weighted for codec efficiency, comparative only
7  forced subtitle track          a kept-language track flagged or named forced, higher count wins
8  source pedigree                remux > encode > web, tiebreak only
```

Every vote a win proceeds.  Every vote a loss goes to quarantine with no encode spent.  VOTES IN BOTH DIRECTIONS GO TO HELD with a side-by-side attribute table in the UI, and so does a pair on which no gate voted.  'compare.compare' returns only after every gate has voted;  returning at the first difference settles a split verdict silently by whichever gate sits earliest.

A held contradictory verdict has two exits:  the section 7 override, or Discard, which quarantines the arrival.

GATE 1 IS ASYMMETRIC AND IT IS THE ONLY SHORT CIRCUIT.  An incoming file that LACKS HDR or Dolby Vision the incumbent carries is an immediate loss;  one that GAINS it casts an ordinary win vote.

Gate 7 counts subtitle tracks in 'keep_langs' that carry the forced flag or a forced name under section 13.  The count is read from the arrival before its strip, so the language filter keeps a foreign forced track the strip will drop from winning a vote.

Gate 8 is a tiebreak rather than a vote:  pedigree is inferred from release naming, so it is consulted ONLY when no measurable gate voted, and flagged as a weak signal when it decides.

Gates 2, 3 and 6 need both sides measurable;  with one side missing, or gate 2 deferred, the gate casts no vote and the skip is recorded in the notes.

THE COMPARISON CARRIES EVERY ATTRIBUTE THE PIPELINE MEASURES, NOT ONLY THE SEVEN IT GATES ON.  'compare.MEASURED' is the list the UI renders;  a differing row with no gate is marked as such.  Gate 6's row is 'weighted_video_bitrate', under the ungated raw 'video_bitrate';  'compare.attributes' computes both from the profile's 'codec_efficiency', which every 'compare.measure' call passes, 'output_probe' included.  The store and the API carry bits per second;  the Compare dialog reads both rows as whole kbps.

AN INCONCLUSIVE HOLD NAMES THE INCUMBENT, AND SAYS WHEN ITS TITLE DIFFERS, since a library numbered one behind the catalogue puts a different episode at the matched number.  'orchestrator._ambiguous_detail' puts the incumbent's file name on the hold reason, the COMPARED record and the log line, and says first when its segment title differs from the incoming title under the section 9 transform.

Cropdetect runs at COMPARED on both sides, on letterbox candidates only, a 16:9 or 4:3 display aspect, the only shapes that can hide baked-in bars.  GATE 2 DEFERS TO GATE 3 WHENEVER EITHER SIDE CARRIES BAKED-IN BARS, because display pixel count counts black bars as picture;  gate 2 records a defer note.  THE DEFER CONDITION HAS NO AMBIGUOUS MIDDLE:  one setting, 'letterbox_bars_px', is the floor cropdetect reports a crop at and the limit the standards gate fails above, so 'letterbox_px' is only ever 0 or that figure and above;  'media.CROP_MIN_BARS_PX' and 'standards.LETTERBOX_MAX_BARS_PX' are its default on each side.

### Video bitrate, gate 6

COMPARATIVE HERE.  Gate 6 compares two files and sets no floor;  the one bitrate floor is section 7's per-class rule on the same weighted figure.

THE FIGURE IS THE VIDEO TRACK'S OWN PACKET BYTES OVER ITS MEASURED DURATION, ON BOTH SIDES, per section 7, and the section 7 floor reads the same figure on an arrival.  The report and the published column read the tags:  'probe._video_bitrate' takes the 'BPS' or 'BPS-eng' tag, then NUMBER_OF_BYTES times 8 over the track's DURATION, then ffprobe's stream 'bit_rate', which Matroska often omits, and 'compare.measure' counts the packets of an output with none.

RAW BITRATE ACROSS CODECS IS NOT A QUALITY COMPARISON, so the figures are weighted first:

```
codec_efficiency, relative to h264 = 1.0
  h264, avc      1.0
  hevc, h265     1.7
  av1            2.2
  vc1            0.9
  mpeg4          0.7
  mpeg2video     0.45
```

STARTING POINTS, NOT SETTLED VALUES, a Comparison setting;  anything unlisted is 1.0.  Without the weighting the gate would quarantine this pipeline's own HEVC output against its h264 source.

'bitrate_tolerance' is 0.25 against 'pixel_tolerance' at 0.05, both settings, and unmeasured;  encodes of one title vary far more in bitrate than in pixel count.

NO BITS-PER-PIXEL NORMALISATION.  A differing resolution is gates 2 and 3's business, and a resolution vote that contradicts a bitrate vote lands in review under the tally.

A PAL SPEED-UP IS DETECTED FROM THE PAIR, NOT FROM ONE FILE.  Equal frame counts within one frame at different frame rates means one side is speed-adjusted and the slower rate is correct, at any resolution;  the single-file check in 'standards' keys on stored height.

The container never touches the incumbent.

## 9.  Title authority and the filename transform

THE TAG IS THE PROVIDER'S TITLE, VERBATIM.  Character for character, including ':', '?', '"' and any other punctuation.  Nothing is ever stripped from a tag.

THE FILENAME IS THAT SAME TITLE MINUS ONLY UNSAFE CHARACTERS.  No re-wording, no abbreviation, no reordering, no truncation.  The transform is mechanical and strictly one way:  a filename can always be derived from a tag, a tag can never be derived from a filename.

THE UNSAFE SET is exactly these nine, plus control characters 0x00 to 0x1F:

```
/   \   :   *   ?   "   <   >   |
```

Two further rules apply to the filename component:  it must not end in a period or a space, and it must not be one of the reserved device names CON, PRN, AUX, NUL, COM1 to COM9, LPT1 to LPT9.

The libraries are served over SMB, which forbids all nine, so '?' is removed while '!' is kept.

EVERYTHING ELSE IS SAFE AND IS RETAINED:

```
(  )  [  ]  {  }  ,  .  '  -  !  &  #  %  $  ~  +  =  @  ^
and all accented and non-ASCII letters
```

Parentheses and square brackets are structural:  '(Year)' appears in every movie name and '[tvdbid-N]', '[tmdbid-N]', '[imdbid-ttN]' carry provider IDs.

A COLON IS REMOVED, in one form for every title:  'Avengers: Endgame' is filed as 'Avengers Endgame', for movies and television alike;  the ' - ' form is non-conforming.  An em dash or en dash becomes ' - '.  A forward slash inside a title becomes '-'.

DIRECTION OF THE TRANSFORM:

```
tag          Futurama: Bender's Game
folder       Futurama Bender's Game (2008) [tmdbid-13253] [imdbid-tt1054486]
file name    Futurama Bender's Game (2008).mkv
```

Three rules follow:

- Never derive a tag from a folder or file name.  The section 11 ladder obeys this by construction:  an id read from a folder leads to a provider entity and the entity supplies the title.
- Never assert that a tag equals a filename.  Apply the transform to the tag, then compare results.
- Where a tag and a filename differ by unsafe characters alone, that is expected and is not a defect.  The colon specifically must differ by REMOVAL, not by ' - '.

'app/titles.py' implements this and is removal-only by construction.  It has no permissive mode.

## 10.  Naming

### Movies

```
Title (Year) [tmdbid-N] [imdbid-ttN]/Title (Year).mkv
```

Editions, and ONLY editions, repeat the exact folder name plus ' - Label', in the form README shows, because Jellyfin does not support Plex's {edition-Name} syntax.  Do not generalise the long form to single-version films.

AN EDITION IS A DIFFERENT CUT, READ FROM THE ARRIVAL NAME AND CHECKED AGAINST THE FILE IT WOULD SIT BESIDE.  'titles.EDITIONS' is the cut vocabulary:  Director's Cut, Director's Definitive Cut, Final Cut, Assembly Cut, Alternative Cut, Extended, Theatrical, Unrated, Uncut, Uncensored, Special Edition, Fan Edit, Festival.  'titles.EDITION_NOISE' is the rest of guessit's list, transfer and packaging words ('Remastered', 'IMAX') that 'strip_edition' removes from a search name and that never become a label, because a transfer word is not a cut.  'titles.edition_from_name' looks only after the last year in the name, or at the end of a yearless stem.  A cut phrase before the year is a label only when the reading with it removed is the one that resolved, per section 11, so 'The Extended Family (2010)' stays a title.  'provider.identify_movie' reads it from the file name, the parent folder and a repair copy's origin name, and the identity carries 'edition';  '_publish' builds the long form and the MOVIE tag block is unchanged.

A CLAIMED EDITION IS CORROBORATED BY RUNTIME.  When the matched folder holds no file of that edition, 'compare.same_cut' checks its plain file:  frame counts within one, or video durations within 'edition_runtime_tolerance_s', unmeasured, mean one cut, so the label is dropped, noted in the COMPARED detail, and the pair compared as plain.  A different runtime keeps the label with no incumbent.  With no incumbent anywhere the claim stands on the name alone, which is why the vocabulary is cut words only.

### Television

```
Show Name (Year) [tvdbid-N] [tmdbid-N]/Season NN/Show Name - SNNENN - Episode Title.mkv

Standard episode        Show - S03E07 - Recluse.mkv
Multi-part episode      Show - S03E02 - Quarantine, Part 1.mkv
Two episodes, one file  Show - S05E01-E02 - Kidnapping.mkv
```

Multi-part episodes use ', Part 1' in place of the provider's '(1)', '(Part 1)' or '(Part One)', in the EPISODE title, the segment Info title and the filename.  A title that is only a marker, 'Part 1', keeps its form, since no base is left to carry the suffix, and a range over such titles takes the first entry's title.

A file covering two episodes takes the range form and drops the part marker;  naming it as only the first makes Jellyfin report the second as missing.  Its EPISODE PART_NUMBER is the first episode of the range.

### Manual identities

A MANUAL IDENTITY TAKES THE SAME FORM WITH EVERY ABSENT PART DROPPED.  Title and year are always present;  an id appears only when the operator entered it.  Nothing is read from the arrival name, an edition included, and a manual show is a single episode.

```
Title (Year) [tmdbid-N]/Title (Year).mkv
Show (Year) [tvdbid-N]/Season NN/Show - SNNENN - Episode Title.mkv
```

'titles.movie_folder' and 'show_folder' take 'manual' and drop an absent id;  for every other identity they raise 'TitleError' on a None.

## 11.  Provider IDs and episode matching

Movies use tmdbid and imdbid.  Television uses tvdbid and tmdbid.  TMDb IS THE ONLY PROVIDER THE PROCESS CONTACTS:  identities, ids, release years, episode numbers and titles, and cover art all come from its API, per section 25.

Every call goes to 'https://api.themoviedb.org/3' with 'language=en-US':  '/search/movie' and '/search/tv' for a name, '/movie/<id>' and '/tv/<id>' with 'append_to_response=alternative_titles,external_ids' for a record, '/find/<id>' with 'external_source' 'imdb_id' or 'tvdb_id' for an id that is not TMDb's, and '/tv/<id>/season/<n>' for the episodes.  A 404 is an id TMDb does not know, and the rung falls through.  A 401 is a rejected key and raises 'ProviderError'.  CHECK THE HTTP STATUS:  a 429 body fails JSON parsing and looks identical to "not found".

THE CREDENTIAL IS ON THE REQUEST, NEVER IN THE URL THE CLIENT KEEPS.  'provider._authorised' adds it at send time:  32 hex characters as 'api_key=', anything else as 'Authorization: Bearer'.  The URL that names a cache file, is stored inside it and is logged at debug carries no key.

### The search is matched under section 9's own rules

TMDb's search matches on any word, so EVERY CANDIDATE IS SCORED THE WAY SECTION 9 SAYS TO COMPARE.  'provider._resolve_by_search' takes the first 'TEXT_SEARCH_LIMIT' hits and fetches each record;  a candidate's names are its en-US title, its original title and its US and GB alternative titles.  Scoring is 'titles.to_filename' on both names, then 'titles.match_key' ('normalise_for_match' with a leading 'the' removed), then whole-word containment, then difflib, so a yearless name matching two records that differ only by a leading 'The' holds as a tie.  Every hit must clear 'title_cutoff', 0.82 by default, shared with the episode matcher.  A CANDIDATE WHOSE RELEASE YEAR IS MORE THAN A YEAR FROM THE NAME'S IS SKIPPED.

A WORD LIST DECIDES WHAT IS A WORD.  'app/data/words.txt' is the Moby word list, filtered to entries of lowercase letters, loaded by 'titles' into a set.  An abbreviation is a name word of two or more letters only that the list does not carry, so a listed abbreviation ('tng') counts as a word and an unlisted proper noun ('Tolkien', 'Amélie') as an abbreviation.

A MOVIE NAME IS SEARCHED AS A SEQUENCE OF READINGS, built by '_clean_movie_name' and '_search_readings'.  The abbreviation and trailing-word readings run only when nothing before them resolved complete, and each names the words it dropped in the IDENTIFIED detail.  The cutoff, the year check and the tie hold apply to every reading, and a reading that is only an article is never searched, because an article scores as contained in nearly every title.

- Full name.  'titles.strip_leading_fields' first removes from the front a bracket group that is not a bare year, a site prefix that starts with 'www.' or is followed by ' - ', and a release token carrying a digit.  In '_candidate_score' an abbreviation that spells the first letters of a run of the candidate's words is replaced by that run and the higher score counts, so 'LOTR The Return Of The King' scores 1.0 against 'Lord of the Rings: The Return of the King';  '_name_score' on its own reads no initials.
- 'edition words removed'.  'titles.strip_edition_phrases' removes every 'EDITIONS' and 'EDITION_NOISE' phrase before the last year;  scored after the full-name readings, the higher score wins and an equal score for one record keeps the full name.
- 'abbreviation dropped'.  Each reading with its leading run of abbreviations removed and its year kept.  This search alone scores the part after each ':', ' - ', en dash or em dash as a name in its own right, and counts only a record whose title or aliases spell every dropped word as the initials of a run of words, so a proper noun the list lacks spells nothing and the name holds.
- 'trailing words dropped'.  Each reading carrying a year drops words from its end, one more at a time while at least half remain, for packaging words no vocabulary lists ('25th Anniversary Edition', 'Open Matte');  the first length that resolves complete wins.  A reading without a year is never shortened, since the year check is the only guard against a shorter title's namesake;  the show name path does not shorten.

A TIE AT THE TOP SCORE IS A HOLD, NOT A PICK.  '_resolve_from' on a name search collects every complete top-scored candidate;  two or more return an identity carrying 'tied', each outcome reading 'tied at 1.00 with tmdb N', and the ladder holds naming both under the disagreement rule below.  A year in the name settles it first;  an id rung takes the first complete record carrying the id.

A YEAR INSIDE A TITLE IS NOT THE RELEASE YEAR:  'Blade Runner 2049 (2017)'.  Take the LAST match, with a lookahead rather than a consumed delimiter, since in 'Blade.Runner.2049.2017.1080p' one dot serves both.

### The identity ladder

EVERY RUNG RUNS, AND A COMPLETE IDENTITY IS A VOTE.  'provider.movie_candidates' and 'provider.show_candidates' build the rungs and 'provider._identify_from' walks all of them.  One vote wins, and 'identified_from' names every rung that agreed.  Votes for different TMDb records, a tie inside one rung included, are a disagreement:  the identity carries 'disagree', one entry per rung and record, and the orchestrator holds naming each, every record on the operator's list.  When every complete identity from a rung that carried ids names one record, only those votes count, so an id never loses to a name.  An incomplete identity never votes and never blocks another rung's vote;  it holds only when no rung produced a complete identity, on the first rung that produced one.

```
MOVIES
1  embedded tag     TMDB, IMDB, TITLE and DATE_RELEASED from the MOVIE-targeted block
2  filename ids     [tmdbid-N] or [imdbid-ttN] parsed out of the file name
3  folder ids       the same, parsed out of the containing folder
3a origin folder    the same, parsed out of the library folder a section 27 repair copy came from
4  segment title    the Matroska segment Info title
5  filename         the cleaned file name, the original behaviour
6  parent folder    the containing folder name, skipped when it is the watched root

SHOWS
1  embedded tag     TVDB and TMDB from the COLLECTION-targeted block, TITLE as the name
2  folder ids       [tvdbid-N] or [tmdbid-N] parsed out of the parent, then the grandparent
2a origin folder    the same on the library folders a section 27 repair copy came from
3  filename         the cleaned show name, then its parent folder, the original behaviour
```

Rung 6 is skipped for a file directly in 'import/' or 'hold/'.  RUNG 3a EXISTS BECAUSE THE AUDIT COPY LANDS FLAT in 'import/';  the row stores 'origin_path'.

A RUNG SUPPLIES IDS AND A NAME;  TMDb SUPPLIES THE IDENTITY.  An id rung fetches the record by its TMDB id, or finds it through '/find' by an IMDb or tvdb id;  a name rung searches by name.  Every candidate goes through '_accept_movie_hit' or '_accept_show_hit':  ids from the record, the year check on a name search, and the record's title as the title.  A record carrying a different value for an id the rung read is skipped;  an id the record lacks is taken from the rung, with a note.  Two records on one id are ordered by the section 9 score.  Nothing from the disk enters the identity but the ids, since disk text as the title is a filename wearing a tag, which the audit cannot catch;  an id TMDb does not know falls to the next rung.  So every identification touches TMDb, rung 1 included, and a tag TITLE that differs from TMDb's title is rewritten to it.

AN INCOMPLETE IDENTITY HOLDS, IT DOES NOT PUBLISH.  A movie needs title, year, TMDB and IMDB;  a show needs show, year, TVDB and TMDB.  No acceptance rejects a record for lacking an id, which would let a lower-scored record carrying it win;  the identity carries a 'missing' list and the hold names the field.  A complete hit displaces an incomplete one at the same score, never at a lower one.  'titles.movie_folder', 'movie_filename', 'show_folder' and 'episode_filename' raise 'TitleError' on a None, a manual identity's absent ids excepted per section 10.

A SHOW'S TVDB ID IS TMDb'S MAPPING, 'external_ids.tvdb_id', and fills the '[tvdbid-N]' folder component and the COLLECTION block's TVDB value.  A show TMDb maps to no tvdb id holds incomplete for the operator selection below.  A movie's IMDb id is the record's 'imdb_id'.

THE YEAR IS THE RECORD'S:  a movie's 'release_date', a show's 'first_air_date'.  A record with neither never takes the name's year, so it is incomplete, never votes and never ties;  a tie whose records share one year says so in the hold reason.  TITLES ARE READ IN ENGLISH, 'en-US';  a series TMDb has not translated carries its original-language titles.

The rung that produced an identity is recorded in the stage detail.

### Operator selection:  best match or manual entry

THE BACKSTOP FOR EVERY CASE THE RUNGS CANNOT SETTLE, AND THE ONLY WAY PAST AN IDENTIFICATION HOLD.  A held title whose reasons carry an IDENTIFIED entry, a provider failure included ('RetryLater' carries its stage), shows 'Best match', 'Enter manually', 'Identify and Retry' and Discard.  'webui.annotate' marks it 'identification_held' and not 'forceable';  the decision endpoint refuses 'override', 'retry' and 'keep' on it, and the list dialog's bulk Retry and Force act only on the other rows.

THE BEST MATCH IS BUILT WHEN THE HOLD IS WRITTEN, inside 'Client.fresh', by 'provider.hold_candidates', and stored in 'candidates_json' as 'guess' beside the rung and names searched.  Its seeds are every record the ladder scored plus the TMDb search hits on the searched readings, uncapped, less any that fail the initials test on the abbreviation reading that found them, a test '_best_guess' also applies.  One entry is the resolved record when complete, otherwise the complete identity scoring highest against the searched readings within a year of the reading's year, preselected when it stands alone.  A disagreement or tie lists every complete record it named, none preselected.  A provider that cannot be reached leaves the list empty, never fails the hold.

MANUAL ENTRY TAKES THE WHOLE IDENTITY FROM THE OPERATOR.  A movie needs title and year, a show its name, year, season, episode and episode title;  the ids are optional.  The episode catalogue is not read for a manual show.

THE DECISION IS 'action: "identify"' ON THE DECISION ENDPOINT, with 'match', the chosen record's TMDB id, the id fields for the kind and 'year' for a best match, or 'name' and the manual fields;  a manual decision missing a required field answers 400.  The choice is stored as 'pinned_json', the history records it, and the row requeues to DETECTED;  'overridden' is not written, so a later hold is an ordinary forceable hold.  A top rung 'operator' fires on a pinned row:  the record is fetched by 'match', with no year check, and an operator-entered id that differs from TMDb's is kept and noted in the IDENTIFIED detail.  A pinned row with no 'match' is the manual identity as entered, 'identified_from' 'manual'.

THE EPISODE CATALOGUE IS ONE '/tv/<id>/season/<n>' CALL PER SEASON THE SERIES RECORD LISTS, SEASON 0 INCLUDED.  A special TMDb does not list falls back to source numbering, with the warning.

### Finding the incumbent, in complete/ and in the library

A MOVIE INCUMBENT IS THE SAME CUT, OR THE PLAIN FILE A CLAIMED EDITION IS CHECKED AGAINST.  'incumbent._movie_file' picks the file in a matched folder by the identity's edition;  an edition with no matching file gets the plain file flagged as the other cut for section 10's runtime check.  A plain arrival against a folder holding only editions has no incumbent, the reason in the COMPARED detail.

THE LOOKUP KEYS ON THE PROVIDER ID, NOT ON THE TITLE, since every folder name carries its ids, and an id match survives drift in the transform.  When both sides carry a TMDB id, that id alone decides;  otherwise any shared id decides.  The fallback is the transformed 'Title (Year)' or 'Show (Year)' prefix, never a folder whose ids conflict, and the matching route is recorded in the stage detail.

AN EPISODE INCUMBENT IS MATCHED ON ITS PARSED CODE, NEVER ON A SUBSTRING, since 'S01E10' sits inside 'S01E100'.  'incumbent._episode_file' reads each file's code with 'episodes.parse_filename', skipping a weak number, and takes the file whose range equals the arrival's, otherwise the first whose range overlaps it, so a range file is the incumbent of either of its episodes.

A MISS AND A GENUINELY NEW TITLE MUST NOT LOG THE SAME SENTENCE.  The COMPARED detail separates the outcomes per root, 'complete' and 'library':  not mounted, a folder count scanned with nothing matched, a match by provider ID, and a match by folder name.

### Cover art

THE POSTER IS THE RECORD'S 'poster_path' UNDER 'https://image.tmdb.org/t/p/w342'.  It covers a dashboard tile on a 2x display;  the original is megabytes per tile.  'provider.poster' reads it from the same record call the identification made, a cache hit.

TWO TRAPS IN SERVING IT, BOTH IN 'webui'.  'ProviderClient.fetch' CANNOT CARRY IMAGE BYTES, since it ends in 'response.read().decode("utf-8", "replace")';  posters use 'webui.fetch_poster_bytes'.  THE POSTER FETCH MUST NOT SHARE THE PROVIDER THROTTLE:  'fetch' calls '_wait' against one shared timestamp, and posters come from an image CDN.

Posters are cached under 'config/cache/posters' keyed by a hash of the URL and served from '/api/poster/<hash>' with a long cache header.  THE URL IS THE HASH, NOT THE TITLE ID:  'immutable' is only honest on a URL whose content can never change, and a row id is not that after a store wipe.  The row carries it as 'poster' beside 'poster_url'.

### Caching

Lookups are cached on disk under 'config/cache'.  EVERY HTTP 200 IS CACHED WITHOUT EXPIRY, AN EMPTY SEARCH RESULT INCLUDED, so a hold never rests on a cached answer:  a title that does not resolve is identified once more inside 'Client.fresh', a thread-local context around 'provider.identify', before it holds, and the best match is built inside it too.  Retry on any other hold runs the same way and counts as the fresh pass.  A fresh answer replaces the cached one;  'Client._cache_put' leaves an identical file alone.  INTERNET ACCESS IS REQUIRED:  a provider that cannot be reached raises ProviderError, treated as transient, retried five times over roughly 62 minutes with exponential backoff, then held with the reason written.

THE EPISODE CATALOGUE IS READ AGAIN BEFORE NUMBERING DECIDES, since a cached season never gains an episode or loses a placeholder title.  When no title matches, 'Provider._refreshed_catalogue' fetches the series record inside 'Client.fresh', then every season whose episode count changed and the season the file names, and the match runs once more;  skipped on a fresh pass.

### Episode order

TMDb'S SEASON ORDER, AUTOMATICALLY, FOR EVERY SHOW.  No per-show decision and no held gate.  Accepted risk:  a show whose disk content is in another order is numbered as TMDb numbers it.

### Matching

MATCH EPISODES BY TITLE, NEVER BY THE NUMBERING IN SOURCE FILENAMES, since release groups renumber when they collapse a two-part episode into one file.  Match normalised titles against the provider list, then derive SNNENN from the match.

THE TITLE IS WHATEVER FOLLOWS THE EPISODE MARKER.  'episodes.title_from_filename' reads 'Show - SxxEyy - Title' first;  otherwise the text after the episode marker with leading separators stripped, and the bare stem only when no marker is found.

Fuzzy fallback at a difflib cutoff of 0.82, because release filenames carry typos.  Fall back to source numbering only when exact and fuzzy both fail, and log every fallback.  WHEN NUMBERING DECIDES, THE TITLE IS STILL THE CATALOGUE'S:  'provider.identify' takes the catalogue entry for the parsed number, using the filename text only when there is none and holding instead when the number is weak;  'match_method' stays 'fallback-numbering' and the score 0.0.

THE RELEASE TAG IS STRIPPED BEFORE THE TITLE IS MATCHED, inside 'title_from_filename':  'titles.strip_release_tag' repeatedly removes a trailing '(…)' or '[…]' group carrying a release token or group name ('Storm Front (2)' is untouched), and 'titles.strip_release_group' a '-GROUP' suffix.  'PART_MARKERS' recognise 'Part 2', 'Part Two', ', Part 2' and '- Part 2' at the end, and 'part' or 'pt' with no letter or digit directly before it, so 'Counterpart 2' is a title and 'Darkness_Rising_Part_3' is part 3;  '_index' maps '(base, part)' so a marked probe lands on its own part.  The segment title is a second probe:  'match_episode' takes 'extra' and 'provider.identify' passes it.

THE RUNGS, AS 'episodes._match_episode' RUNS THEM, compare 'titles.match_key' of both sides.  The exact rungs run on three probes, each with its part marker read again:  the probe, the probe cut at its first release token by 'titles.cut_release_fields', and the probe with release tokens removed, because an unlisted token or group left after the marker hides it from the token-stripped probe.  Containment reads base and part from the cut probe when it carries a marker, otherwise from the token-stripped probe.

```
1  exact        the whole probe equals a catalogue title                          method exact, 1.0
2  own part     the probe's base plus its part number equals a marked entry       method exact, 1.0
3  base         the whole probe equals an entry's base, first of a marked pair    method exact, 1.0
4  stripped     an unmarked probe minus separators equals a title or a base       method exact, 1.0
   (1 to 4 again on the cut probe, then on the token-stripped probe)
5  containment  an entry's base starts the probe on whole words, longest wins,    method contains, share of probe words
                taken at CONTAINED_MIN_SHARE of the probe's words or on the
                file's own parsed number
6  difflib      closest catalogue title at or above 0.82, unmarked probes only    method fuzzy, the ratio
```

A PROBE CARRYING A PART NUMBER THE CATALOGUE LACKS NEVER LANDS ON THE FIRST PART:  it skips rung 3, containment's base fallback and difflib, and falls to numbering.  The probes are the file name, then the segment title, then the file name's title with the show's name and a leading 'The' removed from its front;  a miss on all three falls to source numbering with the catalogue title.  'provider.identify' passes the resolved show to 'match_episode' as 'show'.

CONTAINMENT IS WEAK EVIDENCE.  A catalogue title that only starts the probe is taken at 'episodes.CONTAINED_MIN_SHARE' of the probe's words, 0.5 and unmeasured, or when its entry is the file's own number, read through 'parse_path';  otherwise the probe falls to difflib and then numbering.  A refused hit still wins when the entry at the file's own number shares no title word with the file's title, a number fallback onto an unrelated title being the less likely reading ('S01E02 - Emissary Extended Special Edition Cut' is Emissary, 'The.Maquis.2' keeps its number).

READINGS ARE TRIED FROM THE MOST LIKELY TO THE LEAST LIKELY, AND THE FIRST THAT RESOLVES WINS.  The rung order, the probe order and the number forms below all follow it.

THE RELEASE VOCABULARY IS FILEBOT'S DATA, VENDORED.  'app/data/release-groups.txt' and 'app/data/media-sources.txt' are byte-for-byte copies from 'github.com/filebot/data', CC0-1.0, commit and date in 'app/data/SOURCES', loaded once by 'titles' and never fetched at runtime.  'titles.WEB_DL_FIXED' replaces the WEB-DL row's variable-width look-behind, and a row that fails to compile is logged and skipped.  'RELEASE_TOKENS' is the hand list joined with the source patterns;  'RELEASE_GROUPS' is consulted only by position, a '-GROUP' suffix or a token inside a trailing bracket group, because the corpus holds ordinary words ('JOY', 'WAR', 'LIFE').  'extended', 'uncut' and 'remastered' belong to section 10's edition vocabulary instead.

EPISODE FORMS, FROM GUESSIT'S GRAMMAR.  Range separators '~', 'to' and 'and' join '-', '+' and '&'.  'MAX_RANGE_SPAN' is 3, so 'E01-E99' cannot claim a season.  'Part 3 of 6' and '3 of 6' parse as episode 3 when the parent folder is 'Season NN' ('episodes.season_from_folder', 'parse_path'), as does a leading bare number ('Season 02/07 - Title.mkv');  a three-digit one is weak, below.

A BARE THREE- OR FOUR-DIGIT NUMBER IS SEASON AND EPISODE, 'SEE' OR 'SSEE', AND IS READ ONLY WHEN THE NAME CARRIES NO STRONG MARKER ('SxxEyy', 'NxNN', 'Season N Episode N').  The last two digits are the episode and the rest the season.  Two forms, the leading one first and the free one last, after the season-folder forms above, so 'Season 02/07 - Room 101.mkv' is S02E07:

- LEADING:  the number starts the stem and its leading digits equal the 'Season NN' folder ('Season 10/1003 - Title.mkv' is S10E03).
- FREE:  the number is bounded by a space, '.', '_' or '-' ('Family.Guy.319.Title').  A candidate is skipped when it starts the stem ('101 Dalmatians'), sits at or after the first 'titles.RELEASE_TOKENS' match, follows a lone 'h' or 'x' ('H.264'), gives season or episode 0 ('The 4400'), or is 19xx or 20xx without ' - ' on both sides ('Orwell - 1984');  a year after a candidate that is not a whole ' - ' segment rules out the whole name ('Room 237 (2012)') unless a whole-segment candidate is present ('Room 104 - 105 - Summer of 1969' is S01E05).  Of the candidates left, a whole ' - ' segment wins, otherwise the first ('Family Guy - 712 - 420' is S07E12).

A WEAK NUMBER IS MARKED AND ITS POSITION TRAVELS WITH IT.  Both forms, and the three-digit results of the leading bare-number rule, carry 'weak' with the number's 'start' and 'end';  'title_from_filename' takes the title from after it, and 'provider._clean_show_name' cuts the show name before it.  A leading-form name has no show name, so its show comes from an ids folder above 'Season NN', show rung 2;  '_clean_show_name' never reads a 'Season NN' parent as a show, so without that folder the title holds.

A WEAK NUMBER FALLS BACK ONLY ONTO A LISTED ENTRY.  When no title matches and the catalogue lacks the number, 'identify' returns 'unlisted' and the title holds at IDENTIFIED with the show and the SxxEyy in the reason;  manual entry is its exit, since Identify and Retry on the best match meets the same miss.  A strong-marker name keeps the fallback onto an unlisted number with the file-name title.

THE OPENSUBTITLES HASH IS RECORDED, NOT LOOKED UP.  'probe.opensubtitles_hash' is the 64-bit sum of the first and last 64 KiB plus the size, on the container summary as 'oshash'.

A title carrying no part marker that matches a marked pair resolves to the FIRST episode of the pair.  Ranges appear as 'e17-18', 'e01-2', 'e16-18', 'e44+45', 'E01E02' and 'e15&16'.  A BARE SECOND NUMBER IS A RANGE END ONLY WHEN IT SITS AGAINST ITS SEPARATOR, since a numeric title after ' - ' otherwise reads as a range end;  'episodes.RANGE_PATTERNS' takes a second number without its own 'e' only with no whitespace on either side.

A RANGE COMES FROM THE SOURCE NAME AND IS ANCHORED ON THE MATCHED ENTRY.  'episodes.episode_range' applies the name's span from the matched episode and publishes the range only when the catalogue lists every episode in it, otherwise the first episode alone with a warning.  The title is the shared base when every entry carries one ('Emissary (1)' and 'Emissary (2)' give 'Emissary'), otherwise the first entry's title with a note on the IDENTIFIED record;  the servers read the code, not the text.  A RANGE OVER ENTRIES WITH DIFFERING TITLES IS CORROBORATED BY RUNTIME, because a release counting one catalogue episode twice names it as a range:  when TMDb gives every entry a 'runtime' and the file's video duration is known, a duration closer to the first entry's runtime than to the range's sum publishes the first episode alone, the dropped range noted on the IDENTIFIED record.  The identity carries 'episode_last', which the row stores and 'episode_filename' takes as 'last';  the EPISODE PART_NUMBER stays the first episode.  A file named as a single episode is extended only by a trailing 'Parts N-M', with '-', '&', 'and' or 'to' between and N and M as digits or one to six, ahead of the first release token and within 'MAX_RANGE_SPAN' ('621 - Returning Japanese - Parts 1-2' is S06E21-E22);  a singular 'Part N' stays a part marker, a name carrying a range code is never extended by it, and the span is ignored when the matched entry's own title carries it.  'episodes.last_episode' is that rule for 'episode_range', the audit's naming check and its two-episode listing, the audit reading the tag title it stores in 'measured'.

## 12.  Matroska metadata

Three separate title fields exist and are easily confused.

SEGMENT INFO TITLE, set with 'mkvpropedit FILE --edit info --set title='.  The plain title, no year, real punctuation preserved.

GLOBAL TAGS TITLE, set with 'mkvpropedit FILE --tags global:file.xml'.  Must agree with the segment title.  ffprobe reports this one in preference when present.

TRACK NAME, set with 'mkvpropedit FILE --edit track:v1 --set name='.  For tracks the property is 'name', NOT 'title';  '--delete title' on a track is a parse error and mkvpropedit aborts the entire command.

### Movie tag shape

A single MOVIE-targeted Tag carrying exactly TITLE, TMDB, IMDB and DATE_RELEASED;  a manual identity's carries TITLE and DATE_RELEASED plus the ids entered, and 'tags.movie_required' makes readiness require exactly those.  TITLE equals the segment Info title.  mkvpropedit omits '<TargetTypeValue>50</TargetTypeValue>', so VERIFY BY TargetType NAME, NEVER BY GREPPING FOR THE NUMBER.

Some files carry a large untargeted block of scraped metadata:  ACTOR, DIRECTOR, GENRE, PRODUCER, SYNOPSIS, LAW_RATING and so on.  THESE ARE LEGITIMATE AND MUST BE CARRIED FORWARD, because '--tags global:' replaces untargeted tags.  Only ENCODER, COMMENT, MAJOR_BRAND, MINOR_VERSION, COMPATIBLE_BRANDS, HANDLER_NAME, VENDOR_ID, CREATION_TIME and SOFTWARE are safe to drop.

### Television tag hierarchy

```
Target 70, COLLECTION   TITLE = show name, plus TVDB and TMDB ids
Target 60, SEASON       TITLE = 'Season N', PART_NUMBER = N
Target 50, EPISODE      TITLE = episode title, PART_NUMBER = episode number
```

The segment Info title is the EPISODE title.  For a range file the EPISODE PART_NUMBER is the first episode of the range.  A manual show's COLLECTION block carries TVDB and TMDB only when entered.

### Flattened tag blocks

Every value lands inside ONE untargeted Tag whose Simple names carry the level as a slash path ('COLLECTION/TITLE', 'MOVIE/TITLE').  Jellyfin does not read that as a hierarchy, yet a grep for COLLECTION passes and an XML parse succeeds.  THE ONLY RELIABLE TEST IS STRUCTURAL:

- assert all expected TargetType names appear on their own Tag elements
- assert no Simple Name anywhere contains a slash

The data in a flattened block is normally correct, so the repair is structural, not a re-derivation.

### HDR declarations

A Matroska file declares its HDR metadata twice:  mastering display colour volume (ST 2086) and content light level (MaxCLL, MaxFALL) as bitstream SEI, ffprobe's frame side data, and in the track's Colour and MasteringMetadata elements, ffprobe's stream side data.  A player, and any tool reading only '-show_streams', sees the container, and x265 output from a source with no side data has full SEI and an empty container.

THE PROBE READS BOTH SURFACES.  'probe.probe' keeps the container's figures from the stream side data, and for every file runs a second, narrow ffprobe over the first twelve frames for the SEI and the bitstream's own color primaries, transfer and matrix.  A color value the bitstream states replaces the container's in every reader, the HDR test included, because ffprobe's stream entry reports a container's color over the bitstream's;  where the bitstream states none, the container's stands.  The container's own values stay in 'colour_declared'.  'hdr_declaration_gap' names every declaration the bitstream carries that the container lacks or states differently.  The bitstream is authoritative:  a container that disagrees with its own SEI or its own color values is repaired to match, and the change is recorded in the stage history.

A ZERO CONTENT LIGHT PAIR IS WRITTEN LIKE ANY OTHER, AND READ BACK THROUGH MKVMERGE.  libavformat surfaces the element only when both values are non-zero, so for an HDR stream with no content light from ffprobe, 'probe.probe' reads 'max_content_light' and 'max_frame_light' from 'mkvmerge -J', and a present element is a declaration whatever its numbers.

THE REPAIR IS A HEADER EDIT ON THE REMUX PATH.  'media.repair_hdr_declaration' runs beside 'fix_flags_and_language', through mkvpropedit, and writes the ST 2086 chromaticities and luminances, the two light levels and the three color properties from the bitstream figures.  Color is compared only when either surface says HDR.  mkvpropedit takes floats and spells the properties 'color-', not 'colour-';  A file with no mastering metadata on either surface is left alone;  HLG is legitimate without it.  The DOVI configuration record is out of reach for a header edit.

NEITHER REMUX PATH LOSES THE DECLARATION AND NEITHER CREATES ONE.  mkvmerge ('strip_foreign') and 'ffmpeg -c copy' both preserve the Colour element and leave an absent one absent, so only the passthrough path needs the repair;  an encode heals the container itself, the HEVC decoder exporting the SEI as side data for the muxer.

THE GATE FAILS ON LOSS, NEVER ON ABSENCE.  'tags.check_hdr' runs inside 'readiness', at READY on the passthrough path and at VERIFIED on both, with the PROBED probe as its baseline.  A declaration the source carried on either surface that the output's container lacks is a hold, and so is a colour tag that changed or that contradicts the output's own bitstream.  A declaration the output gained is fine.

DOLBY VISION IS READ FROM THE CONTAINER'S DOVI CONFIGURATION RECORD, dv_profile and rpu_present_flag in the video stream's side data, and survives a '-c copy' remux intact with any mastering metadata.  The probe also notes an RPU in the bitstream, and one with no container record is held, never repaired:  a passthrough title at READY through 'tags.check_hdr', an encode-bound title at routing through 'orchestrator._dolby_vision_record', since its encode would run as plain HDR10 and drop the RPU.  Plain HDR10 with no RPU is not Dolby Vision and encodes normally.  A DV title is never AV1-encoded and in practice never encoded at all, per section 14;  no extraction tool is in the image.

### Statistics

Every file carries per-track BPS, DURATION, NUMBER_OF_FRAMES and NUMBER_OF_BYTES, written with '--add-track-statistics-tags' and READ BACK by the audit, the report and the published column of the comparison.  Gate 6 measures both of its sides from their packets, per section 7.

USE '--tags global:' AND NEVER '--tags all:', which destroys per-track statistics.  The global: form replaces only untargeted tags, BUT some files store statistics as global tags and those ARE destroyed, so ALWAYS re-check the byte-sum ratio after writing global tags and re-run '--add-track-statistics-tags' when it is zero;  'tags.write_tags' does this and returns the ratio.  A trailing '--add-track-statistics-tags' is REQUIRED after any container conversion, after mkvpropedit-only edits, and after an encode.

## 13.  Tracks:  flags and language policy

### Flags

Audio tracks:  EXACTLY ONE default, the primary track rather than a commentary;  assert the count, not that some default exists.  No default lets the player choose arbitrarily;  more than one is the common scene-release failure.

Subtitle tracks:  no default on a non-forced track.  Among forced tracks EXACTLY ONE default when any exists, the first in track order, since a player's initial pick reads the default flag.  A track is forced when it carries the forced_track property, or is in 'keep_langs' with 'forced' in its name as a whole word not directly negated ('Non-Forced', 'Unforced');  'probe.named_forced' and 'probe.forced_subtitle' are the one test.  A named track shipped without its flag, and 'media.fix_flags_and_language' sets 'flag-forced=1' on it.  THE FORCED FLAG IS ONLY EVER SET, NEVER CLEARED:  nothing writes 'flag-forced=0', and a flagged track keeps the flag whatever its name.  'tags.check_subtitles', at READY on the passthrough path and at VERIFIED on both, fails when a kept-language (language, forced) pair the PROBED baseline carried is missing from the output, reading the name on the baseline and only the flag on the output, so a named track left unflagged or a flagged track that lost its flag holds, and a track the output gained is fine;  'tags.check_tracks' fails a kept-language track named forced without the flag.

### Language

English only.  Non-English audio and subtitle tracks are dropped at ingest.

```
keep_langs = eng en und
```

THE LIST IS ONE SETTING WITH FIVE READERS.  'probe.probe' counts foreign tracks with it, 'standards.screen' requires an audio track in it, 'media.strip_foreign' and 'media.stream_selection' drop what is not in it, and 'tags.readiness' fails a track outside it;  each takes 'keep_langs' as a parameter and the orchestrator and the auditor pass the same value.  Its default is 'probe.KEEP_LANGS', the one definition.

THE TWO DROPS READ THE LANGUAGE FROM DIFFERENT TOOLS, each keyed on track type and language:  'strip_foreign' reads mkvmerge's track language on a Matroska file, 'stream_selection' ffprobe's stream tag, the one the probe counted.  A converted file is read once more by 'strip_foreign', which writes only when the two disagree.

VIDEO TRACK LANGUAGE IS 'eng', not 'und', except cover art:  a V_MJPEG track is a poster and stays 'und'.

'und' is kept and always will be, because an untagged track must never be assumed foreign;  an untagged foreign track therefore survives.

THE PURPOSE IS CONVENIENCE, NOT DISK SPACE.  Report track outcomes, never bytes saved:  foreign tracks gone, exactly one default audio, no subtitle default, nothing truncated.

A LANGUAGE STRIP CAN MAKE A FILE LARGER.  ffmpeg '-c copy' writes zlib-compressed PGS subtitles back uncompressed.  A file that grew is NOT a failed remux and is not a finding.

## 14.  Encoding and the encoder router

### The router

Evaluated in order, first match wins.  'encode.select' is a pure function of the probed attributes.

```
1  codec in 'passthrough_codecs'        PASSTHROUGH
2  the source is SD                     PASSTHROUGH
3  Dolby Vision RPU present             libx265    on any setting
4  output_codec av1 and grainy          libsvtav1  CPU
5  output_codec av1                     av1_qsv or av1_vaapi    GPU
6  grainy                               libx265 aq-mode=4 -tune grain, or the GPU's HEVC encoder per hevc_devices
7  otherwise                            libx265 aq-mode=3, or the GPU's HEVC encoder per hevc_devices
```

GATES 6 AND 7 NAME POOLS, NOT ONE ENCODER.  'hevc_devices', per kind, is 'cpu' (the default), 'gpu' or 'both';  the decision carries the eligible pools and an encoder per pool, and the claiming pool thread binds the encoder in '_encode' before ENCODING, rewriting the row's decision and encoder.  The split is made at the claim because a free slot is known only in the pick loop.  A 'both' title is counted in both pools' queue depth.  Dolby Vision lists the CPU alone.  'gpu' or 'both' without the HEVC encode profile on the render node falls to 'cpu' with a router note, the shape of gate 5's fallback.

THE GPU ENCODER IS NAMED BY THE PROBED BACKEND, AND A GPU POOL TARGET OF 0 IS NO GPU.  'select' takes 'gpu_backend', 'qsv' or 'vaapi', and names gate 5's and the HEVC pools' GPU encoder through 'encode.gpu_encoder';  it takes the GPU pool's target, and at 0 it treats the GPU as unavailable, so gate 5 and the HEVC pools fall back with a note naming the slots.  'gpu_slots' defaults to 0 and no default uses a GPU.  A title routed while the target was above 0 keeps its GPU decision after a shrink, per section 5.

GATE ORDER IS LOAD BEARING AND BREAKS SILENTLY IF DISTURBED.  A misrouted title produces a valid file with the wrong tradeoff, so after touching this function exercise one title per gate and read the resolved gate back from '/api/titles/<id>', corroborated against the output file's codec.

Gate 1:  'passthrough_codecs' is an Encoding setting, 'hevc' and 'av1' by default;  an already-AV1 file is never transcoded back to HEVC.

Gate 2:  an SD source has little to gain and a generation of quality to lose.  SD is section 7's class below 720p, 'encode.is_sd' over 'rules.resolution_class' on display dimensions;  the class boundaries travel in the decision's 'params'.  'encode_sd' re-enables it per kind;  for movies it is reachable only once the standards floor admits an SD source.

Gate 3:  AV1 Dolby Vision is profile 10 and effectively nothing plays it, so DV titles always take the x265 path and the x265 path can never be retired.  GATE 3 IS UNREACHABLE FOR REAL MATERIAL:  every Dolby Vision profile is HEVC or AV1, so gate 1 is what protects the RPU;  'build_command' refuses any encoder but libx265 for a DV title regardless.

PASSTHROUGH MEANS NO VIDEO RE-ENCODE, NOT NO PROCESSING.  A passthrough title is still remuxed to Matroska, language stripped, flag corrected, tagged and given statistics.

### x265 parameters

The clean path is settled on a calibration batch;  the grain path is unmeasured with the tune applied.  THE DEFAULTS ARE NOT RETUNED IN CODE.  Every figure below is a per-kind Encoding setting, 'x265_*', with 'x265_extra_params' appended verbatim, so a deviation is made on the settings page and carried in every routed title's decision;  the defaults are the constants in 'encode.py'.

```
libx265, preset slow, crf 18, pix_fmt yuv420p10le
-x265-params <aq>:psy-rd=2.0:psy-rdoq=1.0:deblock=-1,-1
aq = aq-mode=4 on film sources, with -tune grain ahead of the params, aq-mode=3 otherwise
```

HDR SIGNALLING TRAVELS INSIDE THE PARAMS STRING TOO.  For an HDR source 'x265_hdr_params' appends 'colorprim', 'transfer', 'colormatrix', 'range=limited', 'hdr10=1', 'master-display' from the ST 2086 figures and 'max-cll' from the light levels, bitstream figures first.  The wrapper carries that on its own;  the params guard against one that stops.  'hdr10-opt' is NOT passed:  it changes chroma QP offsets and is a tuning decision.

DOLBY VISION THROUGH AN ENCODE IS THREE PARAMETERS.  '-dolbyvision auto' silently drops the RPU, and '-dolbyvision 1' without VBV fails, so 'build_command' passes '-dolbyvision 1' with 'x265_dv_vbv_kbps', default 'X265_DV_VBV_KBPS', as 'vbv-maxrate' and 'vbv-bufsize';  the build gate asserts the wrapper has the option.

KNOWN ISSUE:  'x265_dv_vbv_kbps' IS AN UNMEASURED RATE CAP, THE ONLY CAP IN THE PIPELINE.  Where it binds, x265 raises QP in the highest-complexity scenes.  x265 derives the HEVC tier from the VBV maxrate, and the default exceeds Main tier at Level 4.1, so every DV encode signals High tier, which some hardware decoders do not accept.

THE THREADING FIGURE IS NOT PART OF THAT TUNING.  'pools=' is appended to '-x265-params', and 'lp=' to '-svtav1-params', from 'encode_threads' divided by 'cpu_slots', autodetected from the cgroup quota when the setting is 0.

USE tune=grain ON FILM SOURCES.  x265 reads grain as detail and pays for it every frame, so plain 'aq-mode=3' on a grainy source spends far more bits at the same CRF.  JUDGING FROM RELEASE YEAR IS NOT RELIABLE;  check the source.

THE TUNE IS AN FFMPEG OPTION, NEVER A PARAMS ENTRY.  x265's parameter parser has no 'tune' key, so libx265 rejects 'tune=' inside '-x265-params' as an unknown option and encodes without it.  'build_command' passes 'x265_tune_film' as '-tune', and 'none' passes nothing.  The tune sets its values first and every entry in the params string overrides it.

TEN GIGABYTES IS A GUIDE, NOT A LIMIT:  a prompt to check whether the grain tune was missed.  Raising CRF to pull a file under the number is the WRONG move;  the size is a preference, the quality target is not.

### hevc_qsv parameters

```
hevc_qsv    -profile:v main10 -preset veryslow -global_quality 22, p010le via hwupload
```

'hevc_qsv_preset' and 'hevc_qsv_global_quality' are per-kind Encoding settings, separate from the av1_qsv pair because their quality scales differ.  'global_quality' IS NOT CRF:  an ICQ target where the driver supports one, a plain QP otherwise.  22 is settled for a clean 1080p source, unmeasured for grainy or HDR.  Colour goes through the ffmpeg flags, since a QSV encoder takes no params string.

### VAAPI parameters

```
hevc_vaapi  -profile:v main10 -rc_mode CQP -global_quality 22, p010 via hwupload
av1_vaapi   -rc_mode CQP -global_quality 100, p010 via hwupload
```

'hevc_vaapi_qp' and 'av1_vaapi_qp' are per-kind Encoding settings, unmeasured;  AV1's scale is 0 to 255.  A codec the driver lists only with 'VAEntrypointEncSliceLP' is encoded with '-low_power 1', carried in the decision's 'params' as 'vaapi_low_power'.  Colour goes through the ffmpeg flags, as on QSV, and the command carries '-reinit_filter 0' for the same reason.

### AV1 parameters

STARTING POINTS, NOT SETTLED VALUES.  The calibration batch has not been scored.

```
av1_qsv     -preset veryslow -global_quality 26, p010le via hwupload
libsvtav1   -preset 4 -crf 24 -pix_fmt yuv420p10le -svtav1-params tune=0:film-grain=8
```

'tune=0' is the subjective mode; the default 'tune=1' targets PSNR and is wrong here.  'film-grain' is the AV1 answer to 'tune=grain':  grain is synthesised at decode.  Its 'film-grain-denoise' companion is a calibration variable.

BEFORE FLIPPING THE AV1 DEFAULT, run a calibration batch and score against the SOURCE, not the x265 table, since the reference films are already HEVC.  Score with the 'ssim' filter;  the question is size at equal SSIM.

### Automatic grain detection

GRAIN IS MEASURED, because in an automatic chain nobody writes a sidecar:  a 20 second sample from the middle of the file, encoded twice at a fixed CRF, once clean and once through a light 'hqdn3d' denoise;  a grainy source shows a large size delta.  'grain_threshold' tunes it per kind;  the sample and the probe's CRF and preset are Probes settings.

THE PROBE RUNS AT ROUTING, ON THE SOURCE, ONE AT A TIME, on a semaphore of one.  Its scratch directory is 'encode/.probe/<title_id>', removed afterwards and swept at startup as ownerless.  A sidecar 'film=' skips it, as does DRY_RUN.  When the grain probe and the field probe both run, 'media.sample_probes' decodes the sample once and splits it three ways, the two sample encodes and 'idet';  either alone runs as its own command.

An 'encode.job' sidecar beside the source overrides the probe and wins:

```
film=1                  force the grain path, film=0 forces the clean path
codec=av1               per-title output codec
crf=17                  per-title quality target
crop=1920:804:0:138     skip cropdetect and use this
fields=telecine         skip the field probe;  progressive, interlaced or telecine
```

### Field handling

THE ENCODER IS NEVER HANDED FIELDS AS FRAMES.  Every encoder-bound title is classified at routing and the command carries a filter when it needs one.

THE PROBE IS 'idet' OVER THE GRAIN SAMPLE.  The same 20 s at 45 percent, video only, goes through 'idet', and 'media._field_result' reads the multi-frame and repeated-field counts:

```
telecine     repeated fields (top + bottom) at 10 percent or more of frames
interlaced   otherwise, TFF + BFF greater than progressive
progressive  otherwise
```

It runs in '_route' under the grain probe's semaphore, for encode decisions only.  ffprobe's 'field_order' is recorded and not consulted, because DVD headers routinely say 'progressive' over telecined content.  The decision carries 'fields', rebuilt at ENCODING;  a sidecar 'fields=' wins.

THE THREE CHAINS, AHEAD OF THE CROP AND AHEAD OF THE GPU UPLOAD:

```
telecine     fieldmatch,yadif=deint=interlaced,decimate    23.976 out of 29.97, one frame in five removed
interlaced   bwdif=mode=send_frame                         frame count kept
progressive  nothing
```

Fields are matched on the full stored frame, so the field filter precedes any crop;  on a GPU path the software filters run before the 'format' and 'hwupload' pair.

VERIFICATION KNOWS ABOUT THE FIFTH FRAME.  For a 'telecine' decision the expected packet count is four fifths of the source within one percent, noted 'telecine removed n of m frames', and 'total_frames' is scaled the same way.

ACCEPTED LIMITATION:  a mixed episode classifies on one 20 s sample, so a film-and-video show sampled on a video-only stretch classifies interlaced.  The x265 parameters are unmeasured at SD, and 'encode_sd' defaults to off.

### Traps in the command shapes

MAPPING.  Explicit maps, never '-map 0', which hands a V_MJPEG cover-art track to the video encoder:  the probed video stream, then each kept-language audio and subtitle stream from 'media.stream_selection', by index, then '-map 0:t? -map_chapters 0'.  The encoder reads the source container directly, so a subtitle is copied from a Matroska source and takes section 15's per-stream codec from any other, and an AVI input carries '-fflags +genpts'.  The AVI path is unmeasured.

THE SDR STAMP IS A VALUE, NOT A FLAG.  An untagged SDR source is stamped smpte170m only when it is SD;  an untagged HD source is stamped bt709, because a 601 matrix on a 1080p master shifts every saturated colour.  SD is 'encode.is_sd', the predicate router gate 2 uses.

COLOUR FLAGS, AND THE FIX THAT MUST NOT BE GENERALISED.  On the x265 path ffmpeg's '-color_primaries', '-color_trc' and '-colorspace' suppress what '-x265-params' sets, so colour goes inside '-x265-params', with '-color_range tv' alongside.  hevc_qsv, av1_qsv, hevc_vaapi, av1_vaapi and libsvtav1 take no colour through a params string, so there the three flags are the only mechanism.

DO NOT APPLY SDR COLOUR ASSUMPTIONS TO HDR MATERIAL.  The smpte170m stamping is WRONG for anything bt2020.

THE GPU PATHS NEVER REBUILD THEIR FILTER GRAPH.  ffmpeg rebuilds the graph when a decoded frame's size, pixel format, aspect, colour space or range changes, and a rebuilt graph cannot follow 'hwupload', whose output side takes software formats only.  So every QSV and VAAPI command carries '-reinit_filter 0' ahead of '-i'.  A colour change is harmless, the output's colour flags being stamped from the probe;  a size, pixel-format or aspect change is unhandled, its outcome untested.  The software encoders keep the rebuild.

## 15.  Container remuxing

NEVER use 'ffmpeg -map 0' when remuxing MP4 to MKV:  many HandBrake rips carry a 'bin_data' QuickTime chapter stream that Matroska rejects.  Use '-map 0:v -map 0:a -map 0:s? -map_chapters 0';  dropping bin_data is lossless, since ffmpeg carries the MP4 chapter atom into Matroska.  ALWAYS ASSERT THE CHAPTER COUNT IS PRESERVED;  'media._mp4_to_mkv' fails the remux when it changes.

THE SUBTITLE CODEC IS CHOSEN PER STREAM, AND THE PATH BY THE PROBED FORMAT.  ffmpeg encodes a subtitle text to text or bitmap to bitmap, never bitmap to text, so one '-c:s srt' for the whole file fails on a PGS, VobSub or DVB stream.  'media.to_matroska' converts a stream whose codec is in 'media.TEXT_SUBTITLE_CODECS' to SRT and copies every other, and takes the AVI path on ffprobe's 'format_name', not the extension.

Old Xvid and DivX AVI rips often need '-fflags +genpts -bsf:v mpeg4_unpack_bframes'.  Allow about 2 seconds of duration tolerance, not 1:  genpts routinely lands a second either side with every packet preserved.  Packet counts tell a damaged source from a bad remux:  an AVI header that over-claims frames drifts by that count while nb_read_packets matches in and out.

ffmpeg cannot infer a container from a temp extension like 'file.mkv.part' and fails at muxer init.  ALWAYS PASS '-f matroska' EXPLICITLY when writing to a temp name;  without it the remux silently falls through to a fallback while per-file verification still passes.

NO EXTERNAL SUBTITLE IS MUXED IN.  A subtitle file beside an arrival is a non-video file and goes to quarantine under section 6.

A REMUX INHERITS THE SOURCE CONTAINER'S TITLE.  Set the segment Info title explicitly after any remux.

ffmpeg does NOT compute track statistics.  It carries forward whatever the source held, and a container conversion from a source holding no Matroska statistics writes NONE at all.

## 16.  Verification and quality signals

```
Encode completed        absence of .part files
Nothing truncated       compare VIDEO STREAM duration
Stream fidelity         compare packet counts in versus out
Corruption              full decode with 'ffmpeg -f null'
Statistics accuracy     sum NUMBER_OF_BYTES, compare against file size
Letterboxing            metadata first, cropdetect only on real candidates
```

TRAP:  COMPARE VIDEO STREAM DURATION, NOT CONTAINER DURATION.  After a language strip the container figure can drop by minutes with nothing lost, because the longest stream was a removed subtitle track.

WHAT 'orchestrator._verify' ACTUALLY RUNS:  duration, video packet count in against out, the chapter count against the PROBED probe's, the statistics byte-sum ratio, and the readiness check, which carries the structural tag test, section 12's HDR invariant and section 13's subtitle check.  The 'in' side of both counts is the source in 'import/', so on either path one comparison covers the conversion, the strip and the encode together.  The duration is 'probe.video_duration', which falls back to the container's figure where ffprobe states none for the stream, as on every Matroska file, so the trap above applies to it.  Neither check sees a defect the source already carries, which section 7's completeness rules hold at SCREENED.  The output is probed once and that probe serves readiness and the output measurement.  The full decode scan is deliberately NOT implemented:  it costs a complete read of the output per title, and an encode preserves the video packet count exactly, which is why that check is an equality rather than a tolerance.

TRAP:  a decode scan does NOT catch dropped audio.  Surviving packets are valid and there is simply a hole in the timeline.

TRAP:  A CONTAINER-LEVEL PROBE IS NOT EVIDENCE OF ABSENCE.  '-show_streams' sees only the Colour element;  section 12 has the two-surface probe.

'_verify' COLLECTS, IT DOES NOT RAISE ON THE FIRST OBJECTION.  Every check is evaluated and the title holds once with every problem named, or is forced past all of them with each recorded in the stage history.

### Cropdetect

TRAP, AND IT SILENTLY INVALIDATES WHOLE AUDITS:  cropdetect's 'limit' is read in the source's NATIVE BIT DEPTH.  limit=24 is correct for yuv420p, but against a 10-bit source it means 24 of 1023, below video black, so bars are never detected.

```
limit = 24 * 2^(depth - 8)      so 96 for 10-bit, 384 for 12-bit
```

'probe.cropdetect_limit' implements the scaling.  WHEN A DETECTOR AND A DECODED FRAME DISAGREE, BELIEVE THE FRAME.

SAMPLING, BLACK LEVEL AND PLAUSIBILITY, FROM TINYMEDIAMANAGER'S DETECTOR.  'media.detect_crop':

- takes six 2-second samples between 2 and 92 percent of the usable duration, the spacing capped at 900 s, advancing 1.4 spacings past a rejected sample, at most twelve attempts;
- sets 'limit' to 1.5 times the black level, 'signalstats' YMIN over the first sample, within the depth-scaled floor and 13 percent of the range;
- rejects a sample whose bars differ side to side by over 1.5 percent of the width or top to bottom by over 2 percent of the height, or whose crop keeps under half the width or 60 percent of the height;
- takes the geometry of the most plausible samples as primary, and one seen in at least 6 percent of samples whose display aspect differs by 0.15 or more as 'secondary' with its share.  The filter uses the primary;  'compare.MEASURED' carries the secondary as an ungated 'variable aspect' row.

The result carries no filter when the bars are under 20 px, and 'secondary' regardless.

Anamorphic storage defeats a pure geometry check.  Compute display aspect from width times SAR over height; never infer it from stored dimensions alone.

### Quality signals

ONE AUDIO TRACK LABELLED STEREO likely means a bonus feature;  feature rips carry 2 to 5 audio tracks including a 5.1.

A SCOPE FILM STORED AT 1920x1080 means baked-in letterbox.  The real picture may be only 800 or 818 lines.

A 4:3 FRAME WHOSE CONTENT FILLS IT is correct, an Academy-ratio or open-matte transfer.  A 4:3 FRAME WITH WIDE CONTENT INSIDE IT is a genuine defect.

A LIBRARY ENTRY CAN BE A PAL DVD RIP WEARING AN HD LABEL.  720x576 at 25 fps with SAR 64:45 runs 4 percent fast with audio pitched about a semitone sharp.  Check frame rate and stored dimensions before assuming a folder holds what its name implies.

## 17.  Known false positives

Do not report these as defects.

CLAIMED BYTES EXCEED FILE SIZE.  zlib-compressed PGS tracks are counted uncompressed;  only an overshoot above roughly 1.5x means stale tags.

VIDEO BPS EXCEEDS WHOLE-FILE BITRATE.  BPS is computed over the track's own duration, not the container's.  Comparison gate 6 is not affected, since it measures the video track over its own duration on both sides.

A STREAM WITH NO STATISTICS TAGS.  Cover-art mjpeg streams are never tagged.

RUNTIME 8 MINUTES OVER THE PROVIDER'S.  Usually long end credits, or a legitimately different cut.

DUPLICATE NUMBER_OF_BYTES AND NUMBER_OF_BYTES-eng TAGS.  Caused by setting a language tag on a file that already had statistics tags.  Re-run '--add-track-statistics-tags' to normalise.

A DATE_RELEASED THAT IS A FULL DATE RATHER THAN A YEAR.  Scraped-metadata files carry ISO dates such as '1977-05-25' where the canonical shape carries '1977'.

A COLLECTION TITLE EQUAL TO THE EPISODE TITLE.  Legitimate whenever a pilot or TV movie shares the series name.  Test the hierarchy structurally instead.

A TITLE THAT APPEARS TO DIFFER FROM ITS FILENAME.  'ffprobe -of csv=p=0' quotes a value containing a comma, and mkvextract's raw output encodes '&' as '&amp;';  use a JSON or XML parser.  A difference by an unsafe character alone is section 9's transform;  apply it to the tag before comparing.

SEASON 00 WITH GAPS IN ITS NUMBERING.  Specials are numbered per TMDb and a library normally holds only some.  Any gap check must exempt season 0.

A FILE THAT GREW AFTER A LANGUAGE STRIP.  See section 13.

## 18.  Dolby Vision and HDR

Section 12 carries detection and the missing-record hold;  section 14 carries the routing.  AV1 carries HDR10 static metadata correctly.

## 19.  Single instance, locking and concurrency

ONE INSTANCE AT A TIME, ENFORCED.  The supervisor takes an exclusive 'flock' on 'MEDIA_CONFIG/procrustes.lock' before doing anything else, and a second instance on the same mounts WAITS for the first to exit.  Every other guard is process local, so two supervisors would sweep each other's encode area, claim the same rows and could publish one title twice.  flock rather than a PID file, because the kernel releases it when the holder dies.

The wait is interruptible.  SIGNAL HANDLERS ARE INSTALLED BEFORE THE LOCK IS ATTEMPTED;  registered later, a stop during startup has no handler and sits until SIGKILL.

A JOB DIRECTORY IS LIVE ONLY WHILE A WORKER HOLDS IT.  '_work' adds its job id to 'orchestrator._jobs' before anything is written and removes it however it returns;  every run starts again from the source.  'reclaim_jobs' removes every other entry in the encode area at startup, '.probe' included, and every 'job_reclaim_interval' seconds after, '.probe' excepted:  it renames the directory to '.reclaim-<name>' under the registry lock, so a Retry reusing the row's job id cannot race the delete, then removes it outside the lock and logs its size.  A PID is not an owner inside a container, because the supervisor's PID repeats on every start.  Under DRY_RUN nothing is removed.

ENCODES RUN UNDER A TRACKED SUBPROCESS AND ARE TERMINATED ON SHUTDOWN.  Otherwise the supervisor exits while ffmpeg keeps running, reparented to the init process and still writing into the encode area.

A STOP LEAVES A RUNNING TITLE'S ROW WHERE IT IS.  'Orchestrator._halt' raises 'Stopped' at each stage boundary, and '_encode' raises it after a terminated encode;  '_run' returns without writing, and the title resumes at its stored stage on the next start, the path a killed process takes.  A stop is not a transient failure:  it moves nothing to 'hold/' and counts no attempt.  'main' waits in 'Orchestrator.settle' for the claims to clear before it closes the store.

PUBLISHING IS ATOMIC.  'paths.publish_file' reserves the destination with 'O_CREAT | O_EXCL', copies into it, then replaces;  a check-then-act with 'os.path.exists' and 'shutil.move' races when the same film arrives twice under different release names.  Quarantine naming uses the same exclusive-create loop.

### Pools

```
GPU encode threads   0     QSV or VAAPI by the probed backend;  0 is the default and routes every encode to the CPU
CPU encode threads   2     x265 preset slow and svt-av1 preset 4 both saturate the allotted cores
passthrough threads  1     fixed;  the I/O-only path, bounded by the disk rather than a core
```

Each pool has as many threads as the device has slots and picks per section 6, a 'both' decision going to whichever encode pool is free first.  'max_jobs' is the assessment pool, unrelated to encoding capacity.  All resize live per section 5.

TWO CPU ENCODERS GAIN LITTLE, AND ONLY AT LOW RESOLUTION.  x265's wavefront parallelism is bounded by CTU rows, so a second encoder recovers idle threads on SD and 720p and next to none at 1080p and above, at doubled per-title latency and doubled staged copies.

## 20.  Logging

EVERY MODULE LOGS WHAT IT DOES, and that is not shaped by testing.  Two tiers, switched by 'LOG_LEVEL':

- 'info', the default.  What happened.  One line per meaningful action naming the title, the stage and the outcome, and why when a stage fails or degrades.  No command lines, no arithmetic, no per-gate working, no chatter for steps that cannot fail.
- 'debug'.  Why.  Full command lines, per-gate comparisons, candidate scoring, measured figures against their thresholds, derived geometry, raw tool output.

Logs go to stdout and to 'config/logs/procrustes.log', a rotating file of 10 MiB with five kept, and the tail is served at '/api/logs' from the last 256 KiB of it.  Every log line carries the title id where one exists.  A SIZE A PERSON READS IN A LOG LINE OR AN ERROR MESSAGE IS GB TO TWO DECIMALS, through 'paths.gb';  A SIZE ON A PAGE IS WHOLE GB ROUNDED DOWN, through the pages' 'gb()';  the API and the store carry bytes.

A POLL THAT FINDS NOTHING NEW IS NOT AN ACTION.  The watcher's 'already claims this path' line is a debug line.  ENCODED and VERIFIED each emit an info line carrying the same outcome text they write into the stage history.

CONFIG RESOLUTION IS LOGGED BY 'main', NOT BY 'config', which is constructed before logging exists and records where each variable came from for 'main' to print at debug.

THE SETTINGS BANNER FOLLOWS THE CONFIG BANNER:  one 'setting' line per storage key, a stored value at info with a '*' and a default at debug.  Every operator change logs the key with its old and new value, and 'pools retargeted' names the three targets after a slot change.

## 21.  Scripting rules and traps

NEVER GATE A JOB ON A COMMAND-LINE STRING MATCH.  'pgrep -f' matches unrelated processes, across the host in a shared PID namespace and nothing in a private one.  Gate on something the job OWNS, per section 19.

mkvpropedit REPORTS ITS ERRORS ON STDOUT, NOT STDERR.  Capture both streams and key pass or fail on the EXIT CODE.

MKVPROPEDIT TRACK SELECTORS ARE TYPE-RELATIVE; MKVMERGE TRACK IDS ARE GLOBAL.  mkvmerge -J reports the first audio track as id 1, but its selector is 'a1', not 'a2';  adding one to the global id fails SILENTLY on a multi-audio file.  'probe.track_selectors' counts the position among tracks of that type.

PARSE FFPROBE OUTPUT FROM STDOUT ALONE.  Stderr carries harmless decode warnings that break float(), and a source that then parses as None must fail the comparison rather than skip it.

VERIFY TAG CONTENT, NOT JUST PRESENCE, AND ASSERT ON STRUCTURE.  A grep confirming a target exists passes an inverted hierarchy, and section 12 records why an XML parse alone passes a flattened block.

IDEMPOTENCY GUARDS MUST KEY ON THE DESTINATION, NOT THE SOURCE.  Asking "is the source file gone?" defers forever on remuxed files.

DELETE OR RETIRE SOURCES ONLY AFTER THE OUTPUT PASSES VERIFICATION.

RE-DERIVE THE FILE LIST AT APPLY TIME.  Selection, action and verification must EACH derive their own list, and SELECTING THE WORK AND VERIFYING THE WORK MUST USE DIFFERENT CODE PATHS;  reusing one query for both is how a run reports total success over an incomplete list.

'glob.glob' treats '[i_c]' in a real folder name as a character class and silently matches nothing.  USE os.walk for paths containing brackets, which every '[tvdbid-N]' folder does.

RENAME FAILS ACROSS MOUNT POINTS EVEN ON THE SAME DEVICE:  two bind mounts of one filesystem report the same 'st_dev' and 'os.replace' raises EXDEV anyway.  Hence section 4's one root, and 'paths.move_file' tries 'rename' first and falls back to copy-then-remove only on EXDEV.

A FAILED MOVE MUST RELEASE ITS OWN RESERVATION.  'unique_path' reserves the destination with 'O_CREAT | O_EXCL' before any data moves, so a failure between the two leaves a zero-byte file in quarantine.  'move_file' removes the reservation on every failure path.

DOCKER IGNORE PATTERNS ARE PATH-PREFIX MATCHED FROM THE CONTEXT ROOT, NOT gitignore SEMANTICS.  A '.dockerignore' line of '__pycache__/' excludes only './__pycache__/'.  Use '**/__pycache__/' and '**/*.py[cod]'.

## 22.  Image and build

Base 'alpine:latest'.  The image installs GNU 'coreutils', 'findutils' and 'bash', so nothing in the tooling meets busybox.

Packages:  ffmpeg, mkvtoolnix, python3, py3-argon2-cffi, py3-qrcode, bash, coreutils, findutils, jq, ca-certificates, openssl, tini, su-exec, shadow, libcap, libcap-utils, libva, libva-utils, intel-media-driver, libvpl, onevpl-intel-gpu, mesa-va-gallium.  All Alpine packages;  nothing from PyPI.  'py3-qrcode' depends on 'py3-pillow' at the package level;  the SVG path the code uses never imports it.

'/usr/sbin/nologin' is a symlink the build creates, because Alpine's lives at '/sbin/nologin'.  'openssl' generates and reads section 25's self-signed certificate;  the standard library's 'ssl' loads a pair and cannot create one.

musl rather than glibc.  Every heavy operation is a subprocess call into ffmpeg, x265 or mkvtoolnix, all of which Alpine builds against musl routinely;  musl's resolver since 1.2.4 falls back to TCP for large answers, so the provider lookups are not affected.

BINDING 443 AS A NON-ROOT PROCESS.  The build applies 'cap_net_bind_service' to the resolved python binary, not to the '/usr/bin/python3' symlink, and verifies with 'getcap' immediately after, since file capabilities are easy to lose silently.  Docker's default capability set already carries CAP_NET_BIND_SERVICE, so the compose file needs no 'cap_add'.

### The build gate

The build FAILS if ffmpeg lacks libx265, libsvtav1, av1_qsv, hevc_qsv, av1_vaapi or hevc_vaapi.  DO NOT DELETE THIS CHECK IF IT FAILS.  The escalation is a pinned ffmpeg from Alpine's edge community repository, chosen at build time and recorded in an image label.  Alpine's ffmpeg carries all six, so no fallback is in use.

THE GATE ALSO ASSERTS THE LIBX265 WRAPPER HAS '-dolbyvision', per section 14;  THAT 'argon2' AND 'qrcode' IMPORT, with argon2id available, since 'app/auth.py' imports both at module level;  AND THAT THE IMAGE'S OPENSSL GENERATES THE SELF-SIGNED PAIR:  the build calls 'tls.generate' and 'tls.load' on a throwaway directory, so an openssl that rejects those arguments fails the build and not the first start without a mounted certificate.

### Runtime GPU probe

At startup, 'vainfo' must report VAProfileAV1Profile0 with an encode entrypoint, and VAProfileHEVCMain10 with one is recorded beside it as 'hevc_available'.  A failed probe does NOT crash:  it marks the GPU degraded and routes AV1 titles to libsvtav1, and a missing HEVC profile sends 'hevc_devices' of 'gpu' or 'both' to the CPU.  Every encode logs which encoder actually ran.

THE BACKEND IS MEASURED, NOT INFERRED FROM A GENERATION TABLE.  'gpu.probe' reads the driver from vainfo's 'Driver version:' line;  on Intel's iHD driver it runs a two-frame QSV test encode, hevc_qsv when HEVC is listed and av1_qsv otherwise, and 'backend' is 'qsv' when it passes and 'vaapi' otherwise, as for every other driver.  'intel-media-sdk' is not in Alpine, so an Intel part oneVPL does not drive takes VAAPI on iHD.  'LIBVA_DRIVER_NAME' is not set, so libva picks the driver by PCI id;  'mesa-va-gallium' is the AMD driver.  'libva-intel-driver' (i965) is not installed, because the parts it alone drives have no HEVC Main10 encode.  NVIDIA is not supported:  Alpine's ffmpeg has no NVENC and the NVIDIA user-space libraries are glibc builds that musl cannot load.

## 23.  Versioning and release tags

'x.0.0' is a release.  '0.x.0' is the implementation of new features.  '0.0.x' is a bug fix.  The current version is 'VERSION' in 'app/__init__.py'.

A VERSION TAG IS APPLIED ONCE, TO THE FIRST BUILD OF THAT VERSION.  The workflow reads 'VERSION' from 'app/__init__.py' and stamps 'org.opencontainers.image.version' from it on every build.  Before tagging it asks each registry for the version, GHCR for its manifest and Docker Hub for its tag, and decides per registry:  a 404 adds the version tag, a 200 leaves the tag where it is, and any other answer fails the job, so a registry error is never read as an absent tag.  THE REQUEST ACCEPTS THE OCI INDEX AND MANIFEST LIST TYPES, without which GHCR answers 404 for a published multi-platform tag.  'latest' moves on every build, so a build on an unincremented version is 'latest' with the previous build's version label.  Runs share one concurrency group, so two never both find the tag absent and push it.  The repository does not use git tags.

EVERY BUILD IS PUSHED TO DOCKER HUB AS WELL, AT THE SAME OWNER AND NAME, 'docker.io/vhye76/procrustes', with the same tags as GHCR.  Community Applications reads a ghcr.io image's 'Last Update' from Docker Hub's 'last_updated' for that path, which only a push sets.  The template and the README still pull from GHCR.  The workflow logs in with the 'DOCKERHUB_USERNAME' and 'DOCKERHUB_TOKEN' repository secrets.

'VERSION' IN 'app/__init__.py' IS THE SINGLE DEFINITION.  Three consumers:  the provider User-Agent, built as 'procrustes/<VERSION> (+<repo url>)', the startup log line, and the 'version' field on '/api/status'.

THE WORKFLOW RUNS ONLY ON A PUSH TO MAIN THAT CHANGES THE CONTAINER, AND ON A MANUAL RUN FROM THE ACTIONS TAB.  The push trigger's 'paths' list is what the build reads:  'app/**', 'media/procrustes.png', 'entrypoint.sh', 'Dockerfile' and '.dockerignore';  a push touching none of them, documentation, the template or the workflow itself, starts no run.  A file added to the build context goes on that list.  GitHub starts one run per push, so a push carrying several commits builds the last of them.

## 24.  Validation and testing

THERE IS NO LOCAL TEST SUITE AND THERE SHOULD NOT BE ONE.  A workstation and this container are different environments, so functionality is validated in the container and nowhere else.

While code is being written, the only validation performed is validation of the code itself:

```
python3 -m compileall -q app          every module parses
python3 -c "import app.main"          the package imports, no circular imports
python3 -m app.check_names            every name a function loads is defined in its module
```

All three are properties of the source.  The CI workflow runs exactly these three as its 'validate' job, and the image job depends on it.

THE THIRD CHECK EXISTS BECAUSE THE FIRST TWO CANNOT SEE A MISSING CONSTANT:  a name in a function body resolves when the function runs, so a removed module-level constant passes both and fails with 'NameError' at run time.  'app/check_names.py' is a standard-library AST pass reporting any name a function loads that is visible to it nowhere.

THE TEST INSTANCE IS WIPED FOR EVERY BUILD:  'state.db', 'import/', 'encode/', 'complete/' and '.quarantine/', so title ids restart from 1 and nothing in 'complete/' is promoted.

THE STORE HAS ONE SCHEMA AND NO UPGRADE CODE BEFORE 1.0.0.  'state.SCHEMA' is every table as it stands, and a column is added by editing it, because no 'state.db' outlives a build;  an older store fails on the first write to a new column and is wiped.  From 1.0.0 the store carries 'PRAGMA user_version' and a schema change is a numbered step run from the stored version to the code's.

FUNCTIONALITY IS VALIDATED AGAINST A BUILT CONTAINER, BY HAND.  Every case asserts on a file, a filename, a tag block, a track list, an API response, an exit code or a health state;  no case reads a log line, and every case is repeatable from a stated starting state.

THE ROUTER CASES ARE THE HIGHEST RISK.  A misrouted title produces a valid file with the wrong tradeoff and nothing fails.  State the expected gate and encoder per case and read both back from '/api/titles/<id>', corroborated against the output file's codec.  Colour flags, per section 14, are checked on the output file's properties rather than on the command that produced them.

The instance lock, the handover between instances and the SIGTERM path are container cases.

## 25.  Decisions and their rationale

### x265 is the default output codec, not AV1

AV1 is 25 to 30 percent more efficient and is where this library should end up, but the current Apple TV 4K has no AV1 hardware decoder, and Jellyfin's transcode to h264 spends some of the quality the AV1 encode paid for;  direct play has no failure mode.  So AV1 is built and selectable, 'output_codec' defaults to hevc for both kinds, and flipping it is a settings change plus a calibration batch, which is why encoder selection is a router.

### The manual review gate became an automatic readiness check

The old pipeline stopped for a human before encoding.  It is automatic and holds on failure;  DRY_RUN and the held queue buy back the confidence that gate provided.

### Television is processed automatically in aired order

Chosen over a per-show held decision.  The protection is section 11's title match, not the order:  the number is derived from the match, so release-group renumbering cannot propagate.

### TMDb is the only provider

Jellyfin titles and numbers from TMDb by default, so identification, episode numbering and titles come from TMDb's API alone.  The tvdb id in folder names and tags is TMDb's mapping;  the name and tag forms are unchanged.

### The web UI requires a login, over HTTPS only

Section 29 carries the mechanism.  The login is in-app and optional:  the first visit to a fresh store asks whether to require authentication, the answer is a setting, and switching it off opens the dashboard and the API to anyone who can reach the port.  Off is a logged degradation with a header pill, in the shape of DRY_RUN.

TLS DOES NOT CHANGE WHO CAN USE THE API.  The listener is HTTPS on 443 with no HTTP listener and no redirect;  TLS buys that the traffic, the password and the session cookie are not readable in transit, and the cookie is marked Secure.

THE TLS HANDSHAKE RUNS IN THE REQUEST THREAD, UNDER A TIMEOUT, because in 'accept()' on the one serving thread a client that sends nothing stalls every request.  'webui.Server.get_request' wraps each accepted connection without a handshake and 'Handler.setup' completes it under 'HANDSHAKE_TIMEOUT';  'Handler.timeout' bounds each request after it.

A HANDLER FAILURE IS A JSON 500 AND A LOGGED TRACEBACK, ON BOTH VERBS:  'do_GET' and 'do_POST' each end in a catch-all, since an exception leaving 'http.server' reaches only stderr.  A POST body is read before the session gate, so one over 'MAX_BODY_BYTES' answers 413 unread.

A MOUNTED CERTIFICATE WINS, AND WITHOUT ONE THE CONTAINER GENERATES ITS OWN.  'tls.resolve' reads 'CERT_DIR':

```
both named files present       loaded;  a pair that does not load exits non-zero
exactly one of the two         exits non-zero naming the absent file
neither, or no CERT_DIR        the self-signed pair under 'MEDIA_CONFIG/tls/', generated first when needed
```

A SUPPLIED PAIR THAT IS BROKEN IS NEVER REPLACED BY A GENERATED ONE, which would hide the operator's certificate gone wrong.  The exit happens before any listener is created, so there is no silent downgrade to HTTP;  under 'restart: unless-stopped' that is an intended restart loop.  A generation that fails exits the same way.

THE GENERATED PAIR LIVES IN 'config/' AND IS MADE BY THE DROPPED USER.  'config/' is persistent, so the pair survives a restart and a browser exception stays valid.  'main' resolves it after the instance lock and after 'Layout.ensure', so the files are owned by PUID with the key at 0600.  'tls.generate' runs one 'openssl req -x509':  an ECDSA P-256 key, 397 days, 'subjectAltName' from 'TLS_HOSTNAMES' and 'extendedKeyUsage=serverAuth', written as '.part' and renamed, key first.

IT IS REGENERATED AT STARTUP ONLY, AND ONLY FOR A STATED CAUSE.  'tls._stale' regenerates when a file is absent, when the pair does not load, which covers an interrupted rename, when 'openssl x509 -checkend' says it expires within 30 days, and when its names differ from 'TLS_HOSTNAMES'.  Expiry and names are read back from the certificate itself.  A regeneration changes the fingerprint a browser has accepted, and a container running past the expiry serves the expired certificate until its next start.  The container hostname is left out of 'TLS_HOSTNAMES', since it changes when the container is recreated.

A SELF-SIGNED START IS A LOGGED DEGRADATION WITH NO PILL.  'main' logs two warnings, the directory and the certificate's SHA-256 fingerprint with its expiry, and that is the only record;  the browser's own warning is what the operator sees.

THE CONTAINER DOES NOT VALIDATE THE CERTIFICATE IT IS GIVEN.  Do not add issuer or chain checks:  the operator owns what is mounted, and chain validation would reject a private-CA certificate.  The healthcheck probes '127.0.0.1' with verification disabled, since a service-hostname certificate fails against a loopback address and the probe tests liveness.

## 26.  ARM configuration, upstream

Automatic Ripping Machine produces most of what arrives in 'import/'.  It is not part of this container, but its settings determine what the container is handed.

```
MINLENGTH        2400     titles under 40 minutes are ineligible
SKIP_TRANSCODE   true     ARM keeps MakeMKV output, largest file assumed main feature
RIPMETHOD        mkv      MakeMKV direct
PREVENT_99       false    setting true ejects the disc and rips nothing
MAINFEATURE      inert    HandBrake option;  with SKIP_TRANSCODE true, HandBrake never runs
```

MINLENGTH IS THE SETTING THAT MATTERS.  Below it a bonus featurette qualifies as a disc's main feature;  2400 is what makes the 40 minute movie floor in section 7 a second line of defence rather than the only one.  Every 'HB_*' setting does nothing while SKIP_TRANSCODE is true.

## 27.  The library audit

A BACKGROUND SWEEP FOR EVERY DEVIATION THE PASSTHROUGH PATH CAN CORRECT, AND NOTHING THAT NEEDS AN ENCODE.  'audit.Auditor' is a thread beside the watcher.  It walks the mounted libraries with 'os.walk', never glob, opens files read only, and assesses each against exactly the set the passthrough path repairs:

```
container not Matroska                    remux
foreign audio or subtitle tracks          language strip
audio default count not exactly 1         flag repair
non-forced subtitle marked default        flag repair
forced subtitle present, default count    flag repair
  not exactly 1
subtitle named forced without the flag    flag repair
video track language not eng              flag repair
tag block missing, inverted or flattened  tag rewrite
folder and file names differ from the     republish through the pipeline
  names the tag block would produce
a path component breaks a section 9 rule  republish through the pipeline
segment title differs from the tag TITLE  mkvpropedit
statistics missing or stale               statistics refresh
HDR declaration short of the bitstream    mkvpropedit, section 12
HDR color values against the bitstream    mkvpropedit, section 12
a single-numbered file whose length says  listed with its range name, no repair
  two episodes
```

Resolution, bit depth, codec, letterbox and PAL speed-up are never repairable.  They need an encode, which is the loss gate 1 exists to prevent;  they are measured and judged against section 7's rules in the report.

THE NAMING CHECK NEEDS NO PROVIDER.  The audit builds the names the pipeline would publish, through the same 'titles.movie_folder', 'movie_filename', 'show_folder', 'season_folder' and 'episode_filename', and compares whole names with what is on disk.  A tag that is itself wrong, with names that agree with it, passes until rung 1's verification rewrites it in the pipeline.

- A NAMING ROW NEEDS A COMPLETE TAG BLOCK.  A block missing any field the name needs reports 'tag incomplete' once per row and compares nothing;  the 'tag structure' row already carries that finding.
- A MOVIE BLOCK NEEDS TITLE AND DATE_RELEASED, AND ONE WITHOUT BOTH IDS IS NAMED IN THE MANUAL FORM, per section 10, so a manual movie passes;  so does any library movie whose block lacks an id.  A show block still needs both ids, and a manual show without them reports 'tag incomplete'.
- FINDINGS ARE PER FILE.  A wrong show folder is one finding on every episode in it.
- THE SHOW FOLDER'S YEAR COMES FROM THE FOLDER, since the COLLECTION block carries no year;  'YYYY' when it has none.

THE TWO-EPISODE LISTING PROPOSES AND DOES NOT ACT.  A television file whose on-disk code is a single episode N is listed when no file in its season folder carries N+1 and its video duration is at least 'range_duration_ratio' times the median of the folder's other files, three others at least;  season 0 is exempt, as specials vary in length.  The rule is per folder while the sweep skips unchanged files by stat, so 'findings' keeps 'duration_s' per file and 'Auditor._folder_phase' re-derives the row from stored figures after every complete pass, probing a row recorded without a duration;  a later N+1 file clears the row.  The row carries the range name section 10's form would give the file from its own tag block, and 'repair' None, so it shows no Import button.  A double-length episode the catalogue numbers as one is listed too;  the audit has no catalogue.  The threshold is unmeasured.

Repairing a naming finding is the same Import as any other:  rung 1 reads the embedded block, verifies it, and the published names are regenerated from it.  For a folder-only defect that copies every file in the folder through the pipeline;  renaming the folder by hand is the cheaper route and remains the operator's, per section 2.

THE AUDIT STORES THE MEASUREMENT, AND THE REPORT JUDGES IT AT READ TIME.  'assess' keeps the container summary, the cropdetect result ('media.detect_crop_for', candidates only, 0 px for no bars), the tag structure and the statistics ratio in 'measured' beside the check rows.  'report.build_row' runs 'standards.values' and 'rules.evaluate' over them with the current settings, so a rule change shows with no rescan.  The sweep reads no packets, so the bitrate and 'frame_count' are the statistics tags', the frame rate and duration the container's, and the three completeness columns are blank.

THE AUDIT'S 'findings' FIGURE IS THE REPORT'S JUDGMENT, NOT THE AUDIT'S:  the files with a broken rule that is not ignored, 'report.count_broken' over the stored measurements with the current settings.  'Auditor.broken_count' recounts after a settings change, a rescan and a pass, and at most once per 'BROKEN_COUNT_INTERVAL' during one, since every page polls '/api/status'.  The sweep's per-file log line carries no verdict.

IT IS THROTTLED AND IT SKIPS WHAT HAS NOT CHANGED.  'AUDIT_INTERVAL' seconds between files, 0 disabling it;  a 'findings' table records path, size and mtime per file, so a repeat pass is mostly 'stat' calls;  a pass restarts 'AUDIT_SWEEP_INTERVAL' seconds after the last.  It never starts with no library mounted.

THE SKIP KEYS ON SIZE, MTIME AND A STORED CONTAINER SUMMARY, SO A CHECK CHANGE NEEDS A WIPE.  A row whose 'measured' lacks 'container' is re-assessed on the next pass;  an unreadable file stores it as None and is skipped like any other.  'Scan for New Content' on the report is 'POST /api/audit' with an empty body, which starts a pass at once.  'Rescan Entire Library', 'POST /api/audit' with '{"rescan": true}', runs 'Auditor.rescan':  the findings table is deleted and a running pass is stopped through the '_restart' event, so the next pass is a first pass.  The wipe takes the repair links with it;  the title rows are untouched.

REPAIR IS BY RUNNING THE FILE THROUGH THE PIPELINE.  A row with a broken repairable rule that is not ignored carries 'POST /api/audit/<id>/import', which copies the library file into 'import/' as '<name>.part' and renames it;  it refuses when the root lacks the space, when the name is already in 'import/', or while a title for that file is in the pipeline, per section 6.  The loop still ends by hand.

A COPIED TITLE MUST NOT COMPARE AGAINST ITSELF, which section 8 would hold as a no-vote pair.  The finding records the import path, the watcher stores 'origin_path' on the row, and 'incumbent.find' skips that one realpath in either root.  Only the comparison is skipped, not through 'overridden', which is far broader.
THE LIBRARY QUALITY REPORT IS ITS OWN PAGE, NOT A DIALOG.  'report.html' at '/report', from the dashboard corner, and 'GET /api/report' for its data:  one row per file with the columns of 'rules.COLUMNS' in their order, title first, then the comparison gates' attributes in gate order.  Every column sorts and filters, with headings and title column sticky.  A broken repairable rule makes the row red, a broken standard yellow, and each marks its cell.  A row expands in place to the check table, container beside bitstream for the HDR rows, expected beside actual for the rest.

## 28.  Out of scope

Not in this repository, and adding them needs a decision rather than a commit:

- Any write path into a media library.  See section 2.
- YouTube.  Those rips are organised by hand and no naming, tagging or encoding standard applies.
- Music.  No standards are defined for it anywhere yet.
- Host-specific packaging.  No Unraid Community Applications template.  The deliverable is the image plus a reference compose file that runs anywhere with Docker and a render node.
- The workstation scripts.  They live in their own tree and continue to run there unchanged.

ONE EXCEPTION TO THE PACKAGING RULE, ADDED DELIBERATELY.  The Dockerfile carries 'net.unraid.docker.icon', inert on every other host, because a container with no icon makes the auto-refreshing Unraid Docker page fill the host's '/var/log' tmpfs with errors.  The icon lives at 'media/procrustes.png', a placeholder expected to be replaced.  THE SAME FILE IS THE DASHBOARD FAVICON.  The Dockerfile copies it into 'app/static/' and 'webui' serves it at '/favicon.ico' as 'image/png' with a day of cache;  the page declares it with a 'link rel=icon'.

UNRAID HOST PATHS ARE '/mnt/data' OR '/mnt/cache', NEVER '/mnt/user'.  Every example and default in the README and 'templates/procrustes.xml' names a pool path, because modifying files through the '/mnt/user' user-share layer is unstable.

## 29.  Authentication

THE LOGIN IS IN FRONT OF EVERY PAGE AND EVERY API ROUTE BUT FIVE:  'GET /api/health' for the healthcheck, 'GET /api/login' for whether authentication is on and the first account exists, 'POST /api/setup' and 'POST /api/setup/totp' for the first run, and 'POST /api/login'.  Everything else under '/api/' answers 401 '{"error": "login required"}' without a session, and every page in 'webui.PUBLIC_PAGES' serves 'login.html' in its place;  the favicon and 'webui.SHARED_ASSETS' are served to anyone.  'webui.Handler._user' is the one gate:  the session from the cookie, or the synthetic operator while authentication is off.

THE FIRST RUN IS ONE STATE, 'auth_enabled' ON WITH NO USER ROW.  The page asks 'Require Authentication?'.  No stores 'auth_enabled' off.  Yes takes a username and a method, Password, OTP/Google Authenticator or MFA with both, enrols the authenticator inline, and 'Auth.setup' verifies every factor the mode needs before the row is written;  'user_create' checks the count inside the store lock, so two first-run posts cannot both succeed.  No account is seeded and no default password exists;  the window before the first answer is open to whoever reaches the port, accepted as narrower than a seeded credential.

THREE MODES PER USER, AND THE ROW'S MODE IS WHAT THE LOGIN CHECKS.  'password' needs a password hash, 'totp' needs a confirmed secret, 'both' needs both, and 'auth.mode_allowed' refuses a mode the row cannot satisfy.  The login form is one form for every mode and the server ignores a factor the row does not require, so the page never reveals which factors a username needs.  Every failure answers 401 'login failed', the reason going to the log with the username and the address.  An unknown username, and a row whose mode needs no password, are verified against a dummy hash, so every path costs one argon2 verification.

ARGON2ID AT THE LIBRARY DEFAULTS, RECORDED AND NOT RETUNED.  'argon2.PasswordHasher()':  argon2id, three passes, 64 MiB, four lanes, a 32-byte hash and a 16-byte salt.  A stored hash that no longer matches those parameters is rehashed on the next successful password login.

TOTP IS RFC 6238 OVER RFC 4226 IN THE STANDARD LIBRARY, AND A CODE IS ACCEPTED ONCE.  HMAC-SHA1, six digits, a 30 second step, a window of one step either side, a 160-bit secret from 'secrets.token_bytes' in unpadded base32.  'auth.verify_code' returns the step it accepted and refuses any step at or below the row's 'last_totp_step';  the comparison is 'hmac.compare_digest'.  The secret is stored in the clear in 'state.db', since the server has to compute the same code.

THE ENROLMENT TRAVELS INLINE, NEVER IN A URL, which would land the secret in the handler's debug log line.  'auth.enrolment' returns the secret, the otpauth URI and the QR as an SVG string, 'qrcode''s 'SvgPathImage', in one JSON body;  Pillow is never imported.

A SESSION IS A RANDOM TOKEN THE STORE KNOWS ONLY BY ITS HASH.  'secrets.token_urlsafe(32)' in the cookie, its SHA-256 in 'sessions', expiring 'session_hours' from login;  logout deletes it, a password change the user's other sessions, and removing a user all of theirs.  The cookie is 'procrustes_session' with 'Path=/; Secure; HttpOnly; SameSite=Strict'.  'SameSite=Strict' plus JSON-only POST bodies is the CSRF guard;  nothing else is added.

FIVE FAILURES IN FIFTEEN MINUTES LOCK THE USERNAME AND THE ADDRESS.  'auth.Lockout' is in memory, keyed both ways, and answers 429 with 'Retry-After' for the rest of the window, a correct login included.  A restart clears it, accepted, since it bounds the argon2 cost and the guessing rate.

EVERY CREDENTIAL CHANGE RE-CHECKS A FACTOR IN THE SAME REQUEST.  Changing the mode or the password, removing the authenticator and switching authentication off take the current password or a fresh code, which advances 'last_totp_step', through 'Auth._confirm'.  Enrolling an authenticator writes 'totp_pending' and nothing else until a code confirms it.  Removing the authenticator is refused while the mode needs it.  Any signed-in user adds and removes users;  a user cannot remove their own account, which keeps at least one in the table.

THE SWITCH HAS ONE ROUTE AND TWO DIRECTIONS, 'POST /api/account/auth'.  Off needs a signed-in user and a factor and logs who did it at warning.  On has no precondition and sets no cookie;  the next load is the login form, or the first-run page with no users.  Sessions are not touched either way.  While off, User Settings shows only the switch, every per-user and user-management endpoint answers 409, the header carries the 'AUTH OFF' pill, Sign out is hidden, and startup logs a warning.

EVERY PAGE REACHES THE LOGIN THROUGH A 401.  Every page's 'fetch' goes through 'api' in 'common.js', which reloads on 401 onto 'login.html', which returns the browser to the path it was on.  User Settings is 'account.html' at '/account'.
