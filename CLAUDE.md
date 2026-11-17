# procrustes - operating ruleset for this repository

## 1.  What this file is

THIS FILE IS THE SOURCE OF TRUTH FOR THIS REPOSITORY:  what the container must do, what it must never do, and the constraint each rule rests on.

The full media library standards, covering the workstation scripts, the NAS layout, library-wide audits and the music library, live in a separate CLAUDE.md alongside those tools.

## 2.  Hard boundaries

THE CONTAINER NEVER WRITES TO A MEDIA LIBRARY.  Libraries are mounted read only at the container boundary, a stronger guarantee than any check in Python.  The guards in 'app/paths.py' stay anyway as defence in depth.

PROMOTION INTO THE LIBRARIES IS MANUAL, ALWAYS.  The pipeline ends at 'complete/'.  No code in this repository moves a finished title into a library, and none should be added.

NOTHING THAT MATTERS IS EVER DELETED.  A failure holds;  a rejected file and a completed source go to quarantine.  Nothing in a library, nothing incoming and nothing in 'complete/' is ever removed.  Three exceptions.  The encode area:  intermediates are removed once their successor exists, and a job directory no running title holds is reclaimed, per section 19.  An empty folder under 'import/', 'hold/' or 'complete/':  when a file moves out, 'paths.prune_empty_folders' removes its parent folders upward while each is empty, stopping at the root or at the first folder with anything left in it;  the climb passes the write guard at every step and removes directories only, never a file.  And a file in 'complete/' that a later arrival beat under section 8:  it is moved to '.quarantine' when the winner publishes, never deleted, and its row moves to QUARANTINED naming the title that superseded it.

A PROVIDER ID IS NEVER GUESSED, AND NOTHING PASSES IDENTIFICATION UNIDENTIFIED.  A title that cannot be resolved holds, and an identification hold is not forceable:  it leaves only when the operator confirms an identity, the best match or one entered by hand, or discards it.  A manual identity carries only what the operator entered and is named with the absent parts dropped, per section 10.

## 3.  Repository layout

README.md carries the module tree.  Two things it does not say:  'app/static/' is vanilla JS with no framework, its four signed-in pages sharing 'common.js' and 'common.css', which 'webui.SHARED_ASSETS' serves without a session, and 'app/data/' holds FileBot's release-group and media-source lists, CC0, and the Moby word list, public domain, each vendored with SOURCES.

'app/' is a single Python package with two third-party dependencies and no more.  The standard library is sufficient for everything else and the HTTP client is hand-rolled on urllib.  KEEP IT THAT WAY.  No requests, no npm, no framework, no CDN.

THE TWO EXCEPTIONS ARE NAMED, AND EACH DOES ONE THING THE STANDARD LIBRARY CANNOT.  'argon2-cffi' is argon2id password hashing;  'hashlib' has no Argon2.  'qrcode' renders the authenticator enrolment as an SVG.  Both are Alpine community packages, 'py3-argon2-cffi' and 'py3-qrcode', never fetched from an index at build or run time;  the build gate in section 22 asserts both import, and the CI validate job installs the same two from PyPI because 'import app.main' runs there on a bare runner.  'app/auth.py' is the only module that imports either.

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

QUARANTINE LIVES UNDER 'complete/', a dotted directory beside finished work.  The only reads of 'complete/' are the section 8 incumbent lookup, which matches provider-id folders and skips a dotted name, and the per-row file checks of '_close_collected', so a dotted sibling costs nothing.

A MISSING ROOT IS A STARTUP ERROR.  'MEDIA_ENCODE' and 'MEDIA_CONFIG' are validated only when set explicitly;  unset, 'Layout.ensure' creates them under the root.  'config/' has to be persistent wherever it lands:  it holds the SQLite store and the flock that section 19's single-instance guarantee depends on.

THE ENTRYPOINT TAKES OWNERSHIP OF THE WRITABLE MOUNT POINTS BEFORE DROPPING PRIVILEGES, because Docker creates a missing '-v' host directory as root:root.  It compares the owner of 'MEDIA_ROOT', 'MEDIA_ENCODE' and 'MEDIA_CONFIG' against PUID:PGID and chowns the mount point itself, never recursively:  a recursive pass would walk the whole share, and the libraries and '/certs' are read-only mounts on which a chown fails.

DEGRADE, DO NOT FAIL, APPLIES TO THE LIBRARIES ONLY.  Without a library mount the incumbent comparison is skipped and every title is treated as new, logged at startup and shown in the UI.

EVERY FILE THE PIPELINE WRITES FOR A TITLE IS WRITTEN ON THE ENCODE MOUNT, AND WRITTEN THERE ONCE.  The encode mount is the fast storage and the one that wears, so each title takes one full-file write and every later step is a header edit or a read:

```
passthrough, Matroska, nothing to drop      one copy
passthrough, Matroska, foreign tracks       one mkvmerge strip, read straight from import/
passthrough, other container                one ffmpeg conversion from import/, dropping foreign tracks as it goes
encode                                      one ffmpeg run from import/:  conversion, strip and encode together
flags, HDR declaration, tags, statistics    header edits, plus one full read for the statistics
packet count verification                   one full read of the source and one of the output
```

The source in 'import/' is read where it lies and never modified, which is what lets the first rewrite stand in for a copy.  A pre-encode work file would be a second write, so an encode-bound title has none;  section 6 carries what that moves.  A second write happens in one case:  a conversion whose output mkvmerge still reads as carrying a foreign track, which 'media.strip_foreign' then drops.  Startup compares 'os.stat().st_dev' of the encode mount against the complete mount and warns when they match.

STAGING HAPPENS BEHIND THE ENCODER SLOT.  A title's job directory is written by the pool thread that claimed it, so at most 'cpu_slots + gpu_slots + 1' job directories are held at once whatever 'max_jobs' says, and section 19's reclaim holds the encode area to that on disk.

Admission control requires roughly 'encode_headroom' times the source size free before a job starts, beyond what running jobs are still owed.  Free space alone is the same figure for every thread admitted together, so each admitted job reserves its need in 'orchestrator._reserved' and an admission subtracts every other job's reservation less what its directory already holds.  With one write per title the default headroom of 3.0 overstates the need, which is at most the source size;  it is the operator's figure.  There is no guard for memory:  sizing CONTAINER_MEM is the operator's call and an OOM kill mid encode is an accepted failure mode.

## 5.  Configuration

TWO SURFACES, BY WHAT THEY DESCRIBE.  The environment is the deployment surface, read once at startup, validated, and echoed into the log and onto '/api/status'.  Everything the pipeline decides with is a setting:  stored in the 'settings' table in 'state.db', edited on the Application Settings or Media Standards page, read at the point of use, and echoed into the log at startup with a mark on every stored value.

```
MEDIA_ROOT           /media            required rw, the one mount everything derives from
MEDIA_ENCODE         <root>/encode     optional, per-title work area on faster storage
MEDIA_CONFIG         <root>/config     optional, state.db, lock, cache, logs
LIBRARY_MOVIES       unset             ro movie library
LIBRARY_TV           unset             ro tv library
CERT_DIR             /certs            optional ro mount holding a supplied TLS certificate and key
TLS_CERT_FILE        fullchain.pem     certificate name within CERT_DIR
TLS_KEY_FILE         privkey.pem       private key name within CERT_DIR
TLS_HOSTNAMES        localhost,127.0.0.1  names and addresses in the generated certificate, see section 25
PUID / PGID          required          identity the supervisor drops to
RENDER_GID           unset             supplementary group for /dev/dri, GPU off if unset
RENDER_NODE          /dev/dri/renderD128  render node the GPU probe and QSV encoder use
WEB_PORT             443               HTTPS only, there is no HTTP listener
DRY_RUN              0                 1 logs every intended action and performs none
LOCK_WAIT_TIMEOUT    0                 seconds to wait for the instance lock, 0 waits forever
LOCK_WAIT_INTERVAL   15
LOG_LEVEL            info              info or debug, see section 20
AUDIT_INTERVAL       2                 seconds between library files audited, 0 disables the sweep
AUDIT_SWEEP_INTERVAL 3600              seconds between passes over the libraries
```

Adding a variable means adding it to 'Config.as_dict()' and to this table;  NOTHING ENFORCES THAT, and one missing from 'as_dict()' silently vanishes from the banner and the status endpoint.

ELEVEN VARIABLES ARE NOT READ FROM THE ENVIRONMENT AT ALL.  'config.REMOVED' names them:  OUTPUT_CODEC, CRF, TV_ENCODE_SD, MAX_JOBS, GPU_SLOTS, CPU_SLOTS, ENCODE_HEADROOM, ENCODE_THREADS, POLL_INTERVAL, MTIME_QUIET, GRAIN_THRESHOLD.  One present is listed in 'Config.ignored' and 'main' logs a warning naming it and the settings page.  Nothing seeds a setting from the environment.

### Settings

'app/settings.py' IS THE ONE REGISTRY.  'SETTINGS' declares every setting once:  key, group, label, one sentence of help, type (int, float, bool, str, choice, list, table), default, whether it is per kind, and its bounds, choices or pattern.  The default of a setting that replaced a module constant is that constant.  README.md carries the table.

A GROUP NAMES THE PAGE THAT RENDERS IT.  Each 'GROUPS' entry carries a page, 'settings', 'standards' or 'account', and 'describe()' emits it.  'settings.html' serves both '/settings' and '/standards' and filters groups by the page its path names.  The Media standards group renders on Media Standards only, as section 7's rule rows.  The Access group ('auth_enabled', 'session_hours') renders on User Settings only.  'auth_enabled' has one write route, 'POST /api/account/auth';  'Settings.update' and 'reset' refuse it from '/api/settings' with 'set from the User Settings page', and 'Auth' writes it with 'internal=True'.

A PER-KIND SETTING HAS ONE VALUE FOR MOVIES AND ONE FOR TELEVISION, stored as 'key.movie' and 'key.tv'.  Everything under Encoding is per kind except 'passthrough_codecs' and 'x265_dv_vbv_kbps', and so are the grain threshold and the display and runtime floors.  'Settings.profile(kind)' resolves one kind into a flat dict, adds the derived 'threads_per_job', and is what the orchestrator hands to 'encode', 'standards', 'compare', 'media', 'probe' and 'tags', which take the figures as parameters and never read the settings object.  'provider.Provider' and 'provider.Client' hold the settings object and read per call.

A CHANGE APPLIES AT THE NEXT READ, AND A ROUTED TITLE KEEPS ITS PARAMETERS.  'Settings.update' validates every value in the batch, runs the cross-key rules ('poll_interval' below 'mtime_quiet', the two slot counts not both zero, the resolution class widths and heights each ascending) against the merged result, and writes the whole batch in one transaction or nothing.  '_route' snapshots 'encode.encoder_params(profile)' into the decision as 'params', stored in 'decision_json', and '_encode' builds the command from that snapshot;  a decision without 'params' goes back to assessment.  The sidecar 'encode.job' still wins per title.

THE POOLS RESIZE LIVE.  'orchestrator.Pools' carries a target per pool;  a worker runs while its index is below its pool's target and checks that between titles, so a shrink never interrupts a running encode.  '_ensure_workers' starts a thread for every index below the target with no live thread, and 'apply_settings' calls it when 'max_jobs', 'gpu_slots' or 'cpu_slots' changed.  A WORKER THAT DIES IS RESTARTED:  every worker thread runs under 'Orchestrator._guarded', which logs whatever escapes the worker loop, and the watcher calls '_ensure_workers' on every poll.  '_run' guards its own FAILED write, so a store error recording a failure does not end the thread.  'Pools.snapshot' carries the targets beside the live counts.

THE ENDPOINTS.  'GET /api/settings' returns 'Settings.describe()' with the pool snapshot;  'POST /api/settings' takes '{"set": {key: value}}' and '{"reset": [keys]}', returns the same body with 'changed' on success, and 400 with '{"errors": {key: why}}' having written nothing.  The page is 'app/static/settings.html' at '/settings'.  A link to '/settings#f-<key>' lands on that field:  the page renders its fields after load, so it scrolls to and focuses the hash target itself once they exist.

A SETTING CAN BE SECRET, AND THEN ITS VALUE NEVER LEAVES THE STORE.  'banner', 'as_dict' and the change log show 'set' or 'unset' through 'Settings.display';  'describe' carries 'is_set' and an empty value;  'profile' omits it;  the page renders a password field whose empty value changes nothing.  A setting with a 'check' has it run by 'Settings.update' on a changed, non-empty value before the batch is written, and its answer is the key's error.

THE TMDb API KEY IS REQUIRED, AND NOTHING GOES WITHOUT IT.  'tmdb_api_key' is secret, takes the v3 API Key or the Read Access Token per section 11, and its 'check' is 'provider.check_key', a call to '/3/authentication':  a rejected key or an unreachable TMDb refuses the save.  While 'Settings.tmdb_key_set' is false, the watcher poll, the assessment workers, the three pools and the audit sweep wait, a sweep in progress stops without pruning, the decision endpoint and the audit Import answer 409, '/api/status' carries 'tmdb_key_set' false, the dashboard shows 'NO TMDB KEY' in red as a link to the key field, which is alone in the TMDb group at the top of Application Settings, and 'Orchestrator.ready' logs each change of state once.  The job reclaim and the queue reorder run regardless.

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

EVERY TOOL RUNS THROUGH 'app/runner.py'.  'runner.run' is the one captured subprocess call, with 'PROBE_TIMEOUT' for a probe, 'EDIT_TIMEOUT' for a header edit and no timeout for a full-file rewrite;  'runner.run_cancellable' is the tracked encode of section 19;  'runner.failure' is the one rendering of an exit code with the tail of both streams, since mkvpropedit reports on stdout.

## 6.  The chain

```
DETECTED     size stable across two polls, mtime quiet
PROBED       one ffprobe pass, classify movie or tv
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

THE STORE IS THE QUEUE, AND THE ORDER IS THE OPERATOR'S.  There is no in-memory queue.  Every row whose stage is neither stopped (HELD, QUARANTINED, FAILED) nor complete (PUBLISHED, CLEANUP) is queued, ordered by 'queue_order', and a worker takes the first unclaimed row that belongs to it:  an assessment worker one in an assessment stage, a pool thread one whose stored decision lists its pool, and an HEVC decision under section 14's 'both' lists two.  A claim is an entry in 'orchestrator._claims' under one lock, held from the pick to the end of the worker's run;  in-memory is correct because section 19 guarantees one process.  An idle worker waits on 'orchestrator._wake' and is woken by every store transition through 'Store.on_change', a generation counter closing the gap between a failed pick and the wait;  'IDLE_WAIT' is the fallback.  The pick reads 'Store.queue_rows', a projection of the queue columns and the decision alone.  A later-stage row with no stored decision is re-assessed by the assessment pick.  Resume is the same pick loop on startup, so a title resumes at its stored place;  a PUBLISHED row is not queued and is not re-run, a cleanup failure notwithstanding.

'Store.place' gives a row its place when it enters or re-enters the queue, writing only the rows whose order changes, one row for a place at the back:  detection, reimport, retry, force, identify and an expired backoff all put it at the back;  an episode joins the end of its show's block, and 'place' runs again at IDENTIFIED once the show is known, so a show's queued episodes are always contiguous.  'POST /api/queue' takes the whole unlocked order as '{"id": n}' and '{"show": name}' items, a show item standing for every queued episode of that show in season and episode order, and refuses the batch when it omits a queued row, repeats one, or names a row any worker holds, an assessment worker included.  Forget refuses a row any worker holds:  'Orchestrator.forget' checks the claim and deletes the row under the claims lock, so no worker writes to a row that is gone.  'queue_view' gives every claimed row 'slot', its pool, and 'processing', its place in claim order, with no queue position, and numbers the waiting rows from 1 by 'queue_order';  '/api/titles' carries 'queue_position', 'processing_position', 'locked' and 'slot' on every row.  EVERY TITLE IS IN ONE DASHBOARD BOX.  A title a worker holds is in Processing, one tile each, whatever its stage;  a waiting title is in Queue, draggable, an episode grouped under its show;  Held and Ready to promote take only rows no worker holds.

A STAGE TRANSITION IS ONE TRANSACTION.  'Store.advance' writes the row and its history lines together, 'notes' being lines ahead of the stage's own, so a hold lands its moved path, its reasons and its history at once.  'state.db' runs WAL with 'synchronous=NORMAL', which syncs the disk at a checkpoint and not at every commit:  a host power loss can drop the last commits and leave a row a step behind its files, and cannot corrupt the store;  a process crash loses nothing.

EVERY LIST READ OF THE STORE IS CAPPED AT 1000 ROWS, NEWEST 'updated_at' FIRST.  '/api/titles' reads light rows, without the probe, the comparison tables, the candidates and the output probe, which the detail endpoint carries;  'comparison' and 'sibling_comparison' are true on a light row that has one.  'Store.all' carries the cap and every reader inherits it:  '/api/titles', and through it the dashboard's boxes, counts and reorder body;  '/api/held', per stage;  and '_close_collected', per stage.  A running encode stamps no 'updated_at' while it runs, since its progress lives in memory, so past the cap the Processing tiles are the first rows the dashboard loses.

THE THREE ASSESSMENT STAGES RUN THROUGH BEFORE ANYTHING HOLDS.  SCREENED, IDENTIFIED and COMPARED are read-only, so a failure in one records its reasons and the next still runs, and the title holds once with everything the three found;  a clear comparison loss quarantines immediately.  STAGED, REMUXED and ENCODING cost hours and disk, so they are not run speculatively, and a title can hold a second time at READY or VERIFIED.

PUBLISHED IS THE END OF THE PIPELINE FOR A PERSON;  CLEANUP IS HOUSEKEEPING, and a CLEANUP failure must never present a published title as failed.  'state.COMPLETE' is the pair, and the dashboard reads it as one figure.

A TITLE IS IN THE PIPELINE UNTIL IT IS PROMOTED, AND THE WATCHER NEVER RECYCLES A ROW THAT IS.  'state.in_pipeline' is true for every stage but QUARANTINED, with three readers:  'report.import_state', 'repair.RepairCopies.start' and the reappearance branch in 'orchestrator.scan'.  A path whose row is published and not yet promoted is skipped with one log line;  Forget reopens it.

A ROW'S SOURCE PATH FOLLOWS ITS FILE.  'source_path' is unique across rows, so a row must never claim a path its file has left:  '_quarantine' and '_retire' set it to the quarantine destination beside 'quarantine_path'.  A later title can then be held to, or released to, a name an earlier one used, and a new file at a quarantined or retired title's old path is a new row;  the reappearance branch meets only a row whose file is still at that path, a DRY_RUN quarantine or a failed retire.

A ROW LEAVES READY TO PROMOTE WHEN ITS OUTPUT LEAVES 'complete/', AND LEAVES QUARANTINED WHEN ITS FILE LEAVES '.quarantine'.  'orchestrator._close_collected' runs on every watcher poll:  a PUBLISHED or CLEANUP row whose 'output_path' is gone moves to QUARANTINED when its retired source is still there and is forgotten when no file remains;  a QUARANTINED row with no file at any of its three paths is forgotten.  The test is 'state.files_present', the same one 'webui.annotate' reports as 'files_gone'.  Nothing on disk is touched.  Skipped under DRY_RUN.

PROGRESS IS COUNTED IN ITS OWN UNIT, NEVER A PERCENTAGE FROM A PROXY.  Since ffmpeg 7.0 the progress 'out_time' is the lowest last-muxed timestamp across the output streams, so a copied forced subtitle track parks it at its last cue.  'orchestrator._progress_handler' reads 'frame=' against 'probe.total_frames', the video track's 'NUMBER_OF_FRAMES' or duration times frame rate;  the row carries 'frame', 'total_frames', 'fps' and 'eta_s', and the tile reads 'x / y frames'.  The repair copy reports 'copied_bytes' against 'total_bytes'.  A title a worker is running carries a live phase in '_progress' from 'Orchestrator._phase', and 'webui.annotate' shows it as 'display_stage' in place of the stored stage, which names the last step completed;  a copy's progress is the size of the growing file against the source.

THE TWO PATHS OUT OF ROUTED SHARE NOTHING BEFORE VERIFIED.  A passthrough title is staged, flag-repaired, tagged and checked at READY, because every one of those steps acts on the work file its one write produced.  An encode-bound title has no work file until the encoder has run, since a pre-encode copy would be a second write on the encode mount:  it goes from ROUTED to ENCODING, and what READY checks is checked inside VERIFIED, after the encoder time is spent.  The one check that would otherwise fall between the two, a Dolby Vision RPU with no container record, is made at routing from the PROBED probe, per section 18.

THE TAG BLOCK OF AN ENCODE IS WRITTEN ONCE, AFTER IT.  ffmpeg's Matroska demuxer renders a targeted tag into the global metadata dict as 'TARGETTYPE/NAME' and the muxer writes it back untargeted, so '-map_metadata 0' flattens a correct block into the defect section 12 describes, and any block written before the encode is undone by it.  'tags.carry_forward' reads the scraped tags from the encoded output and skips any name containing a slash, which is every flattened one.

ONE MKVPROPEDIT RUN FINISHES A FILE.  'tags.write_tags' carries the track flag edits of 'media.flag_edit_args', the tag block, the segment title and a trailing '--add-track-statistics-tags' in one invocation, since each statistics pass is a full read of the file.  It re-checks the byte-sum ratio afterwards and runs the statistics alone once more when it comes back zero, per section 12.

TWO ORDERINGS ARE LOAD BEARING.  IDENTIFICATION AND THE COMPARISON HAPPEN BEFORE ANY ENCODE, so a title that cannot be identified or that clearly loses costs no encoder time.  THE LANGUAGE POLICY IS APPLIED IN THE SAME PASS THAT WRITES THE FILE:  'media.stream_selection' maps only the kept-language audio and subtitle tracks, for the container conversion and for the encode alike, because a track the command does not map is never written.

'/media/import' is the only watched entry point.  A file must be size-stable across two polls AND untouched for 'mtime_quiet' seconds;  files ending in '.part' and files beginning with a dot are ignored.  A stable file whose extension is in 'probe.VIDEO_EXTENSIONS' ('.mkv .mp4 .m4v .avi .ts .m2ts .mov .wmv') becomes a title.

EVERY OTHER STABLE FILE IN 'import/' GOES TO QUARANTINE AT ONCE.  Nothing reads an '.nfo', an external subtitle or artwork, and a folder holding one is never empty, so 'prune_empty_folders' could not remove it once its title had left.  'orchestrator._quarantine_leftover' moves the file to 'complete/.quarantine' at its path relative to 'import/' ('paths.leftover_path') and prunes the folder.  The stability test is the video's own, because a file moved while its copy is still running breaks that copy;  a partial download left quiet under a name that is neither '.part' nor dotted is therefore quarantined as it stands.  Under DRY_RUN nothing moves.

'encode.job' IS THE ONE NON-VIDEO FILE THE PIPELINE READS, AND ITS VALUES LIVE ON THE ROW.  'orchestrator._override' parses a sidecar beside the source into the row's 'override' whenever one is there, at detection and again at routing and encoding, and returns the stored values when it is not, so the overrides hold across every hold, retry and force.  The file is left alone while its folder holds a video or a '.part', and is quarantined like any other file once it does not.  'reset_for_reimport' clears the stored values.  At the defaults of 30 and 15 a finished copy is detected 30 to 45 seconds after its last write;  a transfer paused longer produces a truncated file that fails ffprobe or the standards gate and holds.

'poll_interval' IS BELOW 'mtime_quiet', ENFORCED.  The size condition compares against a size recorded by a PREVIOUS poll, so the quiet window has to contain at least one poll.  'Settings.update' refuses a batch that would put the poll at or above the quiet window.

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

MOVIES
  display resolution at least 1920x800, computed width * SAR / height
  runtime at least 40 min

TELEVISION
  SD accepted, since no HD master exists for much of the library
  runtime at least 15 min
```

THE GATE IS THE MINIMUM STANDARDS RULE SET, AND THE FIGURES ABOVE ARE ITS DEFAULTS.  'rules.RULES' is the one list:  every Library Quality Report column carries a rule, each with a fixed method ('at least', 'at most', 'above', 'is', 'absent', 'present', or 'passes' for a rule read off the audit's check rows), a standard stored as a setting, and an ignore flag, 'ignore_<rule>', stored beside it.  An ignored rule is still measured and shown;  it neither highlights nor gates.  'standards.screen' is 'rules.evaluate' over 'standards.values' with only the gating rules, so the gate and the report share one implementation.  The display and runtime floors are per-kind settings, 'min_display_width', 'min_display_height' and 'min_runtime_min', 0 meaning no floor, rendered as a movie row and an episode row;  'letterbox_bars_px' and 'keep_langs' are global.  A rule with no documented standard ships ignored with an empty standard.

A RULE IS REPAIRABLE OR IT GATES, NEVER BOTH.  A repairable rule is section 27's repair set, what the passthrough path corrects;  it marks a library file red and never holds an arrival, because the pipeline fixes it on the way through.  Every other rule marks a library file yellow and holds an arrival at SCREENED, except the two that need the library:  'Episodes in file' reads the season folder, and 'Dolby Vision record' is held by section 18 instead.  A rule switched on from ignored gates like any other.  The letterbox rule reads cropdetect, which does not run at SCREENED, so it fires in the report only.

A FILE'S RESOLUTION CLASS IS THE HIGHEST WHOSE WIDTH OR HEIGHT IT REACHES.  'rules.resolution_class' against 'class_720_width' / 'class_720_height' (1100, 700), 'class_1080_*' (1600, 900) and 'class_2160_*' (3200, 1800), so a scope master classes by width and a 4:3 master by height.  It is the one SD predicate:  the bitrate floors, router gate 2 and the SDR stamp all read it.  The bitrate compared is gate 6's video-track figure weighted by 'codec_efficiency' into h264 terms;  the floors are unmeasured.  'File size', 10 GB, ships ignored, because section 14 makes it a guide.

THE HEIGHT FLOOR IS 800, NOT 1080, AND THE WIDTH FLOOR IS WHAT REJECTS SD.  A 2.40:1 scope master is 1920x800 and a 2.35:1 is 1920x818, so a 1080 floor rewards the file with bars.  The width floor of 1920 rejects 720p, NTSC and PAL DVD.

The 40 minute movie floor exists because a bonus featurette can qualify as a disc's main feature;  section 26 records the ARM setting that is the first line of defence.

THE EXTRAS CHECK IS A VOCABULARY IN TWO STRENGTHS, KEYED ON POSITION.  'standards.EXTRAS_WORDS' (sample, trailer, featurette, deleted scenes, behind the scenes, making of, gag reel, bloopers, outtakes) flag anywhere in the file name as whole tokens.  'EXTRAS_SEGMENT_WORDS' (proof, bonus, extra, extras, interview, short) are ordinary words, so they flag only as a trailing segment after the year or a hyphen, as the whole stem, or as the parent folder's name;  an episode's title portion after a strong marker is exempt, and one after a weak number is not.  The vocabulary is guessit's.

A HOLD MOVES THE FILE, AND SO DOES EVERY EXIT FROM HOLD.  'orchestrator._hold' is the one route into HELD, for gate failures and transient retries alike.  It moves the source under 'hold/' at its path relative to 'import/', so the folders the identity ladder reads travel with it, reserves the name through the same exclusive-create loop as quarantine, prunes the vacated 'import/' folders, and rewrites 'source_path'.  'orchestrator.release_from_hold' is the inverse:  Retry, Force, Identify and an expired backoff move the file back under 'import/' at the same relative path, prune the vacated 'hold/' folders and rewrite 'source_path' before the row returns to DETECTED, so the title re-runs from 'import/' and the watcher, which never scans 'hold/', finds the row already claiming the path;  Discard quarantines it.  'hold/' therefore holds exactly the titles awaiting a decision and is empty once every decision is made.  'paths.prune_source_folders' picks the root a departing source is under, 'import/' or 'hold/', so no move out of either leaves its folders behind.  Under DRY_RUN nothing moves.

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

FOUR STOP POINTS STAY OUT OF REACH, AND THAT IS PHYSICAL RATHER THAN POLICY.  An unreadable probe, a non-zero ffmpeg or mkvmerge in the remux, a non-zero encoder, and an I/O failure at publish each mean no output file exists.  Those land in FAILED, which force cannot apply to:  the decision endpoint refuses 'override' on a FAILED title and the UI offers Retry instead of Force.  Every HELD title is forceable except an identification hold, which section 11's Identify and Retry leaves:  the identify decision pins the identity and requeues the title without 'overridden', so every gate the title meets afterwards runs, the comparison included.

A held title's reasons are stored as a list on the row and rendered as a list in the detail dialog, with the one-line 'reason' as the joined summary.  Every gate a forced title bypassed is written into its stage history.  A clear LOSS and a failed verification are forceable alike;  nothing writes to a library and promotion stays manual.

The letterbox check is cheap-first:  only a 16:9 or 4:3 display aspect can hide baked in bars, so cropdetect runs on those candidates only.

## 8.  New versus incumbent comparison

Runs after identification and before any encode.  EVERY GATE IS EVALUATED AND THE VOTES ARE TALLIED.  The first difference does not decide.

THE INCUMBENT IS LOOKED FOR IN 'complete/' FIRST, THEN IN THE LIBRARY, AND EVERY ONE FOUND IS COMPARED.  A file in 'complete/' is the operator's next promotion and so the best known copy;  'incumbent.find' scans both roots through the same folder match and records which root and route matched, and '_compare' runs the gates against each in that order.  A loss to either quarantines;  an inconclusive verdict against either holds;  a win against every one proceeds, and a win against a 'complete/' file is recorded in the row's 'supersedes' so '_publish' retires that file to '.quarantine' before taking its name, per section 2.  The library's absence is one route line in the COMPARED detail, not a skipped comparison.

A SAME-IDENTITY ARRIVAL STILL IN THE PIPELINE HOLDS THE LATER ONE, WITH BOTH TABLES ON IT.  After the incumbent loop, 'Store.sibling_in_flight' looks for another row of the same identity, 'tmdb' for a movie, 'tvdb', season and an overlapping episode range for television, that is neither complete nor quarantined and is either lower in id, or higher in id and already past COMPARED.  The incumbent comparison has already run in full by then, so a sibling arrival that clearly loses to 'complete/' or the library quarantines like any other, an inconclusive verdict is collected, and a win over a 'complete/' file is in 'supersedes'.  Found, '_compare_sibling' runs the gates source against source, stores the table as 'sibling_comparison' (the Compare sibling button), and the title holds naming the sibling, its stage and the pair verdict beside whatever the incumbent loop collected.  THE PAIR VERDICT IS INFORMATIONAL:  a pair loss never quarantines;  the operator settles the pair.  Retry re-runs it once the sibling is in 'complete/', where the rule above applies, and every run regenerates both tables.  The lowest-id sibling is the one compared, so three arrivals settle pairwise in id order, each Retry one step down the chain.  The pair table lands on the later arrival only:  the earlier reached COMPARED before the later was past it and saw no sibling.  The two-sided test means that of a pair assessed at once exactly one proceeds whatever the interleaving;  the residual, both crossing COMPARED in the same instant, still lands on the PUBLISHED collision hold.  Edition is not part of the key.  A manual identity with no id has no key and is not checked.  Skipped, like the comparison, when the title is overridden.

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

GATE 1 IS ASYMMETRIC AND IT IS THE ONLY SHORT CIRCUIT.  An incoming file that LACKS HDR or Dolby Vision the incumbent carries is an immediate loss.  One that GAINS it casts an ordinary win vote.

Gate 7 counts subtitle tracks whose language is in 'keep_langs' and that carry the forced flag or a forced name under section 13, the translation of non-English dialogue for the audience the library serves.  The count is read from the arrival before its strip, so the language filter is what keeps a foreign forced track the strip will drop from winning a vote.

Gate 8 is a tiebreak rather than a vote.  Source pedigree is inferred from release naming, so it is consulted ONLY when no measurable gate voted, and flagged as a weak signal when it decides.

Gates 2, 3 and 6 need both sides to be measurable.  When one side is missing the gate casts no vote and the skip is recorded in the notes.  A deferred gate 2 casts no vote either.

THE COMPARISON CARRIES EVERY ATTRIBUTE THE PIPELINE MEASURES, NOT ONLY THE SEVEN IT GATES ON.  'compare.MEASURED' is the list and it is what the UI renders;  a row that differs with no gate against it is marked as such.  Gate 6's row is the weighted figure, 'weighted_video_bitrate', directly under the raw 'video_bitrate', which carries no gate;  both are computed by 'compare.attributes' from the profile's 'codec_efficiency', so every 'compare.measure' call passes it, 'output_probe' included.  The store and the API carry bits per second;  the Compare dialog reads both rows as whole kbps.

AN INCONCLUSIVE HOLD NAMES THE INCUMBENT, AND SAYS WHEN ITS TITLE DIFFERS, since a library numbered one behind the catalogue puts a different episode at the matched number.  'orchestrator._ambiguous_detail' puts the incumbent's file name on the hold reason, the COMPARED record and the log line, and says first when its segment title differs from the incoming title under the section 9 transform.

Cropdetect runs at COMPARED on both sides, on letterbox candidates only.  GATE 2 DEFERS TO GATE 3 WHENEVER EITHER SIDE CARRIES BAKED-IN BARS, because display pixel count counts black bars as picture;  gate 2 records a defer note.  THE DEFER CONDITION HAS NO AMBIGUOUS MIDDLE:  one setting, 'letterbox_bars_px', is the floor cropdetect reports a crop at and the limit the standards gate fails above, so 'letterbox_px' is only ever 0 or that figure and above;  'media.CROP_MIN_BARS_PX' and 'standards.LETTERBOX_MAX_BARS_PX' are its default on each side.

### Video bitrate, gate 6

COMPARATIVE HERE.  Gate 6 compares two files and sets no floor.  The one bitrate floor is section 7's per-class Minimum Standards rule, on the same weighted figure;  section 14's rule that size figures do not measure an encode is unchanged.

THE FIGURE IS THE VIDEO TRACK'S OWN BPS, ON BOTH SIDES.  'probe._video_bitrate' reads the 'BPS' or 'BPS-eng' stream tag first, falls back to NUMBER_OF_BYTES times 8 over the track's own DURATION, and finally to ffprobe's stream 'bit_rate', which Matroska frequently omits.  A side with none of the three is measured in 'compare.measure' from its video packet sizes, in the same pass that counts its frames, over the video duration or the container duration when the stream has none.  The fallback is the comparison's alone:  the section 7 floor and the report read the tags.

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

STARTING POINTS, NOT SETTLED VALUES, and a setting on the Comparison group.  The av1 figure derives from section 25's 25 to 30 percent applied to the hevc figure.  Anything unlisted is 1.0.  Without the weighting the gate would quarantine this pipeline's own HEVC output against its h264 source.

'bitrate_tolerance' is 0.25 against 'pixel_tolerance' at 0.05, both settings, and it is also unmeasured;  legitimate encodes of one title vary far more in bitrate than in pixel count.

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

XFS and Btrfs forbid only '/' and NUL, while NTFS and SMB forbid all nine, and the libraries are served over SMB;  that is why '?' is removed while '!' is kept.

EVERYTHING ELSE IS SAFE AND IS RETAINED:

```
(  )  [  ]  {  }  ,  .  '  -  !  &  #  %  $  ~  +  =  @  ^
and all accented and non-ASCII letters
```

Parentheses and square brackets are structural:  '(Year)' appears in every movie name and '[tvdbid-N]', '[tmdbid-N]', '[imdbid-ttN]' carry provider IDs.

REMOVING A COLON.  A colon is REMOVED.  There is exactly one form and it is not a per-title choice.  'Avengers: Endgame' is filed as 'Avengers Endgame', for movies and television alike;  the ' - ' form is non-conforming.  An em dash or en dash becomes ' - '.  A forward slash inside a title becomes '-'.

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

AN EDITION IS A DIFFERENT CUT, READ FROM THE ARRIVAL NAME AND CHECKED AGAINST THE FILE IT WOULD SIT BESIDE.  'titles.EDITIONS' is the cut vocabulary:  Director's Cut, Director's Definitive Cut, Final Cut, Assembly Cut, Alternative Cut, Extended, Theatrical, Unrated, Uncut, Uncensored, Special Edition, Fan Edit, Festival.  'titles.EDITION_NOISE' is the rest of guessit's list, Remastered, Restored, Criterion, IMAX, Collector, Limited, Deluxe, Ultimate:  transfer and packaging words that 'strip_edition' removes from a search name and that never become a label, because a release name is unreliable and a transfer word is not a cut.  'titles.edition_from_name' looks only after the last year in the name, or at the end of the stem when the name carries no year, so 'Alien 3 (1992) Assembly Cut' is an edition.  A cut phrase before the year is a label only when the reading with it removed is the one that resolved, per section 11, so 'The Extended Family (2010)' stays a title.  'provider.identify_movie' reads it from the file name, the parent folder and a repair copy's origin name, and the identity carries 'edition';  '_publish' builds the long form and the MOVIE tag block is unchanged.

A CLAIMED EDITION IS CORROBORATED BY RUNTIME.  When the matched folder holds no file of that edition, its plain file is the candidate and 'compare.same_cut' checks the pair:  frame counts within one, or video durations within 'edition_runtime_tolerance_s', a Comparison setting, mean one cut, so the label is dropped, recorded in the COMPARED detail, and the pair compared as plain.  A different runtime keeps the label and the folder counts as no incumbent.  With no incumbent anywhere the claim stands on the name alone, which is why the vocabulary is cut words only.  The tolerance is unmeasured.

### Television

```
Show Name (Year) [tvdbid-N] [tmdbid-N]/Season NN/Show Name - SNNENN - Episode Title.mkv

Standard episode        Show - S03E07 - Recluse.mkv
Multi-part episode      Show - S03E02 - Quarantine, Part 1.mkv
Two episodes, one file  Show - S05E01-E02 - Kidnapping.mkv
```

Multi-part episodes use ', Part 1' rather than the provider's marker.  Three marker forms occur and all three must be handled:  '(1)', '(Part 1)' and '(Part One)'.  The conversion applies to the Matroska EPISODE title and the segment Info title as well as the filename.  A title that is only a marker, 'Part 1', keeps its form, since no base is left to carry the suffix, and a range over such titles takes the first entry's title.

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

TMDb's search matches on any word, so EVERY CANDIDATE IS SCORED THE WAY SECTION 9 SAYS TO COMPARE.  'provider._resolve_by_search' takes the first 'TEXT_SEARCH_LIMIT' hits and fetches each record;  a candidate's names are its en-US title, its original title and its US and GB alternative titles.  Scoring is 'titles.to_filename' on the name against the searched name, then 'titles.match_key' on both sides, 'normalise_for_match' with a leading 'the' removed, then containment as whole words, then difflib.  A yearless name matching two records that differ only by a leading 'The' therefore holds as a tie.  Every hit must clear 'title_cutoff', the one setting the episode matcher and the search share, 0.82 by default.  A CANDIDATE WHOSE RELEASE YEAR IS MORE THAN A YEAR FROM THE NAME'S IS SKIPPED.

A WORD LIST DECIDES WHAT IS A WORD.  'app/data/words.txt' is the Moby word list, filtered to entries of lowercase letters, loaded by 'titles' into a set.  An abbreviation is a name word of letters only, two or more long, that the list does not carry.  The list's lowercase entries include a few abbreviations ('tng', 'tpm'), which count as words, and a proper noun or an accented word absent from it ('Tolkien', 'Amélie') counts as an abbreviation.

AN ABBREVIATION IS READ AS INITIALS.  In '_candidate_score' an abbreviation that spells the first letters of a run of the candidate's words is replaced by that run, and the higher of the two scores counts:  'LOTR The Return Of The King' scores 1.0 against 'Lord of the Rings: The Return of the King'.  '_name_score' on its own reads no initials.

A LEADING ABBREVIATION IS DROPPED WHEN THE NAME FINDS NOTHING COMPLETE.  '_search_readings' then searches each reading again with its leading run of abbreviations removed and its year kept, labelled 'abbreviation dropped', and names the dropped words in the IDENTIFIED detail.  That search alone scores the part of a name after each ':', ' - ', en dash or em dash as a name in its own right, and it counts only a record whose title or aliases spell every dropped word as the initials of a run of words:  'LOTR The Return Of The King' finds the 2003 film and never the 1980 film, and a proper noun the list lacks spells nothing, so every record that search finds is refused and the name holds.  The cutoff, the year check and the tie hold apply unchanged.

A KNOWN FIELD IS REMOVED WHEREVER IT SITS.  'titles.strip_leading_fields' removes from the front of a movie name a bracket group that is not a bare year, a site prefix that starts with 'www.' or is followed by ' - ', and a release token carrying a digit.  'titles.strip_edition_phrases' removes every 'EDITIONS' and 'EDITION_NOISE' phrase before the last year, and '_clean_movie_name' searches the result as a second reading, 'edition words removed', after the full-name readings, so the higher score wins and an equal score for one record keeps the full name.  A reading that is only an article is never searched, because an article scores as contained in nearly every title.

A MOVIE NAME WITH A YEAR THAT FINDS NOTHING COMPLETE IS SEARCHED AGAIN SHORTER.  After the abbreviation pass, '_search_readings' drops words from the end of each reading that carries a year, one more at a time while at least half remain, labelled 'trailing words dropped';  the first length that resolves complete wins and the dropped words are named in the IDENTIFIED detail.  This covers packaging words no vocabulary lists ('Diamond Edition', '25th Anniversary Edition', 'Open Matte').  A reading without a year is never shortened:  the year check is the only guard against a shorter title's namesake.  The show name path does not shorten.

A TIE AT THE TOP SCORE IS A HOLD, NOT A PICK.  '_resolve_from' on a name search collects every top-scored candidate that is complete;  two or more come back as an identity carrying 'tied', each outcome reading 'tied at 1.00 with tmdb N', and the ladder holds with both named under the disagreement rule below.  A year in the name settles it first;  an id rung takes the first complete record carrying the id.

A YEAR INSIDE A TITLE IS NOT THE RELEASE YEAR:  'Blade Runner 2049 (2017)'.  Take the LAST match, with a lookahead rather than a consumed delimiter, since in 'Blade.Runner.2049.2017.1080p' one dot serves both.

### The identity ladder

EVERY RUNG RUNS, AND A COMPLETE IDENTITY IS A VOTE.  'provider.movie_candidates' and 'provider.show_candidates' build the rungs and 'provider._identify_from' walks all of them.  A rung's identity votes only when it is complete;  one vote wins, and 'identified_from' names every rung that agreed.  Votes for different TMDb records are a disagreement:  the identity carries 'disagree', one entry per rung and record, and the orchestrator holds naming each, every record on the operator's list.  A tie inside one rung is votes for different records and holds the same way.  A title identified by its provider ids does not lose to a name rung:  when every complete identity from a rung that carried ids names one record, only those votes count.  An incomplete identity never votes and never blocks a vote from another rung;  it holds only when no rung produced a complete identity, on the first rung that produced one.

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

A RUNG SUPPLIES IDS AND A NAME;  TMDb SUPPLIES THE IDENTITY.  An id rung fetches the record by its TMDB id, or finds it through '/find' by an IMDb or tvdb id;  a name rung searches by name.  Every candidate goes through '_accept_movie_hit' or '_accept_show_hit':  ids from the record, the year check on a name search, and the record's title as the title.  A record that carries a different value for an id the rung read is skipped;  an id the record lacks is taken from the rung, with a note.  Two records on one id are ordered by the section 9 score.  Nothing from the disk enters the identity except the ids that led to it, because disk text as the title is a filename wearing a tag, which the audit cannot catch;  an id TMDb does not know falls to the next rung.  So every identification touches TMDb, rung 1 included, and a tag TITLE that differs from TMDb's title is rewritten to it.

AN INCOMPLETE IDENTITY HOLDS, IT DOES NOT PUBLISH.  A movie needs title, year, TMDB and IMDB;  a show needs show, year, TVDB and TMDB.  Neither acceptance rejects a record for lacking an id, because a lower-scored record carrying the id would then win;  the identity carries a 'missing' list and the orchestrator holds with the field named.  A complete hit displaces an incomplete one at the same score, never at a lower one.  'titles.movie_folder', 'movie_filename', 'show_folder' and 'episode_filename' raise 'TitleError' on a None, a manual identity's absent ids excepted per section 10.

A SHOW'S TVDB ID IS TMDb'S MAPPING, 'external_ids.tvdb_id'.  It fills the '[tvdbid-N]' folder component and the COLLECTION block's TVDB value, whose forms are fixed by sections 10 and 12.  A show reached by a name rung that TMDb maps to no tvdb id holds incomplete for the operator selection below.  A movie's IMDb id is the record's 'imdb_id'.

THE YEAR IS THE RECORD'S:  a movie's 'release_date', a show's 'first_air_date'.  A record with neither has no year and never takes the name's, so it is incomplete, never votes and never ties;  a tie whose records share one year says so in the hold reason.  TITLES ARE READ IN ENGLISH because every call asks for 'en-US';  a series with no English translation on TMDb carries its original-language titles.

The rung that produced an identity is recorded in the stage detail.

### Operator selection:  best match or manual entry

THE BACKSTOP FOR EVERY CASE THE RUNGS CANNOT SETTLE, AND THE ONLY WAY PAST AN IDENTIFICATION HOLD.  A held title whose reasons carry an IDENTIFIED entry, a provider failure included ('RetryLater' carries the stage it was raised at), shows 'Best match', 'Enter manually', one button, 'Identify and Retry', and Discard.  'webui.annotate' marks it 'identification_held' and not 'forceable';  the decision endpoint refuses 'override', 'retry' and 'keep' on it, and the list dialog's bulk Retry and Force act only on the other rows.

THE BEST MATCH IS BUILT WHEN THE HOLD IS WRITTEN, inside 'Client.fresh', by 'provider.hold_candidates', and stored in 'candidates_json' as 'guess' beside the rung and names searched.  Its seeds are every record the ladder scored plus the TMDb search hits on the searched readings, each fetched for its title, year and ids, uncapped, less any record that fails the initials test on the abbreviation reading that found it, and '_best_guess' applies the same test when it scores that reading.  One entry is the pipeline's resolved record when it is complete, otherwise the complete identity scoring highest against the searched readings within a year of the reading's year, preselected when it stands alone.  A disagreement or tie lists every complete record it named, none preselected.  A provider that cannot be reached leaves the list empty, never fails the hold.

MANUAL ENTRY TAKES THE WHOLE IDENTITY FROM THE OPERATOR.  A movie needs title and year, a show its name, year, season, episode and episode title;  the ids are optional.  The episode catalogue is not read for a manual show.

THE DECISION IS 'action: "identify"' ON THE DECISION ENDPOINT, with 'match', the chosen record's TMDB id, the id fields for the kind and 'year' for a best match, or 'name' and the manual fields;  a manual decision missing a required field answers 400.  The choice is stored as 'pinned_json', the history records it, and the row requeues to DETECTED;  'overridden' is not written, so a later hold is an ordinary forceable hold.  A top rung 'operator' fires on a pinned row:  the record is fetched by 'match', the ids come from the selections, an operator-entered id that differs from TMDb's is kept and noted in the IDENTIFIED detail, and no year check applies.  A pinned row with no 'match' is the manual identity as entered, 'identified_from' 'manual'.

THE EPISODE CATALOGUE IS ONE '/tv/<id>/season/<n>' CALL PER SEASON THE SERIES RECORD LISTS, SEASON 0 INCLUDED.  A special TMDb does not list falls back to source numbering, with the warning.

### Finding the incumbent, in complete/ and in the library

A MOVIE INCUMBENT IS THE SAME CUT, OR THE PLAIN FILE A CLAIMED EDITION IS CHECKED AGAINST.  'incumbent._movie_file' picks the file inside a matched folder by the identity's edition;  an edition with no matching file gets the folder's plain file flagged as the other cut, and section 10's runtime check decides whether the pair is compared.  A plain arrival against a folder holding only editions returns no incumbent with the reason in the COMPARED detail:  only a claimed label is the unreliable input.

THE LOOKUP KEYS ON THE PROVIDER ID, NOT ON THE TITLE.  Section 10 puts '[tmdbid-N]', '[imdbid-ttN]' and '[tvdbid-N]' into every library folder name, so an ID match is exact and survives any drift between a stored folder name and the current transform.  When both sides carry a TMDB id, that id alone decides;  otherwise any id both sides carry decides.  The transformed-name prefix match, 'Title (Year)' or 'Show (Year)', is the fallback, never takes a folder whose ids conflict, since two titles can share a name, and the route that matched is recorded in the stage detail.

AN EPISODE INCUMBENT IS MATCHED ON ITS PARSED CODE, NEVER ON A SUBSTRING, since 'S01E10' sits inside 'S01E100'.  'incumbent._episode_file' reads each file's code with 'episodes.parse_filename', skipping a weak number, and takes the file whose range equals the arrival's, otherwise the first whose range overlaps it, so a range file is the incumbent of either of its episodes.

A MISS AND A GENUINELY NEW TITLE MUST NOT LOG THE SAME SENTENCE.  The COMPARED detail separates the outcomes per root, 'complete' and 'library':  not mounted, a folder count scanned with nothing matched, a match by provider ID, and a match by folder name.

### Cover art

THE POSTER IS THE RECORD'S 'poster_path' UNDER 'https://image.tmdb.org/t/p/w342'.  A dashboard tile renders about 165 px wide, which 342 px covers on a 2x display, and the original is megabytes per tile.  'provider.poster' reads it from the same record call the identification made, a cache hit.

TWO TRAPS IN SERVING IT, BOTH IN 'webui'.  'ProviderClient.fetch' CANNOT CARRY IMAGE BYTES, since it ends in 'response.read().decode("utf-8", "replace")';  posters use 'webui.fetch_poster_bytes'.  THE POSTER FETCH MUST NOT SHARE THE PROVIDER THROTTLE:  'fetch' calls '_wait' against one shared timestamp, and posters come from an image CDN.

Posters are cached under 'config/cache/posters' keyed by a hash of the URL and served from '/api/poster/<hash>' with a long cache header.  THE URL IS THE HASH, NOT THE TITLE ID:  'immutable' is only honest on a URL whose content can never change, and a row id is not that after a store wipe.  The row carries it as 'poster' beside 'poster_url'.

### Caching

Lookups are cached on disk under 'config/cache'.  EVERY HTTP 200 IS CACHED WITHOUT EXPIRY, AND AN EMPTY SEARCH RESULT IS A 200, so a title held for "could not be resolved" would hold again identically.  A hold therefore never rests on a cached answer:  a title that does not resolve is identified once more inside 'Client.fresh', a thread-local context the orchestrator enters around 'provider.identify', before it holds, and the best match is built inside it too.  Retry on any other hold runs its identification the same way, and counts as the fresh pass.  A fresh answer replaces the cached one;  'Client._cache_put' leaves the file alone when the answer is identical to it.  INTERNET ACCESS IS REQUIRED:  a provider that cannot be reached raises ProviderError, treated as transient, retried five times over roughly 62 minutes with exponential backoff, then held with the reason written.

THE EPISODE CATALOGUE IS READ AGAIN BEFORE NUMBERING DECIDES.  A cached season never gains an episode and never loses a placeholder title.  When no title matches, 'Provider._refreshed_catalogue' fetches the series record inside 'Client.fresh', then every season whose episode count differs from the cached catalogue's and the season the file names, and the match runs once more on the result.  Skipped when the identification is already a fresh pass.

### Episode order

TMDb'S SEASON ORDER, AUTOMATICALLY, FOR EVERY SHOW.  No per-show decision and no held gate.  Accepted risk:  a show whose disk content is in another order is numbered as TMDb numbers it.

### Matching

MATCH EPISODES BY TITLE, NEVER BY THE NUMBERING IN SOURCE FILENAMES, since release groups renumber when they collapse a two-part episode into one file.  Match normalised titles against the provider list, then derive SNNENN from the match.

THE TITLE IS WHATEVER FOLLOWS THE EPISODE MARKER.  'episodes.title_from_filename' reads 'Show - SxxEyy - Title' first;  otherwise the text after the episode marker with leading separators stripped, and the bare stem only when no marker is found.

Fuzzy fallback at a difflib cutoff of 0.82, because release filenames carry typos.  Fall back to source numbering only when exact and fuzzy both fail, and log every fallback.  WHEN NUMBERING DECIDES, THE TITLE IS STILL THE CATALOGUE'S:  'provider.identify' takes the catalogue entry for the parsed number, using the filename text only when there is none and holding instead when the number is weak;  'match_method' stays 'fallback-numbering' and the score 0.0.

THE RELEASE TAG IS STRIPPED BEFORE THE TITLE IS MATCHED.  'titles.strip_release_tag' removes a trailing '(…)' or '[…]' group whose contents carry a release token or a release group name, repeatedly;  'Storm Front (2)' is untouched.  'titles.strip_release_group' removes a '-GROUP' suffix.  Both run inside 'title_from_filename'.  'PART_MARKERS' recognise the bare forms 'Part 2', 'Part Two', ', Part 2' and '- Part 2' at the end, 'part' or 'pt' with no letter or digit directly before it so 'Counterpart 2' is a title and 'Darkness_Rising_Part_3' is part 3, and '_index' maps '(base, part)' so a marked probe lands on its own part.  The segment title is a second probe:  'match_episode' takes 'extra' and 'provider.identify' passes it.

THE RUNGS, AS 'episodes._match_episode' RUNS THEM, every comparison on 'titles.match_key' of both sides, so a leading 'the' on either side is ignored.  The exact rungs run three times, on the probe, on the probe cut at its first release token by 'titles.cut_release_fields', the name cleaner's rule, and on the probe with release tokens removed, each with its part marker read again, because a release name carries the marker inside the junk and an unlisted token or group left after it hides the marker from the token-stripped probe.  Containment reads the base and part number from the cut probe when it carries a marker, otherwise from the token-stripped probe.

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

A PROBE CARRYING A PART NUMBER THE CATALOGUE LACKS NEVER LANDS ON THE FIRST PART:  it skips rung 3, containment's base fallback and difflib, and falls to numbering.  The file name is tried first, then the segment title, then the file name's title with the show's name, and a leading 'The', removed from its front ('The Family Guy 100th Episode Special' probes as '100th Episode Special');  a miss on all three falls to source numbering with the catalogue title.  'provider.identify' passes the resolved show to 'match_episode' as 'show'.

CONTAINMENT IS WEAK EVIDENCE.  A catalogue title that only starts the probe is taken at 'episodes.CONTAINED_MIN_SHARE' of the probe's words, 0.5 and unmeasured, or when its entry is the file's own parsed number, which 'match_episode' reads through 'parse_path';  otherwise the probe falls to difflib and then numbering.  A refused hit still wins when the catalogue entry at the file's own number shares no title word with the file's title, since a number fallback onto an unrelated title is the less likely reading ('S01E02 - Emissary Extended Special Edition Cut' is Emissary, 'The.Maquis.2' stays on its own number).

READINGS ARE TRIED FROM THE MOST LIKELY TO THE LEAST LIKELY, AND THE FIRST THAT RESOLVES WINS.  The rung order, the probe order and the number forms below all follow it.

THE RELEASE VOCABULARY IS FILEBOT'S DATA, VENDORED.  'app/data/release-groups.txt' and 'app/data/media-sources.txt' are byte-for-byte copies from 'github.com/filebot/data', CC0-1.0, commit and date in 'app/data/SOURCES', never fetched at runtime.  'titles' loads them once at import;  the WEB-DL row's variable-width look-behind is replaced by 'titles.WEB_DL_FIXED', and a row that fails to compile is logged and skipped.  'RELEASE_TOKENS' is the hand list joined with the source patterns;  'RELEASE_GROUPS' is consulted only by position, a '-GROUP' suffix or a token inside a trailing bracket group, because the corpus holds ordinary words ('JOY', 'WAR', 'LIFE').  'extended', 'uncut' and 'remastered' belong to section 10's edition vocabulary instead.

EPISODE FORMS, FROM GUESSIT'S GRAMMAR.  Range separators '~', 'to' and 'and' join '-', '+' and '&'.  'MAX_RANGE_SPAN' is 3, so 'E01-E99' cannot claim a season.  'Part 3 of 6' and '3 of 6' parse as episode 3 when the parent folder is 'Season NN' ('episodes.season_from_folder', 'parse_path'), as does a leading bare number ('Season 02/07 - Title.mkv');  a three-digit one is weak, below.

A BARE THREE- OR FOUR-DIGIT NUMBER IS SEASON AND EPISODE, 'SEE' OR 'SSEE', AND IS READ ONLY WHEN THE NAME CARRIES NO STRONG MARKER ('SxxEyy', 'NxNN', 'Season N Episode N').  The last two digits are the episode and the rest the season.  Two forms, the leading one first and the free one last, after the season-folder forms above, so 'Season 02/07 - Room 101.mkv' is S02E07:

- LEADING:  the number starts the stem and its leading digits equal the 'Season NN' folder, so 'Season 05/504 - Title.mkv' is S05E04 and 'Season 10/1003 - Title.mkv' is S10E03.
- FREE:  the number is bounded by any separator, space, '.', '_' or '-' ('Family.Guy.319.Title', 'Family Guy - 319 - Title').  A candidate is skipped when it starts the stem ('101 Dalmatians'), sits at or after the first 'titles.RELEASE_TOKENS' match, follows a lone 'h' or 'x' ('H.264'), gives season or episode 0 ('The 4400'), or is 19xx or 20xx without ' - ' on both sides ('Blade.Runner.2049.2017', 'Orwell - 1984');  a year anywhere after a candidate that is not a whole ' - ' segment rules out the whole name ('Fahrenheit.451.2018', 'Room 237 (2012)') unless a whole-segment candidate is present, so 'Show - 105 - Summer of 1969' and 'Room 104 - 105 - Summer of 1969' are S01E05.  Of the candidates left, a whole ' - ' segment wins, otherwise the first ('Family Guy - 712 - 420' is S07E12).

A WEAK NUMBER IS MARKED AND ITS POSITION TRAVELS WITH IT.  Both forms, and the three-digit results of the leading bare-number rule, carry 'weak' with the number's 'start' and 'end';  'title_from_filename' takes the title from after it, and 'provider._clean_show_name' cuts the show name before it.  A leading-form name has no show name of its own, so its show comes from an ids folder above 'Season NN', rung 2 of the show ladder;  '_clean_show_name' never reads a 'Season NN' parent as a show name, so without that folder the title holds.

A WEAK NUMBER FALLS BACK ONLY ONTO A LISTED ENTRY.  When no title matches and the catalogue lacks the number, 'identify' returns 'unlisted' and the title holds at IDENTIFIED with the show and the SxxEyy in the reason;  manual entry is its exit, since Identify and Retry on the best match meets the same miss.  A strong-marker name keeps the fallback onto an unlisted number with the file-name title.

THE OPENSUBTITLES HASH IS RECORDED, NOT LOOKED UP.  'probe.opensubtitles_hash' is the 64-bit sum of the first and last 64 KiB plus the size, on the container summary as 'oshash'.

A title carrying no part marker that matches a marked pair resolves to the FIRST episode of the pair.  Ranges appear as 'e17-18', 'e01-2', 'e16-18', 'e44+45', 'E01E02' and 'e15&16'.  A BARE SECOND NUMBER IS A RANGE END ONLY WHEN IT SITS AGAINST ITS SEPARATOR, since a numeric title after ' - ' otherwise reads as a range end;  'episodes.RANGE_PATTERNS' takes a second number without its own 'e' only with no whitespace on either side.

A RANGE COMES FROM THE SOURCE NAME AND IS ANCHORED ON THE MATCHED ENTRY.  'episodes.episode_range' reads the span from the name, applies it from the episode the title match settled on, and publishes the range only when the catalogue lists every episode in it;  a missing number publishes the first episode alone with a warning.  The title is the shared base when every entry in the range carries one ('Emissary (1)' and 'Emissary (2)' give 'Emissary'), and the first entry's title otherwise, with a note on the IDENTIFIED record;  the servers read the code, not the text.  A RANGE OVER ENTRIES WITH DIFFERING TITLES IS CORROBORATED BY RUNTIME, because a release counting one catalogue episode twice names it as a range:  when TMDb gives every entry a 'runtime' and the file's video duration is known, a duration closer to the first entry's runtime than to the range's sum publishes the first episode alone, with the dropped range noted on the IDENTIFIED record.  The identity carries 'episode_last', the row stores it, 'episode_filename' takes it as 'last', and the EPISODE PART_NUMBER stays the first episode.  A file named as a single episode is extended only by a trailing 'Parts N-M', with '-', '&', 'and' or 'to' between and N and M as digits or one to six, read ahead of the first release token and within 'MAX_RANGE_SPAN' ('621 - Returning Japanese - Parts 1-2' is S06E21-E22);  a singular 'Part N' stays a part marker, a name carrying a range code is never extended by it, and the span is ignored when the matched entry's own title carries it, since the catalogue then lists the file as one episode.  'episodes.last_episode' applies that rule for 'episode_range', the audit's naming check and its two-episode listing alike, the audit reading the tag title it stores in 'measured'.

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

Every value lands inside ONE untargeted Tag whose Simple names carry the level as a slash path:  'COLLECTION/TITLE', 'SEASON/PART_NUMBER', 'EPISODE/TITLE', or 'MOVIE/TITLE' on a film.  Jellyfin does not read that as a hierarchy, and a grep for COLLECTION passes and an XML parse succeeds.  THE ONLY RELIABLE TEST IS STRUCTURAL:

- assert all expected TargetType names appear on their own Tag elements
- assert no Simple Name anywhere contains a slash

The data in a flattened block is normally correct, so the repair is structural, not a re-derivation.

### HDR declarations

A Matroska file declares its HDR metadata twice:  the bitstream carries mastering display colour volume (ST 2086) and content light level (MaxCLL, MaxFALL) as SEI messages, ffprobe's frame side data;  the container carries the same figures in the track's Colour and MasteringMetadata elements, ffprobe's stream side data.  A player, and every tool that reads only '-show_streams', sees the container, and ffmpeg's own x265 output from a source with no side data produces full SEI and an empty container.

THE PROBE READS BOTH SURFACES.  'probe.probe' keeps the container's figures from the stream side data, and for any stream '_is_hdr' accepts it runs a second, narrow ffprobe over the first twelve frames for the SEI.  'hdr_declaration_gap' names every declaration the bitstream carries that the container lacks or states differently.  The bitstream is authoritative:  a container that disagrees with its own SEI is repaired to match, and the change is recorded in the stage history.

A ZERO CONTENT LIGHT PAIR IS WRITTEN LIKE ANY OTHER, AND READ BACK THROUGH MKVMERGE.  libavformat surfaces a Matroska content light element only when both values are non-zero, so a 0/0 pair is invisible to ffprobe while 'mkvmerge -J' reports it as 'max_content_light' and 'max_frame_light'.  For an HDR stream on which ffprobe reports no content light, 'probe.probe' reads those two properties from 'mkvmerge -J', and a present element is a declaration whatever its numbers.

THE REPAIR IS A HEADER EDIT ON THE REMUX PATH.  'media.repair_hdr_declaration' runs beside 'fix_flags_and_language', through mkvpropedit, and writes the ST 2086 chromaticities and luminances and the two light levels from the bitstream figures.  mkvpropedit takes floats and spells the properties 'color-', not 'colour-';  A file with no mastering metadata on either surface is left alone;  HLG is legitimate without it.  The DOVI configuration record is out of reach for a header edit, so an RPU in the bitstream with no container record is held, never repaired.

NEITHER REMUX PATH LOSES THE DECLARATION AND NEITHER CREATES ONE.  mkvmerge ('strip_foreign') and 'ffmpeg -c copy' (the container conversion) both preserve the Colour element and leave an absent one absent.  The passthrough path is therefore the only place the repair is needed;  an encode heals the container by itself, because ffmpeg's HEVC decoder exports the SEI as side data and the muxer writes the container element from it.

THE GATE FAILS ON LOSS, NEVER ON ABSENCE.  'tags.check_hdr' runs inside 'readiness', at READY on the passthrough path and at VERIFIED on both, with the PROBED probe as its baseline.  A declaration the source carried on either surface that the output's container lacks is a hold, and so is a colour tag that changed.  A declaration the output gained is fine.

### Statistics

Every file carries per-track BPS, DURATION, NUMBER_OF_FRAMES and NUMBER_OF_BYTES, written with '--add-track-statistics-tags' and READ BACK by comparison gate 6.

USE '--tags global:' AND NEVER '--tags all:', which replaces every tag and destroys per-track statistics.  The global: form replaces only untargeted tags, BUT NOT UNIVERSALLY:  some files store statistics as global tags and those ARE destroyed.  ALWAYS re-check the byte-sum ratio after writing global tags and re-run '--add-track-statistics-tags' where it comes back zero;  'tags.write_tags' does this after its one invocation and returns the ratio.  A trailing '--add-track-statistics-tags' is REQUIRED after any container conversion, after mkvpropedit-only edits, and after an encode.

## 13.  Tracks:  flags and language policy

### Flags

Audio tracks:  EXACTLY ONE default, and it must be the primary track rather than a commentary.  Assert the count is exactly one rather than merely testing that some default exists.  No default lets the player choose arbitrarily;  more than one is the common scene-release failure.

Subtitle tracks:  no default on a non-forced track, in any language.  Among forced tracks EXACTLY ONE default when any exists, the first in track order, and none otherwise;  a player's initial pick reads the default flag, so a forced track left without it plays nowhere until selected by hand.  A track is forced when it carries the forced_track property, or when it is in 'keep_langs' and its name holds 'forced' as a whole word with no negation directly before it ('Non-Forced', 'Not Forced', 'Unforced' are not forced);  'probe.named_forced' and 'probe.forced_subtitle' are the one test.  A named track is a forced translation track that shipped without its flag, and 'media.fix_flags_and_language' sets 'flag-forced=1' on it.  THE FORCED FLAG IS ONLY EVER SET, NEVER CLEARED:  nothing writes 'flag-forced=0', and a flagged track keeps the flag whatever its name.  'tags.check_subtitles' reads the name on the PROBED baseline and only the flag on the output, so a named track left unflagged or a flagged track that lost its flag holds;  'tags.check_tracks' fails a kept-language track named forced without the flag.

### Language

English only.  Non-English audio and subtitle tracks are dropped at ingest.

```
keep_langs = eng en und
```

THE LIST IS ONE SETTING WITH FIVE READERS.  'probe.probe' counts foreign tracks with it, 'standards.screen' requires an audio track in it, 'media.strip_foreign' and 'media.stream_selection' drop what is not in it, and 'tags.readiness' fails a track outside it;  each takes 'keep_langs' as a parameter and the orchestrator and the auditor pass the same value.  Its default is 'probe.KEEP_LANGS', the one definition.

THE TWO DROPS READ THE LANGUAGE FROM DIFFERENT TOOLS.  'strip_foreign' reads mkvmerge's track language on a Matroska file;  'stream_selection' reads ffprobe's stream tag, the one the probe counted, for a conversion and for an encode.  A converted file is read once more by 'strip_foreign', a header read that writes only when the two disagree.

VIDEO TRACK LANGUAGE IS 'eng', not 'und'.  The one exception is cover art:  a V_MJPEG track is a poster, not video, and stays 'und'.

'und' is kept and always will be, because an untagged track must never be assumed foreign.

THE PURPOSE IS CONVENIENCE, NOT DISK SPACE.  Do not report bytes saved;  report track outcomes:  foreign tracks gone, exactly one default audio, no subtitle default, nothing truncated.

TRAP:  an untagged foreign track survives, because untagged maps to 'und' and 'und' is kept.

TRAP:  the policy covers audio and subtitles equally.  'media.strip_foreign' and 'media.stream_selection' each key on track type and language, so both are treated identically by construction.

A LANGUAGE STRIP CAN MAKE A FILE LARGER.  ffmpeg '-c copy' writes zlib-compressed PGS subtitles back uncompressed.  A file that grew is NOT a failed remux and is not a finding.

## 14.  Encoding and the encoder router

### The router

Evaluated in order, first match wins.  'encode.select' is a pure function of the probed attributes.

```
1  codec in 'passthrough_codecs'        PASSTHROUGH
2  the source is SD                     PASSTHROUGH
3  Dolby Vision RPU present             libx265    on any setting
4  output_codec av1 and grainy          libsvtav1  CPU
5  output_codec av1                     av1_qsv    GPU
6  grainy                               libx265 aq-mode=4 -tune grain, or hevc_qsv per hevc_devices
7  otherwise                            libx265 aq-mode=3, or hevc_qsv per hevc_devices
```

GATES 6 AND 7 NAME POOLS, NOT ONE ENCODER.  'hevc_devices', per kind, is 'cpu', 'gpu' or 'both';  the decision carries the eligible pools and an encoder per pool, libx265 on the CPU and hevc_qsv on the GPU, and the pool thread that claims the title binds the encoder in '_encode' before ENCODING, rewriting the row's decision and encoder.  The router is a pure function of the title and a free slot is known only in the pick loop, which is why the split between the two pools is made at the claim rather than at routing.  A 'both' title is counted in both pools' queue depth.  Dolby Vision lists the CPU alone.  'gpu' or 'both' without the HEVC encode profile on the render node falls to 'cpu' with a router note, the shape of gate 5's fallback.

GATE ORDER IS LOAD BEARING AND BREAKS SILENTLY IF DISTURBED.  A misrouted title produces a valid file with the wrong tradeoff, so after touching this function exercise one title per gate and read the resolved gate back from '/api/titles/<id>', corroborated against the output file's codec.

Gate 1:  'passthrough_codecs' is an Encoding setting, 'hevc' and 'av1' by default;  an already-AV1 file is never transcoded back to HEVC.

Gate 2:  an SD source has little to gain and a generation of quality to lose.  SD is section 7's resolution class below 720p, 'encode.is_sd' over 'rules.resolution_class', from display width and height computed with SAR;  the class boundaries travel in the decision's 'params'.  'encode_sd' re-enables it per kind;  for movies it is reachable only once the standards floor admits an SD source.

Gate 3:  AV1 Dolby Vision is profile 10 and effectively nothing plays it, so DV titles always take the x265 path and the x265 path can never be retired.  GATE 3 IS UNREACHABLE FOR REAL MATERIAL:  every Dolby Vision profile is HEVC or AV1, so gate 1 is what protects the RPU;  'build_command' refuses any encoder but libx265 for a DV title regardless.

PASSTHROUGH MEANS NO VIDEO RE-ENCODE, NOT NO PROCESSING.  A passthrough title is still remuxed to Matroska, language stripped, flag corrected, tagged and given statistics.

### x265 parameters

The clean path is settled on a calibration batch;  the grain path is unmeasured with the tune applied.  THE DEFAULTS ARE NOT RETUNED IN CODE.  Every figure below is a per-kind setting on the Encoding group ('x265_preset', 'x265_crf', 'x265_aq_mode', 'x265_aq_mode_film', 'x265_tune_film', 'x265_psy_rd', 'x265_psy_rdoq', 'x265_deblock', 'x265_pix_fmt', and 'x265_extra_params' appended verbatim), so a deviation is made on the settings page and carried in every routed title's decision.  The registry's defaults are the constants in 'encode.py'.

```
libx265, preset slow, crf 18, pix_fmt yuv420p10le
-x265-params <aq>:psy-rd=2.0:psy-rdoq=1.0:deblock=-1,-1
aq = aq-mode=4 on film sources, with -tune grain ahead of the params, aq-mode=3 otherwise
```

HDR SIGNALLING TRAVELS INSIDE THE PARAMS STRING TOO.  For an HDR source 'x265_hdr_params' appends 'colorprim', 'transfer', 'colormatrix', 'range=limited', 'hdr10=1', 'master-display' from the ST 2086 figures and 'max-cll' from the light levels, bitstream figures first.  The libx265 wrapper carries all of that through on its own;  the params guard against a wrapper that stops doing so.  'hdr10-opt' is NOT passed:  it changes chroma QP offsets and is a tuning decision.

DOLBY VISION THROUGH AN ENCODE IS THREE PARAMETERS.  '-dolbyvision auto', the default, silently drops the RPU;  '-dolbyvision 1' without VBV fails with "Dolby Vision requires VBV settings to enable HRD";  with 'vbv-maxrate' and 'vbv-bufsize' it carries the RPU intact.  So 'build_command' passes '-dolbyvision 1' and 'x265_dv_vbv_kbps', default 'X265_DV_VBV_KBPS', for both VBV figures, and the build gate asserts the wrapper has the option.

KNOWN ISSUE:  'x265_dv_vbv_kbps' IS AN UNMEASURED RATE CAP, THE ONLY CAP IN THE PIPELINE.  Default 40000, an expectation of sitting above a 1080p CRF 18 slow encode's peaks;  where it binds, x265 raises QP in the highest-complexity scenes.  x265 also derives the HEVC tier from the VBV maxrate, and 40000 kbps exceeds Main tier's 20000 at Level 4.1, so every DV encode signals High tier, which some hardware decoders do not accept.

THE THREADING FIGURE IS NOT PART OF THAT TUNING.  'pools=' is appended to '-x265-params', and 'lp=' to '-svtav1-params', from 'encode_threads' divided by 'cpu_slots', autodetected from the cgroup quota when the setting is 0.

USE tune=grain ON FILM SOURCES.  x265 reads film grain as detail worth preserving and pays for it frame by frame, so plain 'aq-mode=3' on a grain-heavy source spends far more bits than on a clean one at the same CRF.  JUDGING FROM RELEASE YEAR IS NOT RELIABLE;  check the source.

THE TUNE IS AN FFMPEG OPTION, NEVER A PARAMS ENTRY.  x265's parameter parser has no 'tune' key, so libx265 rejects 'tune=' inside '-x265-params' as an unknown option and encodes without it.  'build_command' passes 'x265_tune_film' as '-tune', and 'none' passes nothing.  The tune sets its values first and every entry in the params string overrides it.

TEN GIGABYTES IS A GUIDE, NOT A LIMIT:  a prompt to check whether the grain tune was missed.  Raising CRF to pull a file under the number is the WRONG move;  the size is a preference, the quality target is not.

### hevc_qsv parameters

```
hevc_qsv    -profile:v main10 -preset veryslow -global_quality 22, p010le via hwupload
```

'hevc_qsv_preset' and 'hevc_qsv_global_quality' are per-kind settings on the Encoding group, separate from the av1_qsv pair because the two encoders' quality scales differ.  'global_quality' IS NOT CRF:  the QSV wrapper takes it as an ICQ target where the driver supports one and a plain QP otherwise.  The default of 22 is settled for a clean 1080p source and unmeasured for a grainy or an HDR source.  Colour goes through the ffmpeg flags as on the AV1 QSV path, since a QSV encoder takes no params string.

### AV1 parameters

STARTING POINTS, NOT SETTLED VALUES.  The calibration batch has not been scored.

```
av1_qsv     -preset veryslow -global_quality 26, p010le via hwupload
libsvtav1   -preset 4 -crf 24 -pix_fmt yuv420p10le -svtav1-params tune=0:film-grain=8
```

'tune=0' is the subjective mode; the default 'tune=1' targets PSNR and is wrong here.  'film-grain' is the AV1 answer to 'tune=grain':  grain is synthesised at decode.  Its 'film-grain-denoise' companion is a calibration variable.

BEFORE FLIPPING THE AV1 DEFAULT, run a calibration batch and score against the SOURCE, not the x265 table, since the reference films are already HEVC.  Score with the 'ssim' filter;  the question is size at equal SSIM.

### Automatic grain detection

The grain signal cannot come from a hand-written sidecar, because in an automatic chain nobody writes one.  Measured instead:  a 20 second sample from the middle of the file, encoded twice at a fixed CRF, once clean and once through a light 'hqdn3d' denoise;  a grainy source shows a large size delta, and the ratio is logged.  'grain_threshold' tunes it, per kind;  the sample length, position and the probe's own CRF and preset are settings on the Probes group.

THE PROBE RUNS AT ROUTING, ON THE SOURCE, ONE AT A TIME.  Its scratch directory is 'encode/.probe/<title_id>', removed afterwards and swept at startup as ownerless.  Probes are serialised on a semaphore of one.  A sidecar 'film=' skips it, as does DRY_RUN.  When the grain probe and the field probe both run, 'media.sample_probes' decodes the sample once and splits it three ways, the two sample encodes and 'idet';  either alone runs as its own command.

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

It runs in '_route' under the grain probe's semaphore, for non-passthrough decisions only.  'ffprobe' 'field_order' is recorded and not consulted, because DVD headers routinely say 'progressive' over telecined content.  The decision carries 'fields', rebuilt at ENCODING.  A sidecar 'fields=' wins.

THE THREE CHAINS, AHEAD OF THE CROP AND AHEAD OF THE QSV UPLOAD:

```
telecine     fieldmatch,yadif=deint=interlaced,decimate    23.976 out of 29.97, one frame in five removed
interlaced   bwdif=mode=send_frame                         frame count kept
progressive  nothing
```

Fields are matched on the full stored frame, so the field filter precedes any crop;  on the QSV path the software filters run before 'format=p010le,hwupload'.

VERIFICATION KNOWS ABOUT THE FIFTH FRAME.  For a 'telecine' decision the expected packet count is four fifths of the source within one percent, noted 'telecine removed n of m frames', and 'total_frames' is scaled the same way.

ACCEPTED LIMITATION:  a mixed episode classifies on one 20 s sample, so a film-and-video show sampled on a video-only stretch classifies interlaced.  The x265 parameters are unmeasured at SD, and 'encode_sd' defaults to off.

### Traps in the command shapes

MAPPING.  Explicit maps, never '-map 0', which hands a V_MJPEG cover-art track to the video encoder.  The command maps the probed video stream by its index, then each kept-language audio and subtitle stream by its index from 'media.stream_selection', then '-map 0:t? -map_chapters 0'.  The encoder reads the source container directly, so a subtitle is copied from a Matroska source and takes section 15's per-stream codec from any other, and an AVI input carries '-fflags +genpts'.  The AVI path is unmeasured.

THE SDR STAMP IS A VALUE, NOT A FLAG.  An untagged SDR source is stamped smpte170m only when it is SD;  an untagged HD source is stamped bt709, because a 601 matrix on a 1080p master shifts every saturated colour.  SD is 'encode.is_sd', the predicate router gate 2 uses.

COLOUR FLAGS, AND THE FIX THAT MUST NOT BE GENERALISED.  On the x265 path, ffmpeg's '-color_primaries', '-color_trc' and '-colorspace' suppress what '-x265-params' sets, so they are NOT passed there;  colour goes inside '-x265-params', with '-color_range tv' alongside.  hevc_qsv, av1_qsv and libsvtav1 accept no colour properties through a params string, so on those three paths the three flags are the only mechanism.

DO NOT APPLY SDR COLOUR ASSUMPTIONS TO HDR MATERIAL.  The smpte170m stamping is WRONG for anything bt2020.

THE QSV PATH NEVER REBUILDS ITS FILTER GRAPH.  ffmpeg rebuilds the graph when a decoded frame's size, pixel format, aspect, colour space or range changes, and a rebuilt graph cannot follow 'hwupload':  its output side takes software formats only.  So both QSV commands carry '-reinit_filter 0' ahead of '-i', and every later frame goes through the graph built for the first.  A colour change is harmless, because the output's colour flags are stamped from the probe;  a size, pixel-format or aspect change is unhandled, its outcome untested.  The software encoders keep the rebuild.

## 15.  Container remuxing

NEVER use 'ffmpeg -map 0' when remuxing MP4 to MKV.  Many HandBrake MP4 rips carry a 'bin_data' QuickTime chapter stream that Matroska rejects outright.  Use '-map 0:v -map 0:a -map 0:s? -map_chapters 0'.  Dropping bin_data is lossless because the chapters live in the MP4 chapter atom and ffmpeg carries them into Matroska natively.  ALWAYS ASSERT THE CHAPTER COUNT IS PRESERVED;  'media._mp4_to_mkv' fails the remux when it changes.

THE SUBTITLE CODEC IS CHOSEN PER STREAM, AND THE PATH BY THE PROBED FORMAT.  ffmpeg encodes a subtitle text to text or bitmap to bitmap, never bitmap to text, so one '-c:s srt' for the whole file fails on a PGS, VobSub or DVB stream.  'media.to_matroska' converts a stream whose codec is in 'media.TEXT_SUBTITLE_CODECS' to SRT and copies every other, and takes the AVI path on ffprobe's 'format_name', not the extension.

Old Xvid and DivX AVI rips often need '-fflags +genpts -bsf:v mpeg4_unpack_bframes'.  Allow about 2 seconds of duration tolerance, not 1:  genpts recomputes timestamps and routinely lands a second either side with every packet preserved.  Compare packet counts to distinguish a damaged source from a bad remux:  an AVI header that over-claims frames drifts by exactly that count while nb_read_packets is identical in and out.

ffmpeg cannot infer a container from a temp extension like 'file.mkv.part' and fails at muxer init.  ALWAYS PASS '-f matroska' EXPLICITLY when writing to a temp name;  without it the remux silently falls through to a fallback while per-file verification still passes.

NO EXTERNAL SUBTITLE IS MUXED IN.  A subtitle file beside an arrival is a non-video file and goes to quarantine under section 6.

THE CONVERSION DROPS THE FOREIGN TRACKS ITSELF.  'media.to_matroska' maps the video streams and only the kept-language audio and subtitle streams of 'media.stream_selection', so a file that needs a conversion and a strip is written once.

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

WHAT 'orchestrator._verify' ACTUALLY RUNS:  video stream duration, video packet count in against out, the chapter count against the PROBED probe's, the statistics byte-sum ratio, and the readiness check, which carries the structural tag test, the HDR invariant from section 12 and the subtitle set.  'tags.check_subtitles' takes the PROBED subtitle list as its baseline and fails when a kept-language (language, forced) pair the source carried is missing from the output, at READY on the passthrough path and at VERIFIED on both, the baseline counting a track forced by flag or name and the output by flag only, per section 13;  a track the output gained is fine.  The 'in' side of both counts is the source in 'import/', so on either path the one comparison covers the conversion, the strip and the encode together.  The output is probed once and that probe serves readiness and the output measurement.  The full decode scan is deliberately NOT implemented:  it costs a complete read of the output per title, and an encode preserves the video packet count exactly, which is why that check is an equality rather than a tolerance.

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
- measures the black level first, 'signalstats' YMIN over the first sample, and sets 'limit' to 1.5 times it, never below the depth-scaled floor above and never above 13 percent of the bit-depth range;
- rejects a sample whose bars differ left against right by more than 1.5 percent of the width or top against bottom by more than 2 percent of the height, or whose crop keeps less than half the width or 60 percent of the height;
- takes the geometry seen in the most plausible samples as primary, and records a second geometry seen in at least 6 percent of samples whose display aspect differs by 0.15 or more as 'secondary' with its share.  The filter uses the primary;  'compare.MEASURED' carries the secondary as a 'variable aspect' row that no gate votes on.

The result carries no filter when the bars are under 20 px, and still carries 'secondary' when there is one.

Anamorphic storage defeats a pure geometry check.  Compute display aspect from width times SAR over height; never infer it from stored dimensions alone.

### Quality signals

ONE AUDIO TRACK LABELLED STEREO likely means a bonus feature;  feature rips carry 2 to 5 audio tracks including a 5.1.

A SCOPE FILM STORED AT 1920x1080 means baked-in letterbox.  The real picture may be only 800 or 818 lines.

A 4:3 FRAME WHOSE CONTENT FILLS IT is correct, an Academy-ratio or open-matte transfer.  A 4:3 FRAME WITH WIDE CONTENT INSIDE IT is a genuine defect.

A LIBRARY ENTRY CAN BE A PAL DVD RIP WEARING AN HD LABEL.  720x576 at 25 fps with SAR 64:45 runs 4 percent fast with audio pitched about a semitone sharp.  Check frame rate and stored dimensions before assuming a folder holds what its name implies.

## 17.  Known false positives

Do not report these as defects.

CLAIMED BYTES EXCEED FILE SIZE.  Caused by zlib-compressed PGS subtitle tracks:  mkvpropedit reports uncompressed logical bytes while Matroska stores them compressed.  Only a large overshoot, above roughly 1.5x, means genuinely stale tags.

VIDEO BPS EXCEEDS WHOLE-FILE BITRATE.  BPS is computed over the track's own duration, not the container's.  Comparison gate 6 is not affected, since it reads video-track BPS on both sides.

A STREAM WITH NO STATISTICS TAGS.  Cover-art mjpeg streams are never tagged.

RUNTIME 8 MINUTES OVER THE PROVIDER'S.  Usually long end credits, or a legitimately different cut.

DUPLICATE NUMBER_OF_BYTES AND NUMBER_OF_BYTES-eng TAGS.  Caused by setting a language tag on a file that already had statistics tags.  Re-run '--add-track-statistics-tags' to normalise.

A DATE_RELEASED THAT IS A FULL DATE RATHER THAN A YEAR.  Scraped-metadata files carry ISO dates such as '1977-05-25' where the canonical shape carries '1977'.

A COLLECTION TITLE EQUAL TO THE EPISODE TITLE.  Legitimate whenever a pilot or TV movie shares the series name.  Test the hierarchy structurally instead.

A TITLE THAT APPEARS TO DIFFER FROM ITS FILENAME.  If the title contains a comma, 'ffprobe -of csv=p=0' wraps the value in literal quotes.  Use an XML parser or a JSON output format.

A TAG TITLE THAT DIFFERS FROM ITS FILENAME BY AN UNSAFE CHARACTER.  Apply the transform to the tag before comparing.  Comparing mkvextract's raw output against a decoded filename also falsely flags an ampersand, because '&amp;' is legitimate XML encoding.

SEASON 00 WITH GAPS IN ITS NUMBERING.  Specials are numbered per TMDb and a library normally holds only some.  Any gap check must exempt season 0.

A FILE THAT GREW AFTER A LANGUAGE STRIP.  See section 13.

## 18.  Dolby Vision and HDR

Files carrying Dolby Vision survive a '-c copy' remux intact, including the DOVI configuration record, dv_profile, dv_level, rpu_present_flag, bl_present_flag and any mastering display metadata.

A DV title is NEVER AV1-encoded, and in practice is never encoded at all;  section 14 records gate 1 passing it through, gate 3 as the backstop, and the '-dolbyvision 1' mechanism should one reach the encoder.  No extraction tool is in the image and none is needed.

Detection is from the v:0 side data list, reading dv_profile and rpu_present_flag.  That is the CONTAINER's DOVI configuration record.  The probe also notes an RPU in the bitstream, and a file carrying one with no container record is held rather than repaired, because a header edit cannot write that record:  a passthrough title at READY, through 'tags.check_hdr', and an encode-bound title at routing, through 'orchestrator._dolby_vision_record', since an encode of it would run as plain HDR10 and drop the RPU.  Plain HDR10 with no RPU is not Dolby Vision and encodes normally; AV1 carries HDR10 static metadata correctly.

## 19.  Single instance, locking and concurrency

ONE INSTANCE AT A TIME, ENFORCED.  The supervisor takes an exclusive 'flock' on 'MEDIA_CONFIG/procrustes.lock' before doing anything else.  A second instance pointed at the same mounts WAITS for the first to exit.  Every other guard in the process is 'threading.Semaphore', 'threading.RLock' or the claims dict of section 6, all process local;  two supervisors sharing the mounts would sweep each other's encode area, claim the same rows and could publish the same title twice.

flock rather than a PID file, because the kernel releases it when the holder dies.

The wait is interruptible.  SIGNAL HANDLERS ARE INSTALLED BEFORE THE LOCK IS ATTEMPTED;  registered later, a stop during startup has no handler and sits until SIGKILL.

A JOB DIRECTORY IS LIVE ONLY WHILE A WORKER HOLDS IT.  '_work' adds its job id to 'orchestrator._jobs' before anything is written and removes it however it returns, and nothing reads a job directory across runs, since every run starts again from the source.  'reclaim_jobs' removes every other entry in the encode area at startup, '.probe' included, and every 'job_reclaim_interval' seconds after, '.probe' excepted:  it renames the directory to '.reclaim-<name>' under the registry lock, so a Retry reusing the row's job id cannot race the delete, then removes it outside the lock and logs its size.  A PID is not an owner inside a container, because the supervisor's PID repeats on every start.  Under DRY_RUN nothing is removed.

ENCODES RUN UNDER A TRACKED SUBPROCESS AND ARE TERMINATED ON SHUTDOWN.  Otherwise the supervisor exits while ffmpeg keeps running, reparented to the init process and still writing into the encode area.

A STOP LEAVES A RUNNING TITLE'S ROW WHERE IT IS.  'Orchestrator._halt' raises 'Stopped' at each stage boundary, and '_encode' raises it after a terminated encode;  '_run' returns without writing, and the title resumes at its stored stage on the next start, the path a killed process takes.  A stop is not a transient failure:  it moves nothing to 'hold/' and counts no attempt.  'main' waits in 'Orchestrator.settle' for the claims to clear before it closes the store.

PUBLISHING IS ATOMIC.  'paths.publish_file' reserves the destination with 'O_CREAT | O_EXCL', copies into it, then replaces;  a check-then-act with 'os.path.exists' and 'shutil.move' races when the same film arrives twice under different release names.  Quarantine naming uses the same exclusive-create loop.

### Pools

```
GPU encode threads   2     av1_qsv and hevc_qsv
CPU encode threads   2     x265 preset slow and svt-av1 preset 4 both saturate the allotted cores
passthrough threads  1     fixed;  the I/O-only path, bounded by the disk rather than a core
```

Each pool has exactly as many threads as the device has slots and takes the first unclaimed row in queue order whose decision lists it, per section 6;  an HEVC decision under 'hevc_devices' of 'both' lists both encode pools and goes to whichever is free first.  'max_jobs' is the assessment pool and has nothing to do with encoding capacity.  All three resize live per section 5.

TWO CPU ENCODERS GAIN LITTLE, AND ONLY AT LOW RESOLUTION.  x265's wavefront parallelism is bounded by CTU rows, about 11 at 720p and 17 at 1080p, so two four-thread encodes recover idle threads on SD and 720p, near zero at 1080p and above, at doubled per-title latency and doubled staged copies.

## 20.  Logging

EVERY MODULE LOGS WHAT IT DOES, and that is not shaped by testing.  Two tiers, switched by 'LOG_LEVEL':

- 'info', the default.  What happened.  One line per meaningful action naming the title, the stage and the outcome, and why when a stage fails or degrades.  No command lines, no arithmetic, no per-gate working, no chatter for steps that cannot fail.
- 'debug'.  Why.  Full command lines, per-gate comparisons, candidate scoring, measured figures against their thresholds, derived geometry, raw tool output.

Logs go to stdout and to 'config/logs/procrustes.log', a rotating file of 10 MiB with five kept, and the tail is served at '/api/logs' from the last 256 KiB of it.  Every log line carries the title id where one exists.  A SIZE A PERSON READS IN A LOG LINE OR AN ERROR MESSAGE IS GB TO TWO DECIMALS, through 'paths.gb';  A SIZE ON A PAGE IS WHOLE GB ROUNDED DOWN, through the pages' 'gb()';  the API and the store carry bytes.

A POLL THAT FINDS NOTHING NEW IS NOT AN ACTION.  The watcher's 'already claims this path' line is a debug line.  ENCODED and VERIFIED each emit an info line carrying the same outcome text they write into the stage history.

CONFIG RESOLUTION IS LOGGED BY 'main', NOT BY 'config'.  'Config' is constructed before logging is set up, so it records where each variable came from and 'main' prints that at debug once handlers exist.

THE SETTINGS BANNER FOLLOWS THE CONFIG BANNER:  one 'setting' line per storage key, a stored value at info with a '*' and a default at debug, since the registry carries a standard and an ignore flag for every report column.  Every operator change logs the key with its old and new value, and 'pools retargeted' names the three targets after a slot change.

## 21.  Scripting rules and traps

NEVER GATE A JOB ON A COMMAND-LINE STRING MATCH.  'pgrep -f "libx26[5]"' matches an unrelated 'grep libx265', a shared PID namespace sees every process on the host and a private one sees nothing.  Gate on something the job OWNS, per section 19.

mkvpropedit REPORTS ITS ERRORS ON STDOUT, NOT STDERR.  Capture both streams and key pass or fail on the EXIT CODE.

MKVPROPEDIT TRACK SELECTORS ARE TYPE-RELATIVE; MKVMERGE TRACK IDS ARE GLOBAL.  mkvmerge -J reports the first audio track as id 1, but its selector is 'a1', not 'a2';  adding one to the global id fails SILENTLY on a multi-audio file.  'probe.track_selectors' counts the position among tracks of that type.

PARSE FFPROBE OUTPUT FROM STDOUT ALONE.  Stderr carries harmless decode warnings that break float(), and a source that then parses as None must fail the comparison rather than skip it.

VERIFY TAG CONTENT, NOT JUST PRESENCE, AND ASSERT ON STRUCTURE.  A grep confirming a target exists passes an inverted hierarchy, and section 12 records why an XML parse alone passes a flattened block.

IDEMPOTENCY GUARDS MUST KEY ON THE DESTINATION, NOT THE SOURCE.  Asking "is the source file gone?" defers forever on remuxed files.

DELETE OR RETIRE SOURCES ONLY AFTER THE OUTPUT PASSES VERIFICATION.

RE-DERIVE THE FILE LIST AT APPLY TIME.  Selection, action and verification must EACH derive their own list, and SELECTING THE WORK AND VERIFYING THE WORK MUST USE DIFFERENT CODE PATHS;  reusing one query for both is how a run reports total success over an incomplete list.

'glob.glob' treats '[i_c]' in a real folder name as a character class and silently matches nothing.  USE os.walk for paths containing brackets, which every '[tvdbid-N]' folder does.

RENAME FAILS ACROSS MOUNT POINTS EVEN ON THE SAME DEVICE.  Linux refuses 'rename(2)' when the two paths are on different mounts:  two bind mounts of one filesystem report the same 'st_dev' and 'os.replace' raises EXDEV anyway.  So the layout is one root with the pipeline directories as siblings, and 'paths.move_file' tries 'rename' first and falls back to copy-then-remove only on EXDEV.

A FAILED MOVE MUST RELEASE ITS OWN RESERVATION.  'unique_path' reserves the destination with 'O_CREAT | O_EXCL' before any data moves, so a failure between the two leaves a zero-byte file in quarantine.  'move_file' removes the reservation on every failure path.

DOCKER IGNORE PATTERNS ARE PATH-PREFIX MATCHED FROM THE CONTEXT ROOT, NOT gitignore SEMANTICS.  A '.dockerignore' line of '__pycache__/' excludes only './__pycache__/'.  Use '**/__pycache__/' and '**/*.py[cod]'.

## 22.  Image and build

Base 'alpine:latest'.  The image installs GNU 'coreutils', 'findutils' and 'bash', so nothing in the tooling meets busybox.

Packages:  ffmpeg, mkvtoolnix, python3, py3-argon2-cffi, py3-qrcode, bash, coreutils, findutils, jq, ca-certificates, openssl, tini, su-exec, shadow, libcap, libcap-utils, libva, libva-utils, intel-media-driver, libvpl, onevpl-intel-gpu.  All Alpine packages;  nothing from PyPI.  'py3-qrcode' depends on 'py3-pillow' at the package level;  the SVG path the code uses never imports it.

'su-exec' is the privilege drop;  'shadow' provides 'useradd', 'groupadd' and 'usermod';  'libva-utils' provides 'vainfo';  'libcap-utils' provides 'setcap' at build time.  '/usr/sbin/nologin' is a symlink the build creates, because Alpine's lives at '/sbin/nologin'.  'openssl' is the command-line tool that generates and reads the self-signed certificate of section 25;  the standard library's 'ssl' loads a pair and cannot create one.

musl rather than glibc.  Every heavy operation is a subprocess call into ffmpeg, x265 or mkvtoolnix, all of which Alpine builds against musl routinely;  musl's resolver since 1.2.4 falls back to TCP for large answers, so the provider lookups are not affected.

BINDING 443 AS A NON-ROOT PROCESS.  The build applies 'cap_net_bind_service' to the resolved python binary, not to the '/usr/bin/python3' symlink, and verifies with 'getcap' immediately after, since file capabilities are easy to lose silently.  Docker's default capability set already carries CAP_NET_BIND_SERVICE, so the compose file needs no 'cap_add'.

### The build gate

The build FAILS if ffmpeg lacks libx265, libsvtav1, av1_qsv or hevc_qsv.  DO NOT DELETE THIS CHECK IF IT FAILS.  The escalation order is av1_vaapi, the same hardware through VAAPI rather than oneVPL, then a pinned ffmpeg from Alpine's edge community repository.  Pick one at build time and record which in an image label; never let the runtime choose.  Alpine's ffmpeg carries all four, so no fallback is in use.

THE GATE ALSO ASSERTS THE LIBX265 WRAPPER HAS '-dolbyvision', per section 14, so the build cannot ship an ffmpeg older than 7.1 claiming otherwise.  AND THAT 'argon2' AND 'qrcode' IMPORT, with argon2id available:  'app/auth.py' imports both at module level, so without them 'import app.main' fails.  AND THAT THE IMAGE'S OPENSSL GENERATES THE SELF-SIGNED PAIR:  after the application is copied in, the build calls 'tls.generate' and 'tls.load' on a throwaway directory, the code path the listener falls back to, so an openssl that rejects those arguments fails the build and not the first start without a mounted certificate.

### Runtime GPU probe

At startup, 'vainfo' must report VAProfileAV1Profile0 with VAEntrypointEncSlice, and VAProfileHEVCMain10 with the same entrypoint is recorded beside it as 'hevc_available'.  A failed probe does NOT crash:  it marks the GPU degraded and routes av1_qsv titles to libsvtav1, and a missing HEVC profile sends 'hevc_devices' of 'gpu' or 'both' to the CPU;  at the defaults the AV1 fallback changes nothing and the HEVC fallback leaves HEVC titles on the CPU pool alone.  Every encode logs which encoder actually ran.

## 23.  Versioning and release tags

'x.0.0' is a release.  '0.x.0' is the implementation of new features.  '0.0.x' is a bug fix.  The current version is 'VERSION' in 'app/__init__.py'.

A VERSION TAG IS APPLIED ONCE, TO THE FIRST BUILD OF THAT VERSION.  The workflow reads 'VERSION' from 'app/__init__.py' and stamps 'org.opencontainers.image.version' from it on every build.  Before tagging it asks GHCR for the version's manifest:  a 404 adds the version tag, a 200 leaves the tag where it is, and any other answer fails the job, so a registry error is never read as an absent tag.  THE REQUEST ACCEPTS THE OCI INDEX AND MANIFEST LIST TYPES, because GHCR answers 404 for a published multi-platform tag without them, which would read every version as absent.  'latest' moves on every build, so a build on an unincremented version is 'latest' carrying the previous build's version label.  Runs share one concurrency group and never overlap, because two runs that both found the tag absent would both push it.  The repository does not use git tags.

'VERSION' IN 'app/__init__.py' IS THE SINGLE DEFINITION.  Three consumers:  the provider User-Agent, built as 'procrustes/<VERSION> (+<repo url>)', the startup log line, and the 'version' field on '/api/status'.

THE WORKFLOW RUNS ON EVERY PUSH TO MAIN, AND ON A MANUAL RUN FROM THE ACTIONS TAB.  GitHub starts one run per push, so a push carrying several commits builds the last of them.

## 24.  Validation and testing

THERE IS NO LOCAL TEST SUITE AND THERE SHOULD NOT BE ONE.  A workstation and this container are different environments, so functionality is validated in the container and nowhere else.

While code is being written, the only validation performed is validation of the code itself:

```
python3 -m compileall -q app          every module parses
python3 -c "import app.main"          the package imports, no circular imports
python3 -m app.check_names            every name a function loads is defined in its module
```

All three are properties of the source.  The CI workflow runs exactly these three as its 'validate' job, and the image job depends on it.

THE THIRD CHECK EXISTS BECAUSE THE FIRST TWO CANNOT SEE A MISSING CONSTANT.  A name inside a function body is resolved when the function runs, so a removed module-level constant passes 'compileall' and the import and fails with 'NameError' on the first title to reach that stage.  'app/check_names.py' is a standard-library AST pass:  for every function it collects the names visible to it and reports any name loaded that is in none of them.

THE TEST INSTANCE IS WIPED FOR EVERY BUILD.  'state.db' and the queues, 'import/', 'encode/', 'complete/' and '.quarantine/', are cleared before each test build is run, so title ids restart from 1 and everything in 'complete/' is a test artefact that is never promoted.

THE STORE HAS ONE SCHEMA AND NO UPGRADE CODE BEFORE 1.0.0.  'state.SCHEMA' is every table as it stands, and a column is added by editing it, because no 'state.db' outlives a build.  A store written by an earlier build lacks any column added since and fails on the first write to it;  it is wiped, not upgraded.  From 1.0.0 the store carries 'PRAGMA user_version' and a schema change is a numbered step run from the stored version to the code's.

FUNCTIONALITY IS VALIDATED AGAINST A BUILT CONTAINER, BY HAND.  Every case asserts on a file, a filename, a tag block, a track list, an API response, an exit code or a health state;  no case reads a log line, and every case is repeatable from a stated starting state.

THE ROUTER CASES ARE THE HIGHEST RISK.  A misrouted title produces a valid file with the wrong tradeoff and nothing fails.  State the expected gate and encoder per case and read both back from '/api/titles/<id>', corroborated against the output file's codec.  Colour flags, per section 14, are checked on the output file's properties rather than on the command that produced them.

The instance lock, the handover between instances and the SIGTERM path are container cases.

## 25.  Decisions and their rationale

### x265 is the default output codec, not AV1

AV1 is 25 to 30 percent more efficient and is where this library should end up, but the current Apple TV 4K has no AV1 hardware decoder, and Jellyfin's on-the-fly transcode to h264 spends at delivery time some of the quality the AV1 encode paid for;  direct play has no failure mode.

So AV1 is fully built, tested and selectable, and 'output_codec' defaults to hevc for both kinds.  Flipping it is a settings change plus a calibration batch, which is the entire reason encoder selection is a router rather than a hardcoded ffmpeg line.

### The manual review gate became an automatic readiness check

The old pipeline stopped for a human before encoding.  It is automatic and holds on failure;  DRY_RUN and the held queue buy back the confidence that gate provided.

### Television is processed automatically in aired order

Chosen over a per-show held decision.  The protection is section 11's title match, not the order:  the number is derived from the match, so release-group renumbering cannot propagate.

### TMDb is the only provider

Jellyfin titles and numbers from TMDb by default, so identification, episode numbering and titles come from TMDb's API alone.  The tvdb id in folder names and tags is TMDb's mapping;  the name and tag forms are unchanged.

### No third-party Python dependencies beyond the two named

Section 3's rule, stated here as a decision so it does not erode:  every dependency added is a supply chain, an upgrade treadmill and an audit burden.  A third needs the same case made:  a capability the standard library cannot supply, and an Alpine package that supplies it.

### The web UI requires a login, over HTTPS only

Section 29 carries the mechanism.  The login is in-app and optional:  the first visit to a fresh store asks whether to require authentication, the answer is a setting, and switching it off opens the dashboard and the API to anyone who can reach the port.  Off is a logged degradation with a header pill, in the shape of DRY_RUN.

TLS DOES NOT CHANGE WHO CAN USE THE API.  The listener is HTTPS on 443 with no HTTP listener and no redirect;  TLS buys that the traffic, the password and the session cookie are not readable in transit, and the cookie is marked Secure.

THE TLS HANDSHAKE RUNS IN THE REQUEST THREAD, UNDER A TIMEOUT.  A wrapped listening socket performs the handshake inside 'accept()' on the one serving thread, where a client that connects and sends nothing stalls every request and the healthcheck.  'webui.Server.get_request' wraps each accepted connection without a handshake and 'Handler.setup' completes it under 'HANDSHAKE_TIMEOUT';  'Handler.timeout' bounds each request after it.

A HANDLER FAILURE IS A JSON 500 AND A LOGGED TRACEBACK, ON BOTH VERBS.  An exception that leaves 'http.server' closes the connection and prints to stderr, which reaches neither the page nor 'procrustes.log', so 'do_GET' and 'do_POST' each end in a catch-all.  A POST body is read before the session gate, so one over 'MAX_BODY_BYTES' answers 413 unread.

A MOUNTED CERTIFICATE WINS, AND WITHOUT ONE THE CONTAINER GENERATES ITS OWN.  'tls.resolve' reads 'CERT_DIR':

```
both named files present       loaded;  a pair that does not load exits non-zero
exactly one of the two         exits non-zero naming the absent file
neither, or no CERT_DIR        the self-signed pair under 'MEDIA_CONFIG/tls/', generated first when needed
```

A SUPPLIED PAIR THAT IS BROKEN IS NEVER REPLACED BY A GENERATED ONE.  Half a pair or a pair that does not load is the operator's certificate gone wrong, and serving a different one in its place would hide that.  The exit happens before any listener is created, because a silent downgrade to HTTP would defeat the requirement;  with 'restart: unless-stopped' that is a restart loop, and that is the intended behaviour.  A generation that fails exits the same way.

THE GENERATED PAIR LIVES IN 'config/' AND IS MADE BY THE DROPPED USER.  'CERT_DIR' is read only when mounted and absent when not, and 'config/' is the persistent mount, so the pair survives a restart and a browser exception stays valid.  'main' resolves it after the instance lock and after 'Layout.ensure', so the files are owned by PUID with the key at 0600.  'tls.generate' runs one 'openssl req -x509':  an ECDSA P-256 key, 397 days, 'subjectAltName' from 'TLS_HOSTNAMES' and 'extendedKeyUsage=serverAuth', written as '.part' and renamed, key first.

IT IS REGENERATED AT STARTUP ONLY, AND ONLY FOR A STATED CAUSE.  'tls._stale' regenerates when a file is absent, when the pair does not load, which covers an interrupted rename, when 'openssl x509 -checkend' says it expires within 30 days, and when its names differ from 'TLS_HOSTNAMES'.  Expiry and names are read back from the certificate itself, so no second record can drift from it.  A regeneration changes the fingerprint a browser has accepted, and a container that runs past the expiry serves the expired certificate until its next start.  'TLS_HOSTNAMES' defaults to 'localhost,127.0.0.1';  the container hostname is left out, since it changes when the container is recreated.

A SELF-SIGNED START IS A LOGGED DEGRADATION WITH NO PILL.  'main' logs two warnings, the directory and the certificate's SHA-256 fingerprint with its expiry, and that is the only record;  the browser's own warning is what the operator sees.

THE CONTAINER DOES NOT VALIDATE THE CERTIFICATE IT IS GIVEN.  Do not add issuer or chain checks:  the operator owns what is mounted, and chain validation would reject a private-CA certificate.  The healthcheck probes '127.0.0.1' with verification disabled, because a certificate issued for the service hostname fails hostname verification against a loopback address, and the probe is testing liveness rather than identity.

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
a single-numbered file whose length says  listed with its range name, no repair
  two episodes
```

Resolution, bit depth, codec, letterbox and PAL speed-up are never repairable.  They need an encode, which is the loss gate 1 exists to prevent;  they are measured and judged against section 7's rules in the report.

THE NAMING CHECK NEEDS NO PROVIDER.  The audit builds the names the pipeline would publish, through the same 'titles.movie_folder', 'movie_filename', 'show_folder', 'season_folder' and 'episode_filename' the publish step uses, and compares whole names with what is on disk.  It cannot check the reverse:  a tag that is itself wrong, and names that agree with it, pass until the file goes through the pipeline and rung 1's verification rewrites the identity.

- A NAMING ROW NEEDS A COMPLETE TAG BLOCK.  A block missing any field the name needs reports 'tag incomplete' once per row and compares nothing;  the 'tag structure' row already carries that finding.
- A MOVIE BLOCK NEEDS TITLE AND DATE_RELEASED, AND ONE WITHOUT BOTH IDS IS NAMED IN THE MANUAL FORM, per section 10, so a manual movie passes;  so does any library movie whose block lacks an id.  A show block still needs both ids, and a manual show without them reports 'tag incomplete'.
- FINDINGS ARE PER FILE.  A wrong show folder is one finding on every episode in it.
- THE SHOW FOLDER'S YEAR COMES FROM THE FOLDER, since the COLLECTION block carries no year;  'YYYY' when it has none.

THE TWO-EPISODE LISTING PROPOSES AND DOES NOT ACT.  A television file whose on-disk code is a single episode N is listed when no file in its season folder carries N+1 and its video duration is at least 'range_duration_ratio' times the median of the folder's other files, three others at least;  season 0 is exempt, as specials vary in length.  The rule is per folder while the sweep skips unchanged files by stat, so 'findings' keeps 'duration_s' per file and 'Auditor._folder_phase' re-derives the row from stored figures after every complete pass, probing a row recorded without a duration in place;  an N+1 file arriving later clears the row on the next pass.  The row carries the name section 10's form would give the file from its own tag block, 'S01E01-E02' with the part marker dropped, and 'repair' None:  a finding with no repairable row shows no Import button.  A double-length episode the catalogue numbers as one meets both conditions and is on the list with its figures;  the audit has no catalogue to tell it apart.  The threshold is unmeasured.

Repairing a naming finding is the same Import as any other:  rung 1 reads the embedded block, verifies it, and the published names are regenerated from it.  For a folder-only defect that copies every file in the folder through the pipeline;  renaming the folder by hand is the cheaper route and remains the operator's, per section 2.

THE AUDIT STORES THE MEASUREMENT, AND THE REPORT JUDGES IT AT READ TIME.  'assess' keeps the probe container summary, the cropdetect result, the tag structure and the statistics ratio in 'measured' beside the check rows;  cropdetect runs through 'media.detect_crop_for' on letterbox candidates only, and a candidate with no bars records 0 px.  'report.build_row' runs 'standards.values' and 'rules.evaluate' over the stored figures with the current settings, so a rule change shows on the next load with no rescan.  'frame_count' is the statistics tag's alone;  the full-decode count is not run.

THE AUDIT'S 'findings' FIGURE IS THE REPORT'S JUDGMENT, NOT THE AUDIT'S.  It is the number of files with a broken rule that is not ignored, 'report.count_broken' over the stored measurements with the current settings, so it equals what the report marks.  'Auditor.broken_count' holds it and recounts after a settings change, a rescan and the end of a pass, and at most once in 'BROKEN_COUNT_INTERVAL' seconds while a pass is measuring, since '/api/status' is polled by every page.  The line the sweep logs per file names what was measured and carries no verdict.

IT IS THROTTLED AND IT SKIPS WHAT HAS NOT CHANGED.  'AUDIT_INTERVAL' seconds between files, default 2.  A 'findings' table in 'state.db' records path, size and mtime for every file assessed, so a repeat pass is mostly 'stat' calls.  A pass restarts 'AUDIT_SWEEP_INTERVAL' seconds after the last one finished, default 3600.  'AUDIT_INTERVAL=0' disables it, and it never starts when no library is mounted.

THE SKIP KEYS ON SIZE, MTIME AND A STORED CONTAINER SUMMARY, SO A CHECK CHANGE NEEDS A WIPE.  A row whose 'measured' lacks 'container' is re-assessed on the next pass;  an unreadable file stores it as None and is skipped like any other.  'Scan for New Content' on the report is 'POST /api/audit' with an empty body, which starts a pass at once.  'Rescan Entire Library', 'POST /api/audit' with '{"rescan": true}', runs 'Auditor.rescan':  the findings table is deleted, a running pass is stopped through the '_restart' event so it does not leave a stat-skippable tail, and the next pass is a first pass by construction.  The wipe takes the repair links with it;  the title rows are untouched.

REPAIR IS BY RUNNING THE FILE THROUGH THE PIPELINE.  A row with a broken repairable rule that is not ignored carries a copy action, 'POST /api/audit/<id>/import', which copies the library file into 'import/', a read of the library and a write under the writable root.  The copy lands as '<name>.part' and is renamed, because the watcher ignores '.part';  it refuses when the root lacks the space, when the name is already in 'import/', or while a title for that file is in the pipeline, per section 6.  The loop still ends by hand.

A COPIED TITLE MUST NOT COMPARE AGAINST ITSELF.  It resolves to the same provider ID as the file it came from, so section 8 would hold it as a no-vote pair.  The finding records the import path, the watcher stores 'origin_path' on the row, and 'incumbent.find' skips that one realpath in either root.  Only the comparison is skipped;  screening and readiness still apply.  This does not use 'overridden', which section 7 makes far broader than this needs.

A header repair through the pipeline moves a whole file to correct a few hundred bytes of Colour header;  what that buys is a file verified by the same 'readiness' check as any other title.

THE LIBRARY QUALITY REPORT IS ITS OWN PAGE, NOT A DIALOG.  'report.html' at '/report', from the dashboard corner, and 'GET /api/report' for its data:  one row per file with the columns of 'rules.COLUMNS' in their order, title first, then the comparison gates' attributes in gate order.  Every column sorts and filters, less than, greater than or equal to on a number, and the table scrolls both ways with its headings and title column sticky.  A broken repairable rule makes the row red, a broken standard yellow, and each broken rule marks its own cell.  A row expands in place to the check table, in the shape of the Compare dialog, container beside bitstream for the HDR rows, expected beside actual for the rest.

## 28.  Out of scope

Not in this repository, and adding them needs a decision rather than a commit:

- Any write path into a media library.  See section 2.
- YouTube.  Those rips are organised by hand and no naming, tagging or encoding standard applies.
- Music.  No standards are defined for it anywhere yet.
- Host-specific packaging.  No Unraid Community Applications template, no Docker Hub mirror.  The deliverable is the image plus a reference compose file that runs anywhere with Docker and a render node.
- The workstation scripts.  They live in their own tree and continue to run there unchanged.

ONE EXCEPTION TO THE PACKAGING RULE, ADDED DELIBERATELY.  The Dockerfile carries 'net.unraid.docker.icon', inert on every other host, because a container with no icon makes the auto-refreshing Unraid Docker page fill the host's '/var/log' tmpfs with errors.  The icon lives at 'media/procrustes.png', a placeholder expected to be replaced.  THE SAME FILE IS THE DASHBOARD FAVICON.  The Dockerfile copies it into 'app/static/' and 'webui' serves it at '/favicon.ico' as 'image/png' with a day of cache;  the page declares it with a 'link rel=icon'.

## 29.  Authentication

THE LOGIN IS IN FRONT OF EVERY PAGE AND EVERY API ROUTE BUT FIVE.  'GET /api/health' answers '{ok, version}' for the Docker healthcheck;  'GET /api/login' says whether authentication is on and whether the first account is still to be created;  'POST /api/setup' and 'POST /api/setup/totp' serve the first run;  'POST /api/login' takes credentials.  Everything else under '/api/' answers 401 '{"error": "login required"}' without a valid session, and every page in 'webui.PUBLIC_PAGES' serves 'login.html' in place of itself.  The favicon and the two files of 'webui.SHARED_ASSETS' are static and served to anyone.  'webui.Handler._user' is the one gate:  the session from the cookie, or the synthetic operator while authentication is off.

THE FIRST RUN IS ONE STATE, 'auth_enabled' ON WITH NO USER ROW.  The page asks 'Require Authentication?'.  No stores 'auth_enabled' off.  Yes takes a username and a method, Password, OTP/Google Authenticator or MFA with both, enrols the authenticator inline, and 'Auth.setup' verifies every factor the chosen mode needs before the row is written.  'user_create' checks the count inside the store lock, so two first-run posts cannot both succeed.  No account is seeded and no default password exists;  the window before the first answer is open to whoever reaches the port, accepted because a seeded credential would be a wider exposure.

THREE MODES PER USER, AND THE ROW'S MODE IS WHAT THE LOGIN CHECKS.  'password' needs a password hash, 'totp' needs a confirmed secret, 'both' needs both, and 'auth.mode_allowed' refuses a mode the row cannot satisfy.  The login form is one form for every mode, and the server ignores a factor the row does not require, so the page never reveals which factors a username needs.  Every failure answers 401 with the same body, 'login failed';  the reason goes to the log with the username and the address.  An unknown username, and a row whose mode needs no password, are each verified against a dummy hash, so every path costs one argon2 verification.

ARGON2ID AT THE LIBRARY DEFAULTS, RECORDED AND NOT RETUNED.  'argon2.PasswordHasher()':  argon2id, three passes, 64 MiB, four lanes, a 32-byte hash and a 16-byte salt.  A stored hash that no longer matches those parameters is rehashed on the next successful password login.

TOTP IS RFC 6238 OVER RFC 4226 IN THE STANDARD LIBRARY, AND A CODE IS ACCEPTED ONCE.  HMAC-SHA1, six digits, a 30 second step, a window of one step either side, a 160-bit secret from 'secrets.token_bytes' in unpadded base32.  'auth.verify_code' returns the step it accepted and refuses any step at or below the row's 'last_totp_step';  the comparison is 'hmac.compare_digest'.  The secret is stored in the clear in 'state.db', since the server has to compute the same code.

THE ENROLMENT TRAVELS INLINE, NEVER IN A URL.  'auth.enrolment' returns the secret, the otpauth URI and the QR as an SVG string in one JSON body;  a URL carrying the secret would land in the handler's debug log line.  The QR is 'qrcode''s 'SvgPathImage';  Pillow is never imported.

A SESSION IS A RANDOM TOKEN THE STORE KNOWS ONLY BY ITS HASH.  'secrets.token_urlsafe(32)' in the cookie, its SHA-256 in 'sessions', expiring 'session_hours' from login;  logout deletes it, a password change deletes the user's other sessions, and removing a user drops theirs.  The cookie is 'procrustes_session' with 'Path=/; Secure; HttpOnly; SameSite=Strict'.  'SameSite=Strict' plus JSON-only POST bodies is the CSRF guard;  nothing else is added.

FIVE FAILURES IN FIFTEEN MINUTES LOCK THE USERNAME AND THE ADDRESS.  'auth.Lockout' is in memory, keyed both ways, and answers 429 with 'Retry-After' for the rest of the window;  a correct login inside it is still refused.  A restart clears it, accepted:  the lockout bounds the argon2 cost and the guessing rate, not the store.

EVERY CREDENTIAL CHANGE RE-CHECKS A FACTOR IN THE SAME REQUEST.  Changing the mode, changing the password, removing the authenticator and switching authentication off each take the current password or a fresh code through 'Auth._confirm';  a fresh code advances 'last_totp_step'.  Enrolling an authenticator writes 'totp_pending' and nothing else until a code confirms it.  Removing the authenticator is refused while the mode needs it.  Any signed-in user adds and removes users;  a user cannot remove their own account, which keeps at least one in the table.

THE SWITCH HAS ONE ROUTE AND TWO DIRECTIONS.  'POST /api/account/auth' is the only writer of 'auth_enabled'.  Off needs a signed-in user and a factor and logs who did it at warning.  On has no precondition:  the response sets no cookie, and the next load is the login form with users present or the first-run page with none.  Sessions are not touched in either direction.  While off, the User Settings page shows the switch and nothing per user, every per-user and user-management endpoint answers 409, the header carries the 'AUTH OFF' pill, Sign out is hidden, and startup logs a warning.

EVERY PAGE REACHES THE LOGIN THROUGH A 401.  Every 'fetch' on the dashboard, the report, both settings pages and User Settings goes through one wrapper, 'api' in 'common.js', that reloads the page on 401, and the reload lands on 'login.html', which sends the browser back to the path it was on.  User Settings is 'account.html' at '/account'.
