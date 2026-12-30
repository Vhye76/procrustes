# procrustes

In Greek mythology, Procrustes was a mad smith and bandit on the road to Athens who offered every traveller a bed for the night, then stretched or cut off their limbs until they fit it exactly.  Much like the mad smith, Procrustes standardises your video library:  every title that arrives is stretched, trimmed and re-tagged until it fits the one shape the library expects.  It identifies each title against a provider, screens it against a minimum standard, compares it with what the library already holds, remuxes to Matroska, strips non-English tracks, writes the Matroska tag hierarchy, encodes to HEVC or AV1, verifies the result, and audits the existing library for anything that has drifted, all from a web dashboard over HTTPS.

Most simply:  Drop a title into 'import/', collect it from 'complete/'.  As of today, it isn't designed to write directly to your media library; the promotion of titles is a manual step, on purpose.

## The chain

```
import/ -> probe -> standards -> identify -> compare -> route -+-> stage -> flags -> tag -> readiness -+-> verify -> complete/
                                                               +-> encode ----------------------------+
```

Nothing is ever deleted.  Sources are retired to 'complete/.quarantine' after the title completes.  A folder under 'import/' that is left empty by that move is removed, so a title dropped in as a whole folder does not leave its shell behind.

Every title carries a stage, shown in the Stage column of the dashboard.  These are the values you will see there and what each one means.

| Stage | Shown as | Meaning |
| --- | --- | --- |
| DETECTED | queued | Seen in 'import/', size stable across two polls and untouched for the quiet window, 30 seconds by default.  Waiting for a free worker, at the back of the queue.  A title returns here, again at the back and with its file back under 'import/', when you press Retry, Force through or Identify and Retry, and when a retry backoff expires. |
| PROBED | probed | One ffprobe pass done, and every packet read once to measure the video bitrate, frame count, frame rate and duration instead of trusting the file's tags.  The history line shows each measured figure beside the one the file claims.  Classified as a movie or as television. |
| SCREENED | screened | Passed the minimum standards gate. |
| IDENTIFIED | identified | Provider IDs resolved and verified.  The canonical name is settled from here on. |
| COMPARED | compared | Checked against whatever 'complete/' and the library already hold, in that order.  Also the value recorded when there is no incumbent in either, and when the incumbent could not be read.  A second arrival of a title still in the pipeline holds here naming the first, with its own table against the incumbent and a second against the first arrival. |
| ROUTED | waiting for encoder | The encoder is chosen and the title waits for its pool, CPU, GPU or passthrough, which takes titles in queue order.  Assessment is done;  everything from here runs on the pool's thread when one is free. |
| STAGED | staged | Passthrough titles only.  The title's one write into the encode work area, read straight from 'import/':  a copy when nothing needs changing, a language strip when the file carries non-English tracks, or a conversion to Matroska that drops them as it goes, a text subtitle becoming SRT and a bitmap one copied as it is. |
| REMUXED | remuxed | Passthrough titles only.  Track flags corrected and the HDR declaration repaired from the bitstream:  one default audio track, no default on a non-forced subtitle, and exactly one default among forced subtitle tracks when any exists.  A kept-language subtitle named forced without the flag, such as 'English-FORCED-PGS', is flagged forced;  a forced flag is never cleared. |
| TAGGED | tagged | Passthrough titles only.  Matroska tag block, segment title and track statistics written in one pass. |
| READY | ready | Passthrough titles only.  Passed the readiness gate, or was forced past it. |
| ENCODING | encoding | Encode titles only, and their first stage after routing.  An encoder is running straight from the source in 'import/', dropping non-English tracks and converting the container in the same pass, so the encoded output is the only file written.  Frames done of the total and the estimated time remaining appear beside it;  the count comes from the encoder itself, so a sparse subtitle track cannot make a running encode look stuck. |
| ENCODED | encoded | The encoder finished and its output carries its flags, tag block and statistics, or the router chose passthrough and no re-encode was needed. |
| VERIFIED | verified | Duration, packet count, chapter count, track statistics, tag structure, HDR declarations and the subtitle set checked on the finished file, every failure collected before it holds. |
| PUBLISHED | ready to promote | **The file is in 'complete/' and is yours to collect.**  This is the end of the pipeline as far as you are concerned.  Move the file out of 'complete/' and the title leaves this column on the next poll:  its record is closed if nothing of it remains, or counted under quarantined files while its retired source is still in '.quarantine'. |
| CLEANUP | ready to promote | Housekeeping after publishing:  the source is retired to quarantine, the folder it leaves empty under 'import/' is removed, and the work area is wiped.  It touches nothing you collect, so it reads the same as PUBLISHED. |

Three further values sit outside the pipeline.

| Stage | Shown as | Meaning |
| --- | --- | --- |
| HELD | needs a decision | A gate failed and the title is waiting for you;  its file has moved to 'hold/', at the same path it had under 'import/', and moves back to 'import/' on Retry, Force through or Identify and Retry, or to quarantine on Discard, so 'hold/' is empty once every decision is made.  Every reason is listed, not only the first:  the standards, identification and comparison checks all run before a title holds, so one Force through is an informed decision rather than a guess repeated until the title moves.  The decision queue offers Retry, Force through and Discard;  a title held at identification offers Identify and Retry and Discard only. |
| QUARANTINED | rejected | Refused, beaten by the incumbent, or superseded in 'complete/' by a later arrival that beat it.  The file is in 'complete/.quarantine'.  Remove it from there and the record closes on the next poll. |
| FAILED | failed | A mechanical failure:  an unreadable probe, a remux or encoder that exited non-zero, or a publish that could not write.  Nothing was moved or deleted, and no output exists, so Force through cannot apply and is not offered;  Retry and Discard are. |

A row marked "files gone" refers to a title whose files you have since removed by hand.  The watcher closes such a record on its next poll;  the Forget button does the same at once, and is refused while a worker is on the title.  Forget only removes a database row;  it never deletes a file.

## Application Layout

```
app/            the pipeline: one module per concern
  main.py         supervisor, startup, signals
  config.py       the environment interface
  paths.py        mount contract, write guards, atomic publish
  locks.py        single-instance lock
  orchestrator.py the state machine, the assessment workers, the encoder pools and the queue order
  incumbent.py    finding the incumbent in complete/ and in the library
  repair.py       library repair copies into import/
  encode.py       the encoder router and command builders
  gpu.py          the runtime GPU probe
  runner.py       the one subprocess runner and the tracked encode
  media.py        container conversion, language strip, flag repair, cropdetect, grain and field probes
  tags.py         Matroska tag hierarchy and the readiness gate
  probe.py        one ffprobe pass and the packet measurement, the attribute set everything else consumes
  standards.py    the minimum-standards gate, the rules applied to an arrival
  rules.py        the Minimum Standards rules, the resolution classes and the report columns
  report.py       the Library Quality Report rows
  compare.py      new versus incumbent
  titles.py       the filename transform and naming rules
  episodes.py     episode matching, ranges, part markers
  provider.py     TMDb lookups
  state.py        SQLite store, one row per title, carrying the queue order
  webui.py        JSON API, the session gate and the pages
  tls.py          the supplied certificate, or the self-signed one generated in its absence
  auth.py         passwords, TOTP, sessions, the lockout and the account rules
  settings.py     the settings registry
  audit.py        the background library sweep
  check_names.py  the third source check
  static/         the dashboard, the report, the settings pages and the login form, with the script and stylesheet the signed-in pages share
  data/           FileBot's release-group and media-source lists, CC0, vendored
Dockerfile      alpine:latest plus ffmpeg, mkvtoolnix, openssl and the Intel media stack
entrypoint.sh   drops to PUID/PGID, joins RENDER_GID for /dev/dri, takes ownership of the writable mount points
media/          the container icon and dashboard favicon, a placeholder
```

## Mount contract

The pipeline is import, then encode, then complete.  One mount is required and everything else derives from it.  'import', 'complete', 'complete/.quarantine' and 'hold' are always subdirectories of the root and are not configurable, because a move between them is then a rename rather than a copy.

| Container path | Env var | Mode | Required | Purpose |
|---|---|---|---|---|
| /media | MEDIA_ROOT | rw | yes | the one required mount, everything derives from it |
| /encode | MEDIA_ENCODE | rw | no | per-title work area, mount separately for fast storage |
| /config | MEDIA_CONFIG | rw | no | state.db, instance lock, provider cache, logs |
| /library/movies | LIBRARY_MOVIES | ro | no | incumbent comparison |
| /library/tv | LIBRARY_TV | ro | no | incumbent comparison |
| /certs | CERT_DIR | ro | no | a supplied TLS certificate and key;  without it the container generates a self-signed pair |

Quarantine is not a mount.  Retired sources and rejected files go to '/media/complete/.quarantine'.

Only video files are processed:  '.mkv', '.mp4', '.m4v', '.avi', '.ts', '.m2ts', '.mov' and '.wmv'.  Every other file that lands in 'import/', an '.nfo', an external subtitle, artwork, goes to '.quarantine' as soon as it has stopped changing, at the same path it had under 'import/', and the folder it leaves empty is removed.  Nothing is deleted, and nothing muxes an external subtitle in.  A file ending in '.part' or beginning with a dot is left alone, so a transfer that is still running should use one of those names;  a partial download left quiet under any other name is quarantined as it stands.  A video that stops arriving for longer than the quiet window is picked up incomplete, and holds at SCREENED when its container states a duration its packets do not reach.

Without a library mount the incumbent comparison is skipped and every title is treated as new, which is logged at startup and shown in the UI.  A missing root is a startup error naming the variable.

Every file the pipeline writes for a title is written on the encode mount, and written there once.  A passthrough title takes one copy, one language strip or one container conversion, each read straight from 'import/';  an encode title takes the encoder's output and nothing else, because the encoder reads the source where it lies and drops the non-English tracks and converts the container as it encodes.  Everything after that write is a header edit or a read, and the finished file is moved out once.  The source in 'import/' is never modified.  Startup compares the filesystem of the encode and complete mounts and warns when they match, so a fast disk that silently landed on the same filesystem is visible rather than mysterious.

## Naming

The Matroska tag carries the provider's title verbatim, character for character, punctuation and all.  The filename is that same title with only the unsafe characters removed, plus the control range:

```
/   \   :   *   ?   "   <   >   |
```

Nothing is re-worded, abbreviated, reordered or truncated.  Those nine are what SMB forbids, and the libraries are often served over SMB, so SMB is the binding constraint.

A colon is removed, rather than turned into a dash.  An em dash or en dash becomes ' - ', and a forward slash inside a title becomes '-'.  Everything else is kept, including parentheses, brackets, commas, apostrophes, ampersands and accented letters.  The parentheses and brackets are structural:  '(Year)' appears in every movie name, and '[tmdbid-N]', '[imdbid-ttN]' and '[tvdbid-N]' are what the incumbent lookup keys on.

```
Title (Year) [tmdbid-N] [imdbid-ttN]/Title (Year).mkv
Show Name (Year) [tvdbid-N] [tmdbid-N]/Season NN/Show Name - SNNENN - Episode Title.mkv
```

A file covering two episodes takes the range form, 'Show Name - S05E01-E02 - Episode Title.mkv', because naming it as only the first makes Jellyfin report the second as missing;  the range is read from the source name, anchored on the episode the title match settled, and published only when the catalogue lists every episode in it, under the shared base title or, for two unrelated episodes, the first one's.  For two unrelated episodes the file's length decides as well:  a release that counts one feature-length episode twice ('S04E01E02' where the provider lists it once) runs about as long as the first entry alone, and is published as that one episode.  A single-numbered file whose name ends in 'Parts 1-2' is read as that range too, unless the matched catalogue entry is itself titled that way.  A multi-part episode uses ', Part 1' rather than whichever marker the provider happened to use.

The longer form that repeats the whole folder name inside the filename is for editions and nothing else:

```
Title (Year) [tmdbid-N] [imdbid-ttN]/Title (Year) [tmdbid-N] [imdbid-ttN] - Edition.mkv
```

The edition is read from the arrival's name, after the year or at the end of the name, or before the year when the name without those words is the better match, and only from the words that name a cut:  Director's Cut, Director's Definitive Cut, Final Cut, Assembly Cut, Alternative Cut, Extended, Theatrical, Unrated, Uncut, Uncensored, Special Edition, Fan Edit and Festival.  Remastered, Restored, Criterion, IMAX, Collector, Limited, Deluxe and Ultimate describe a transfer or a box, not a cut, and are stripped without becoming a label.  A claimed edition is then checked against the folder's plain file:  the same frame count, or a runtime within 'edition_runtime_tolerance_s', means the same cut, so the label is dropped and the pair compared as one title;  a different runtime keeps the label and the folder counts as no incumbent.  Only a claimed edition is checked this way;  a plain arrival is never compared against an edition.

The transform runs one way.  A filename can always be derived from a tag;  a tag can never be derived from a filename, because the information needed has already been discarded.  Where a tag and a filename differ by unsafe characters alone, that is expected and is not a defect.

## Environment

| Name | Default | Purpose |
|---|---|---|
| MEDIA_ROOT | /media | the one mount everything derives from;  defaulted rather than demanded, then validated to be a mounted directory |
| MEDIA_ENCODE | <root>/encode | optional, per-title work area on faster storage |
| MEDIA_CONFIG | <root>/config | optional, state.db, lock, cache, logs |
| LIBRARY_MOVIES | unset | ro movie library |
| LIBRARY_TV | unset | ro tv library |
| CERT_DIR | /certs | optional ro mount holding a supplied TLS certificate and key |
| TLS_CERT_FILE | fullchain.pem | certificate name within CERT_DIR |
| TLS_KEY_FILE | privkey.pem | private key name within CERT_DIR |
| TLS_HOSTNAMES | localhost,127.0.0.1 | comma-separated host names and addresses the generated certificate is issued for;  unused when a certificate is mounted |
| PUID / PGID | required | identity the supervisor drops to;  enforced by 'entrypoint.sh', which refuses to start without both |
| RENDER_GID | unset | supplementary group for /dev/dri, GPU off if unset |
| RENDER_NODE | /dev/dri/renderD128 | render node the GPU probe and the GPU encoder use;  /dev/dri/renderD129 for a second GPU |
| WEB_PORT | 443 | HTTPS only, there is no HTTP listener |
| DRY_RUN | 0 | 1 logs every intended action and performs none |
| LOCK_WAIT_TIMEOUT | 0 | seconds to wait for the instance lock, 0 waits indefinitely |
| LOCK_WAIT_INTERVAL | 15 | how often to retry the instance lock |
| LOG_LEVEL | info | 'info' records what happened, 'debug' adds why |
| AUDIT_INTERVAL | 2 | seconds between library files audited;  0 disables the sweep |
| AUDIT_SWEEP_INTERVAL | 3600 | seconds between passes over the libraries |

Every one of these is echoed into the log and onto /api/status at startup, so what the container thinks it was configured with is always visible without exec-ing into it.

The environment is the deployment surface only.  OUTPUT_CODEC, CRF, TV_ENCODE_SD, MAX_JOBS, GPU_SLOTS, CPU_SLOTS, ENCODE_HEADROOM, ENCODE_THREADS, POLL_INTERVAL, MTIME_QUIET and GRAIN_THRESHOLD are not read from the environment;  each is a setting in the section below, and one left in the environment is logged as ignored at startup.

Every module logs what it does.  At the default 'info' the log records one line per meaningful action, naming the title, the stage and the outcome, and says why when something fails or degrades.  Set 'LOG_LEVEL=debug' to add the detail behind each of those lines:  command lines, per-gate comparisons, measured figures against their thresholds.  Logs go to stdout and to 'config/logs/procrustes.log', which rotates at 10 MiB with five older files kept, and the tail is served at /api/logs.

Six more are read directly by the modules that use them and are neither validated nor reported.  They exist to substitute a binary, not to configure the service:  FFPROBE, FFMPEG, MKVMERGE, MKVPROPEDIT, MKVEXTRACT and VAINFO.

Get RENDER_GID from the host that will run the container:

```
stat -c %g /dev/dri/renderD128
```

## Settings

Everything that is not a deployment detail is a setting:  stored in a 'settings' table in 'state.db', edited on the Application Settings page under the menu at the top right of the dashboard (the Access group on the User Settings page, and the Media standards group on the Media Standards page, instead), read by the pipeline at the point of use, and echoed into the log at startup, a stored value at 'info' with a mark and a default at 'debug'.  A setting nobody has changed is its default, and the defaults are the standards this pipeline was built on, so a fresh 'state.db' runs exactly as the reference configuration does.

Every setting under Encoding except the passthrough codec list and the Dolby Vision VBV figure has one value for movies and one for television, and so do the grain threshold and the display and runtime floors.  The rest are global.

| Group | Setting | Default | Meaning |
|---|---|---|---|
| TMDb | tmdb_api_key | unset | the TMDb API Key or API Read Access Token;  checked against TMDb on save, and nothing in the pipeline runs until it is set |
| Pipeline | max_jobs | 5 | assessment workers:  probe, screen, identify, compare and route, ahead of any encode |
| Pipeline | gpu_slots | 0 | GPU encode threads, QSV or VAAPI by the GPU found;  0 sends every encode to the CPU |
| Pipeline | cpu_slots | 2 | CPU encode threads, each at the encoder thread count divided by this;  two gain little except on SD |
| Pipeline | encode_headroom | 3.0 | multiple of source size that must be free in the encode area, beyond what running jobs are still owed, to admit a job |
| Pipeline | encode_threads | 0 | 0 autodetects from the cgroup CPU quota, or the host's core count without one |
| Pipeline | poll_interval | 15 | import watch interval in seconds;  the page refuses a value at or above mtime_quiet |
| Pipeline | mtime_quiet | 30 | seconds a file must be untouched before it counts as stable |
| Pipeline | job_reclaim_interval | 300 | seconds between passes that remove encode job directories no running title holds |
| Pipeline | retry_max_attempts | 6 | transient failures retried this many times before the title holds |
| Pipeline | retry_base_delay | 120 | seconds before the first retry, doubling each time |
| Encoding | output_codec | hevc / hevc | hevc or av1 |
| Encoding | encode_sd | off / off | on sends an SD source to the encoder instead of passing it through |
| Encoding | passthrough_codecs | hevc, av1 | source codecs never re-encoded |
| Encoding | x265_preset, x265_crf | slow, 18 | libx265 speed and quality |
| Encoding | x265_aq_mode, x265_aq_mode_film, x265_tune_film | 3, 4, grain | adaptive quantisation on a clean and on a grainy source, and the tune on a grainy one, passed to ffmpeg as '-tune' |
| Encoding | x265_psy_rd, x265_psy_rdoq, x265_deblock | 2.0, 1.0, -1,-1 | the rest of the x265 params string |
| Encoding | x265_pix_fmt | yuv420p10le | 10-bit output |
| Encoding | x265_extra_params | empty | appended verbatim to the params string |
| Encoding | x265_dv_vbv_kbps | 40000 | VBV pair on a Dolby Vision encode |
| Encoding | svtav1_preset, svtav1_crf, svtav1_params, svtav1_pix_fmt | 4, 24, tune=0:film-grain=8, yuv420p10le | libsvtav1 |
| Encoding | qsv_preset, qsv_global_quality | veryslow, 26 | av1_qsv |
| Encoding | hevc_devices | cpu | per kind;  cpu, gpu or both:  the pools an HEVC encode may run on |
| Encoding | hevc_qsv_preset, hevc_qsv_global_quality | veryslow, 22 | hevc_qsv;  the quality figure is not x265's CRF scale |
| Encoding | hevc_vaapi_qp | 22 | per kind;  constant QP for hevc_vaapi, unmeasured |
| Encoding | av1_vaapi_qp | 100 | per kind;  constant QP for av1_vaapi on the 0 to 255 AV1 scale, unmeasured |
| Probes | grain_threshold | 0.18 / 0.18 | denoise delta above which a source counts as grainy |
| Probes | grain_sample_seconds, grain_sample_position | 20, 0.45 | the sample the grain and field probes decode |
| Probes | grain_probe_crf, grain_probe_preset | 20, ultrafast | the two sample encodes the grain probe compares |
| Probes | field_telecine_share | 0.10 | share of repeated fields at which a source is telecined |
| Probes | crop_sample_count, crop_sample_seconds, crop_sample_attempts | 6, 2, 12 | cropdetect sampling |
| Probes | crop_black_level_factor, crop_black_level_cap | 1.5, 0.13 | the cropdetect limit from the measured black |
| Probes | crop_secondary_share | 0.06 | share of samples at which a second geometry is a variable aspect |
| Media standards | every rule | see Minimum Standards below | on the Media Standards page |
| Media standards | class_720_width, class_720_height | 1100, 700 | display width or height at which a file is at least 720p;  below every class it is SD |
| Media standards | class_1080_width, class_1080_height | 1600, 900 | the same for 1080p |
| Media standards | class_2160_width, class_2160_height | 3200, 1800 | the same for 2160p |
| Media standards | keep_langs | eng, en, und | audio and subtitle languages kept at ingest |
| Comparison | pixel_tolerance, bitrate_tolerance | 0.05, 0.25 | below these differences gates 2, 3 and 6 cast no vote |
| Comparison | codec_efficiency | h264 1.0, hevc 1.7, av1 2.2, vc1 0.9, mpeg4 0.7, mpeg2video 0.45 | bitrate weighting per codec |
| Comparison | edition_runtime_tolerance_s | 30 | runtime difference under which a name-claimed edition is the same cut |
| Matching | title_cutoff, contained_score | 0.82, 0.9 | the episode and search matcher's scores |
| Matching | max_range_span | 3 | widest 'E01-E03' range read as a range |
| Matching | range_duration_ratio | 1.8 | a single-numbered library episode this many times its season's median, with no next episode beside it, is listed as two episodes in one file |
| Matching | provider_throttle_s, provider_timeout_s | 0.25, 30 | spacing and timeout of TMDb requests |
| Access | auth_enabled | on | a login in front of every page and API route;  off opens both to anyone who can reach the port.  Written only from User Settings |
| Access | session_hours | 168 | hours a login stays valid;  signing out ends it sooner |

A change applies to the next title that reaches the stage reading it.  A title already routed keeps the encoder parameters it was routed with, stored in its decision and shown on its detail, so a queue does not change shape under a running configuration;  Retry re-assesses a title under the current settings.  A change to max_jobs, gpu_slots or cpu_slots resizes the pools live:  a pool grows at once, and a pool that shrinks lets its surplus thread finish the title it is on before it exits.  A worker thread that stops on an unexpected error is logged and started again on the next poll.

The page posts every changed value in one request and nothing is written unless every value is valid;  a rejected value is named beside its field.  'Reset' beside a stored value, or on a whole group, returns it to the default.

## Minimum Standards

Every column of the Library Quality Report can carry a rule, and the rules are the Media Standards page under the menu.  Each rule is one row:  what it measures, how the file's figure is compared with the standard (fixed per rule), the standard itself, and an Ignore box.  An ignored rule still has its figure measured and shown;  it only stops highlighting and gating.  Rules apply to movies and television alike, except the display and runtime floors, which are named rows per kind.

A rule is either repairable or not.  A repairable rule is one the pipeline corrects on the way through without an encode, so a library file that breaks it is red in the report and carries an Import action.  Every other rule is a standard:  a library file that breaks it is yellow, and a new arrival that breaks it holds at SCREENED, forceable like any other hold.

| Rule | Passes when | Default | Repairable | Gates imports |
|---|---|---|---|---|
| Movie display width, height | at least | 1920, 800 | no | yes |
| Episode display width, height | at least | 0, 0 (no floor) | no | yes |
| Movie runtime, Episode runtime | at least | 40, 15 min | no | yes |
| Missing from the end | at most | 5 s | no | yes |
| Longest gap | at most | 5 s | no | yes |
| Track shortfall | at most | 30 s | no | yes |
| Letterbox bars | at most | 20 px | no | measured after SCREENED, so in practice the report only |
| PAL speed-up | absent | | no | yes |
| Kept-language audio | present | | no | yes |
| Extras name | absent | | no | yes |
| SD, 720p, 1080p, 2160p video bitrate | at least | 1000, 2000, 4000, 8000 kbps | no | yes |
| File size | at most | 10 GB, ignored | no | yes |
| Episodes in file | absent | | no | library only |
| Dolby Vision record | absent | | no | no, held elsewhere |
| Container, foreign tracks, default audio, default non-forced and forced subtitles, subtitles named forced, video track language, tag structure, folder and file names, path component rules, segment title, HDR declaration | as the audit checks them | | yes | no |
| Statistics ratio floor, ceiling | above, at most | 0.5, 1.5 | yes | no |
| Every other report column | at least a number, or is a value | none, ignored | no | yes, once switched on |

Missing from the end, longest gap and track shortfall catch an incomplete arrival.  The first is how far the last packet falls short of the duration the container states, the second the longest stretch without a packet inside the video or a kept audio track, and the third how late one of those tracks starts, or how early it ends, against the others.  They are measured on arrivals only, so their columns are blank in the report.  A truncated AVI or TS states no duration of its own and passes the first.

The bitrate is the video track's own, measured from its packets on an arrival and read from its statistics tags in the report, weighted by 'codec_efficiency' into h264 terms, so one set of floors covers every codec;  the floors are rules of thumb and unmeasured.  A file's resolution class is the highest class whose width or height it reaches, so a 1920x800 scope master is 1080p by width and a 1440x1080 4:3 master is 1080p by height.  The same classes decide SD for the encoder router and the SDR colour stamp.

## The encoder router

Evaluated in order, first match wins.

```
1  source codec is in passthrough_codecs   PASSTHROUGH
2  SD source and encode_sd is off          PASSTHROUGH
3  Dolby Vision RPU present                libx265    on any setting
4  output_codec av1 and grainy             libsvtav1  CPU
5  output_codec av1                        av1_qsv or av1_vaapi    GPU
6  grainy                                  libx265 aq-mode=4 -tune grain, or hevc_qsv or hevc_vaapi per hevc_devices
7  otherwise                               libx265 aq-mode=3, or hevc_qsv or hevc_vaapi per hevc_devices
```

Gates 6 and 7 route to a pool rather than to one encoder.  'hevc_devices', per kind, is 'cpu' (libx265, the default), 'gpu' (hevc_qsv or hevc_vaapi on the media engine) or 'both':  a 'both' title is eligible for either pool, whichever thread is free first claims it, and that pool's encoder is bound at the claim, so a CPU and a GPU encode of HEVC run side by side and the queue drains at the sum of their rates.  The title's tile reads 'libx265 on cpu or hevc_qsv on gpu' until it is claimed and the encoder that ran afterwards.  A Dolby Vision title is eligible for the CPU alone.  The GPU output is the same HEVC Main 10 stream at the same geometry;  it is larger for the same picture, because the fixed-function encoder searches less per block than x265 does, and 'hevc_qsv_global_quality' or 'hevc_vaapi_qp' is the setting that prices that trade.  A GPU encode keeps the filter chain it built for the first frame:  a source whose colour tags change partway through encodes normally, and one whose frame size, pixel format or aspect ratio changes partway through is not handled on the GPU path.

x265 is the default because no Apple TV decodes AV1 in hardware.  AV1 is fully built and selectable per kind on the settings page, but the calibration batch has not been run, so the AV1 rate control values are starting points rather than settled ones.

Gate 3 exists because an AV1 re-encode discards the Dolby Vision RPU.  Those titles always take the x265 path, on any setting.

An HDR source that reaches an encoder carries its colour, mastering display and content light level into the x265 params, and a Dolby Vision source carries its RPU through with ffmpeg's native '-dolbyvision' and a VBV pair, no extraction tool involved.  In practice neither happens:  HDR and Dolby Vision material is HEVC, and gate 1 passes it through untouched.

The GPU encoder is QSV or VAAPI, chosen at startup.  'vainfo' reports the driver and whether VAProfileAV1Profile0 and VAProfileHEVCMain10 carry an encode entrypoint;  on Intel's iHD driver a two-frame QSV test encode decides whether oneVPL drives the GPU, and a GPU it does not drive, or any other driver, takes VAAPI.  A GPU that offers only the low-power entrypoint for a codec is encoded with '-low_power 1'.

Gate 5 is the one that can produce an encoder the table does not name.  A failed probe does not crash the container, it marks the GPU degraded, gate 5 then routes to libsvtav1 on the CPU, and gates 6 and 7 fall back to the CPU when the HEVC profile is missing.  'gpu_slots' at 0, the default, has the same effect, with the router note saying so.  A title routed while 'gpu_slots' was above 0 keeps its GPU decision after the slots go to 0, and waits until they rise or it is retried.  At the hevc default a degraded GPU changes nothing at all, which is the point:  the GPU cannot break the pipeline.  Every encode logs which encoder actually ran, so a GPU that has quietly stopped being used is visible rather than silent.

SD is the resolution class below 720p on the Media Standards page:  a display width under 'class_720_width' and a display height under 'class_720_height', computed from width times SAR over height, so an anamorphic PAL DVD rip is classified on what it actually displays rather than on its stored dimensions, and a 720p source wider than 16:9 is HD.

Passthrough means no video re-encode.  It does not mean no processing.  A passthrough title is still remuxed to Matroska, language stripped, flag corrected, tagged and given track statistics.  An SD AVI rip arriving in 'complete/' still as an .avi would be a bug.

Grain is detected automatically, by encoding a 20 second sample twice, once clean and once through a light denoise, and comparing the two sizes.  The ratio is logged for every title so a bad threshold is visible rather than silent.  An 'encode.job' sidecar overrides it.  It is read from the directory holding the source rather than from a per-title path, so one file governs every source alongside it:  convenient for a season, surprising for a mixed drop.  Its values are stored on each title when the title is detected, and again whenever the file is beside the source at routing, so they hold across every hold, retry and force.  The file itself stays while its folder holds a video and goes to '.quarantine' with the other non-video files once it does not.

```
film=1                  force the grain path, film=0 forces the clean path
codec=av1               per-title output codec
crf=17                  per-title quality target
crop=1920:804:0:138     skip cropdetect and use this
fields=telecine         skip the field probe;  progressive, interlaced or telecine
```

Every encoder-bound title is also classified as progressive, interlaced or telecined from an 'idet' pass over the same sample, and the command carries 'bwdif' or an inverse-telecine chain ahead of the crop when it needs one.  Cropdetect takes six samples across the file, measures the black level, rejects implausible samples and records a second aspect ratio when a film changes shape.

## Comparison gates

Before any encode, an arrival is compared against whatever 'complete/' and the library already hold, 'complete/' first because what is waiting to be promoted is the best copy known.  Every incumbent found is compared, and the arrival must win against each.  An incumbent is found by the provider ids in its folder name, or failing that by 'Title (Year)' or 'Show (Year)';  a folder whose ids name a different record is never one, so two shows that share a name are not compared.  Within a show the episode is found by the code parsed from each file name, never by a substring, so 'S01E10' does not match 'S01E100', and a two-episode file is the incumbent of either of its episodes.  Eight gates, in order:

```
1  HDR or Dolby Vision present    losing it is never an upgrade
2  display pixel count            width * SAR / height, never stored dimensions
3  baked-in letterbox             larger real picture area wins
4  audio maximum channel count    5.1 beats 2.0
5  bit depth                      10-bit beats 8-bit
6  video bitrate                  weighted for codec efficiency
7  forced subtitle track          a kept-language track flagged or named forced
8  source pedigree                remux > encode > web, tiebreak only
```

Every gate is evaluated and the votes are tallied.  The first difference does not decide.  Every vote a win and the title proceeds to the encode.  Every vote a loss and it goes to quarantine with no encode spent on it.  Votes in both directions go to hold, behind the Compare button, and so does a pair on which no gate voted at all.  Nothing resolves a split verdict automatically, because there is no correct automatic answer for a file that is better in one respect and worse in another.  The two exits from that hold are Force through and Discard, and both are yours.

Gate 1 is asymmetric and is the only short circuit.  An arrival that lacks HDR or Dolby Vision the incumbent carries is an immediate loss and no further gate runs.  An arrival that gains it casts an ordinary win vote and can be contradicted into review.

Gate 2 defers to gate 3 whenever either side carries baked-in bars, because display pixel count counts black as picture.  A correctly cropped 1920x800 arrival and an incumbent stored 1920x1080 with 280 px of bars hold identical real picture, and gate 2 on its own would decide that on a margin that is entirely black.

Gate 6 is comparative and sets no floor;  the floors are the per-class bitrate rules under Minimum Standards, on the same weighted figure.  The figure is the video track's own, measured from its packets on both sides, because the statistics tags of a re-encoded release often still describe its source.  Raw figures are weighted by codec first, h264 at 1.0, HEVC at 1.7 and AV1 at 2.2, because without the weighting the gate systematically favours the less efficient codec:  a surviving h264 source would rate above the HEVC this pipeline produced from it, and the pipeline would quarantine its own output.  The Compare table shows both figures in kbps:  'video bitrate' is the raw figure and carries no gate, and 'weighted video bitrate' directly beneath it is the figure gate 6 votes on.

Gate 7 counts subtitle tracks in a kept language that carry the forced flag or are named forced, the track that translates non-English dialogue on screen.  A file that carries one where the other side has none wins the vote;  the count is taken before the language strip, and only kept languages count, so a foreign forced track that the strip is about to drop cannot win it.

Gate 8 is a tiebreak rather than a vote.  Pedigree is inferred from release naming, which is exactly the kind of signal the rest of this pipeline distrusts, so it is consulted only when no measurable gate voted and it is marked as a weak signal when it decides.

Gates 2, 3 and 6 need both sides to be measurable.  Where one side is missing, the gate casts no vote and the skip is recorded rather than counted as a tie.  The tolerances are 5 percent on pixel count and 25 percent on bitrate;  the bitrate figure is a starting point and has not been calibrated.

The table behind the Compare button carries every attribute the pipeline measured, not only the eight it gates on.  A row that differs with no gate against it is marked as such, and that is the row worth looking at:  it is where the pipeline saw a difference and had no rule for it.

A library incumbent is read, compared against and left alone.  Nothing in the container writes to a library.  An incumbent in 'complete/' that loses is retired to 'complete/.quarantine' when the winner publishes, its record marked as superseded by the winner, so one folder never holds two copies of one cut.

Two arrivals of one title in the same batch never both encode.  The later one still compares against the incumbent, then against the earlier arrival's own file, and holds at COMPARED naming the earlier, its stage and the pair verdict;  its detail carries Compare for the incumbent table and Compare sibling for the pair.  The pair verdict decides nothing on its own.  Discard one, Retry the other, and the survivor runs against the incumbent alone, or against the other's published output in 'complete/' if it went through.

HDR is compared on presence at gate 1, and on declaration in the table.  A Matroska file states its mastering display and content light level twice, in the bitstream as SEI and in the container's Colour element, and the two can disagree:  an HDR title commonly carries the metadata in the bitstream while declaring none of it in the container.  The same holds for the color primaries, transfer and matrix, where a mislabeled container can make an HDR title read as SDR.  The pipeline probes both surfaces and believes the bitstream, repairs a container that under-declares or contradicts its own bitstream with a header edit on the way through, and holds any title whose output declares less than its source carried.  A content light level of zero and zero, an encoder's way of saying not indicated, is written like any other and read back through mkvmerge, because ffprobe reports a Matroska content light element only when both values are non-zero.  The declaration rows appear in the Compare table without a gate number, so a difference there is one of the marked rows worth looking at rather than a vote.

## Identification and the internet

A provider ID is never guessed.  TMDb is the one provider, matching Jellyfin's default:  identities, ids, release years, episode numbers and titles and cover art all come from its API, in English.  It needs a TMDb API key, the API Key or the API Read Access Token from a TMDb account's API page, entered in the TMDb group at the top of the Application Settings page;  the key is checked against TMDb when it is saved, and until one is set nothing moves:  no arrival is detected, no title is assessed or encoded, the library audit waits, held titles take no decision, and the dashboard shows 'NO TMDB KEY' in red, a link to the key field.  The key is sent with each request and never written into the cache or the log.  Movies use tmdbid and imdbid;  television uses tvdbid and tmdbid, the tvdb id being TMDb's own mapping, so the folder names keep the form below.  Every answer is cached on disk under 'config/cache', which is consulted before any request is made.

A name with no year that resolves to two TMDb records at the same score, an original and a remake sharing one title, holds with both listed rather than taking the first;  a year in the name settles it.  Every probed file also records its OpenSubtitles hash, for a lookup by hand;  the pipeline does not query the service.

A file that has already been through this pipeline, or that came back out of a library, states what it is:  embedded tags, ids in the filename, ids in the folder, ids in the library folder a repair copy came from, the segment title and the cleaned filename are every one consulted.  Television runs the same ladder in the same shape, with the COLLECTION block, the show folder and the origin folder beside the show name.  A fresh disc rip has none of those, so for that case the filename is all there is.  Every source that resolves to a complete identity casts a vote:  one vote is enough, agreement is recorded, and sources that name different films hold the title with each one listed for the operator to pick from.  Sources that carry provider ids outrank the name searches:  when every id source that resolved names one film, a name search that reached another does not vote.  A source that resolves to an entity with no provider ids, a segment title a release group filled with its own name for instance, is listed but never outvotes a source that resolved properly.

An id found on any of those rungs is a pointer, not an identity.  It is looked up on TMDb, by its TMDB id or through TMDb's find by IMDb or tvdb id, and the record supplies the title, the year and the other ids.  Nothing on disk becomes a tag:  a folder written before the naming rules changed, or a tag block written by an earlier tool in filename form, is corrected to the provider's title on the way through.  An identity that is still missing a field holds with the field named rather than publishing a folder with 'None' in it.  A record TMDb lists with no release date has no year and never takes the one in the file name, so an unreleased namesake cannot tie with the film the name means;  when it is the only match the title holds, and Enter manually is the way on.

A filename has already lost the provider's punctuation, so a search is matched under the naming rules rather than by string:  every candidate's title, original title and English-market alternative titles are put through the same transform the filename went through, a hit must clear 'title_cutoff', and a candidate whose release year is more than a year from the name's is skipped.  A title whose provider form carries a colon resolves from its filename form.

An abbreviation in a name is read, and if need be dropped.  A word the vendored Moby word list does not carry, 'LOTR' for instance, is tried as the initials of a run of words in each candidate's title, so 'LOTR The Return Of The King' matches 'Lord of the Rings: The Return of the King'.  When the name as read finds nothing complete, it is searched again with its leading abbreviations removed.  That search counts a name equal to the part of a title after its colon or dash as a full match, and takes only a record whose title spells every removed word as initials:  'LOTR The Return Of The King' finds the 2003 film with or without a year, and never the 1980 animated film.  A leading word that spells nothing leaves the title held for the operator.

Episodes are matched by title against the provider's list and the SNNENN is derived from the match, never read out of the source filename.  A leading 'The' is ignored on both sides, in episode titles and in movie and show names alike.  Release groups renumber when they collapse a two-part episode into one file, and everything after it silently shifts.  The release tag and group suffix are stripped first and the title is also read up to its first release token, so a title followed by a bracketed resolution, codec and group name still matches, a bare 'Part 2' or '(2)' lands on its own half of a two-parter even when unlisted release fields follow it, a catalogue title that starts the file's title matches by containment when it covers at least half the title's words, sits on the file's own number, or the file's own number points at a title sharing no word with it, the segment title is tried when the file name fails, then the title with the show's name removed from its front ('The Family Guy 100th Episode Special'), and a fuzzy fallback covers the typos scene filenames carry.  A file matching neither exactly nor fuzzily falls back to source numbering with a warning, taking the episode title from the provider's entry for that number rather than from the file name, and a title that cannot be identified at all holds.

A file with no SxxEyy can carry its season and episode as one bare number:  'Family Guy - 319 - Title.avi' or 'Family.Guy.319.Title.avi' is S03E19, and 'Season 10/1003 - Title.mkv' is S10E03 when the number's leading digits match the season folder.  Such a number is only a fallback like any other, and a guarded one:  a number that starts the name, follows a resolution or codec, reads as a year, or is followed by a year is not taken, so 'Fahrenheit 451 (2018)' stays a movie.  When no title matches and the provider does not list the bare number, the title holds at identification naming the show and the number, and Enter manually is the way on.  A file named only by number with no show name anywhere needs its show folder named with its ids, 'King of the Hill [tmdbid-2122]/Season 05/504 - Title.mkv';  without it the title holds, since a 'Season NN' folder is never read as a show name.

Every answer is cached without expiry, an empty search result included, so a title held for an unresolvable name would hold again identically on any requeue.  A title that does not resolve is therefore looked up once more past the cache before it holds, and Retry on any other hold asks the providers again the same way.  An episode list is read again past the cache as well, before an episode whose title matched nothing is numbered from its file name:  the series record, then every season whose episode count has changed and the season the file names, so an episode TMDb added or retitled after the first lookup is found.

There is no offline mode, and this is the one that reads as a hang.  A container with no outbound access cannot identify anything, so every title holds with an exponential backoff, 'retry_base_delay' seconds doubling on each of 'retry_max_attempts' tries, and then waits for a person:  only a hold still inside its backoff releases itself, and Retry, Force through or Identify and Retry start the count again.  That is the intended behaviour rather than a fault, but it is worth knowing before pointing this at an isolated network.

A title that cannot be identified holds, and nothing carries it past identification without an identity:  Retry and Force through are not offered.  Its detail shows the best match, the complete identity the pipeline thinks it is, or every one when several tie, which can be none at all, and a form to enter the identity by hand, with one button, Identify and Retry, which pins the identity and requeues the title with every later gate still in force, so a title already in 'complete/' or the library is compared against it.  A movie entered by hand needs a title and a year, a show its name, year, season, episode and episode title;  the ids are optional, nothing is read from the file name, and the names drop what was not entered:  'Title (2006)/Title (2006).mkv', or 'Title (2006) [tmdbid-123]/Title (2006).mkv' with a TMDB id.

Cover art is a by-product of the same lookup.  The poster is the TMDb record's own artwork at 342 pixels wide, read from the record the identification already fetched.  Posters are cached under 'config/cache/posters' and served from '/api/poster/<hash>', keyed on the artwork URL rather than the title so a long browser cache header stays honest across a store wipe, and the browser never contacts an image CDN and the dashboard renders on a LAN with no internet once a poster is cached.  A fetch that fails serves 404 and the tile falls back to text;  artwork is never allowed to become a failure the pipeline notices.

## Library audit and the Library Quality Report

A background sweep over the mounted libraries, measuring every file and checking it for every deviation the passthrough path already corrects:  a container that is not Matroska, foreign tracks, wrong default flags including a forced subtitle track with no default, a subtitle track named forced without the forced flag, a missing or flattened tag block, a folder or file name that differs from what the tag block would produce, a path component that breaks a naming rule, a wrong segment title, missing statistics, and an HDR declaration or color values that fall short of or contradict the bitstream.  The names are built from the tag block by the same functions the publish step uses, so a folder that predates the current transform, a show folder carrying the wrong ids, an unpadded season folder and a mis-numbered file all break the names rule;  a tag that is itself wrong, with names that agree with it, is not, because the audit never consults a provider.  Resolution, bit depth, codec and letterbox are never repairable;  they are measured, and judged against the Minimum Standards in the report.  The sweep does not read a file's packets, so the bitrate, frame count and duration in the report are the ones the file states.  One row is a listing rather than a defect:  a single-numbered episode with no next episode beside it and a video duration at least 'range_duration_ratio' times its season's median is reported as two episodes in one file, with the range name the pipeline would give it, and carries no Import action.

It is throttled at AUDIT_INTERVAL seconds per file and skips files whose size and modification time it has already seen and whose stored measurement is complete, so a first pass over a few thousand files takes a couple of hours and a repeat pass takes seconds.  A file on a 16:9 or 4:3 frame also gets a cropdetect pass for its baked-in bars.  A change to the rules needs no rescan, because the report applies them when it is loaded, and the count of findings on the dashboard is the same judgment:  the number of files breaking a rule that is not ignored, under the settings as they stand;  a change to what the audit checks does, and 'Rescan Entire Library' on the report wipes every stored result and runs a first pass again.  'Scan for New Content' starts a pass at once, which assesses new and changed files and forgets removed ones.  It never starts when no library is mounted.

The Library Quality Report is its own page, from the 'Library Quality Report' button in the dashboard's lower-right corner.  One row per library file, titled from its tag block, then every measured attribute:  the comparison gates' attributes in gate order, the video bitrate with its codec-weighted figure, bits per pixel, resolution class and floor, runtime and size, the repair checks, and the rest of what the comparison measures.  Every column sorts on a click of its heading and filters from the row beneath it:  less than, greater than or equal to on a number, contains on text, yes or no on a flag, and the toolbar filters by severity.  The table scrolls both ways with its headings and the title column held in place.  A row that breaks a repairable rule is red and one that breaks only a standard is yellow, with the cells that broke a rule marked in the same colour;  hovering the broken-rules column lists why.  Clicking a row opens the audit's check table beneath it, with the Import action on a red row.

Repair is by running the file through the pipeline.  A red row carries an Import action that copies the library file into 'import/', after which the ordinary chain remuxes, strips, repairs, tags and verifies it and leaves the result in 'complete/' for you to move into the library by hand.  A copied title skips the comparison against the file it came from and nothing else.  The copy refuses when the root lacks the space, when the name is already in 'import/', or while a title for that file is in the pipeline, which includes a published copy you have not yet moved into the library.  The copy runs in the background with GB copied of the total in the row's detail, and once it is in 'import/' the detail reads In pipeline with the title's stage, until the repaired file is in the library and the next audit pass clears its red.

## One instance at a time

The container takes an exclusive 'flock' on MEDIA_CONFIG/procrustes.lock at startup.  A second instance pointed at the same mounts waits for the first to exit rather than running alongside it, because two instances would sweep each other's encode area and could publish the same title twice.  The kernel releases the lock if the holder is killed, so a hard kill needs no manual cleanup.

An encode job directory lives only while a running title holds it.  Anything else in the encode area, a failed or held title's directory or one whose title was forgotten, is removed at startup and every 'job_reclaim_interval' seconds, and each removal is logged with its size.  The owner is tracked inside the process rather than by PID, because the supervisor has the same PID on every container start.

Stopping the container terminates a running encode and leaves its title where it was:  nothing moves to 'hold/', no retry is counted, and the title resumes at its stored stage on the next start, re-staging from the source.

## Web UI

HTTPS only, on WEB_PORT, which defaults to 443.  There is no HTTP listener and no redirect.  A certificate and key mounted at '/certs' are used as supplied;  if one of the two is missing or the pair does not load, the container logs the reason and exits rather than starting without TLS.  With nothing mounted the container generates a self-signed pair under 'config/tls/', issued for the names in TLS_HOSTNAMES and valid for 397 days, logs its SHA-256 fingerprint at startup, and regenerates it at a start within 30 days of its expiry or when TLS_HOSTNAMES changes.  A connection that does not complete its TLS handshake within 10 seconds is dropped, and an idle one after 60.  A request that fails inside the server answers 500 with a JSON error and the traceback in the log, and a POST body over 1 MiB answers 413.

A login in front of everything.  The first visit to a fresh store asks 'Require Authentication?'.  No opens the dashboard and the API to anyone who can reach the port, marked by an 'AUTH OFF' pill in the header and a warning at startup;  Yes takes a username and an authentication method and creates the first account.  Three methods per user:  password only, OTP only (a Google Authenticator or any RFC 6238 app, enrolled from a QR code or the secret typed by hand), or MFA with both.  Passwords are argon2id;  a code is accepted once;  five failures in fifteen minutes lock the username and the address for the rest of the window.  The switch, the session lifetime, the login mode, the password, the authenticator and the user list are all on the User Settings page under the menu.  Without a session every '/api/' route but the five marked open below answers 401 and every page shows the login form;  the favicon and the two shared page assets are served to anyone;  the session cookie is Secure, HttpOnly and SameSite=Strict.

```
GET  /                            dashboard, or the login form without a session
GET  /settings                    Application Settings, likewise
GET  /standards                   Media Standards, likewise
GET  /report                      the Library Quality Report, likewise
GET  /account                     User Settings, likewise
GET  /favicon.ico                 the icon, served to anyone
GET  /static/common.js            the script the signed-in pages share, served to anyone
GET  /static/common.css           the stylesheet the signed-in pages share, served to anyone
GET  /api/health                  open:  {ok, version}, the only status readable without a session;  the Docker healthcheck
GET  /api/login                   open:  {enabled, setup}, whether authentication is on and whether the first account is still to be created
POST /api/setup                   open, first run only:  {"require": false} switches authentication off;
                                  {"require": true, username, mode, password, secret, code} creates the first account and signs in
POST /api/setup/totp              open, first run only:  {username} returns {secret, uri, qr} for the enrolment
POST /api/login                   open:  {username, password, code};  401 on any failure, 429 with Retry-After when locked out
POST /api/logout                  ends the session
GET  /api/account                 {enabled, username, mode, has_password, totp_enrolled, totp_pending, modes, users}
POST /api/account/auth            {enabled, password | code};  the only writer of auth_enabled, a factor needed to turn it off
POST /api/account/mode            {mode, password | code}
POST /api/account/password        {current | code, new};  other sessions are signed out
POST /api/account/totp/enrol      returns {secret, uri, qr};  nothing is enabled until confirmed
POST /api/account/totp/confirm    {code}
POST /api/account/totp/disable    {password | code};  refused while the login mode needs it
POST /api/users                   {username, password} adds a user in password mode
POST /api/users/<name>/delete     refuses the caller's own account, so one account always remains
GET  /api/status                  version, config, GPU state, encode space, stage counts, the depth of
                                  the assessment queue and each encoder pool's queue, active
                                  threads per pool, uptime, audit status, whether authentication is
                                  on and who is signed in, and for every running encode its frame,
                                  total_frames, fps and eta_s, and free space per mounted library
GET  /api/titles                  up to 1000 titles, newest updated_at first, each with its queue_position,
                                  processing_position, locked and slot;  light rows, without the probe, the
                                  comparison tables, the candidates and the output probe
POST /api/queue                   {"order": [{"id": n} | {"show": name}, ...]}, the whole unlocked queue in the
                                  order wanted;  400 when it omits a queued title, repeats one, or names
                                  one a worker is on
GET  /api/titles/<id>             one title with its stage history and comparison table
GET  /api/held                    the decision queue, up to 1000 held and 1000 failed titles together
GET  /api/poster/<hash>           cached cover art by the 'poster' hash on a title, 404 when there is none
GET  /api/logs                    log tail
GET  /api/settings                every setting with its value, default and source, grouped, plus the pool targets
POST /api/settings                {"set": {key: value}} and/or {"reset": [keys]};  400 with {"errors": {key: why}} writes nothing
GET  /api/report                  sweep status, the rules, the columns and one row per library file with its
                                  values, broken rules, severity, check table and import state
POST /api/audit                   scan for new content now;  {"rescan": true} wipes every stored result first
POST /api/audit/<id>/import       copy that file into import/ for repair, in the background
POST /api/held/<id>/decision      {"action": "retry" | "keep" | "override" | "discard" | "forget" | "identify"};
                                  identify takes {match, tmdb, imdb | tvdb, year} for a best match, or
                                  {name, year} and for television {season, episode, episode_title} for a manual identity
```

The header on every page carries two groups of pills.  Left, after the page name:  the output codec per kind, the GPU state, free space in the encode area, whether a library is mounted, and free space on the movie library and the TV library, each shown only while that library is mounted.  Right, beside the menu button:  DRY RUN while DRY_RUN is set, NO TMDB KEY on the dashboard while no key is saved, in red and linking to the key field at the top of Application Settings, and AUTH OFF while authentication is off.  A size on a page is whole GB, rounded down.  The menu behind the hamburger carries Application Settings, User Settings, Media Standards and Sign out;  each page's menu links the others.

User Settings opens with the Access group:  the authentication switch, which asks for the current password or a fresh code before it turns off, and the session lifetime.  Below it, for the signed-in account:  the login mode as three options with any option the account cannot satisfy yet greyed out and the reason beside it, a password change, the authenticator with Enrol (a QR code and the secret as text, confirmed by the first code) or Remove, and the user list with Add and Remove.

The dashboard is a pipeline rather than a table.  Queue on the left, Processing and Held as the two parallel paths out of it, Ready to promote on the right, and the lower right corner:  the Library Quality Report button, with a scanning line beneath it while a pass runs, then the quarantined files and failed jobs counters.  Each title is a cover art tile;  a title that has not been identified yet, or that was held before identification, shows its filename on the same footprint instead.  Every title is in exactly one box.  A season of television collapses to one tile per show with an episode count, and clicking it lists the episodes, except in Processing, where each episode has its own tile.

Processing holds every title a worker is on, from probing and identifying through copying, remuxing, encoding and verifying to cleanup, in the order the workers took them.  Each tile shows the step it is on, such as identifying, copying, remuxing, tagging, detecting crop or publishing, in place of the last stage it completed;  a copy carries a bar of the bytes written against the total and an encode its frames and ETA.  A title leaves Processing for Held or Ready to promote once its worker lets go of it.

The Queue holds the titles waiting for a worker and reads in processing order, left to right then down.  Every tile carries its position number, a show's tile the range its episodes occupy, and can be dragged into a new place;  the order is saved when the tile is dropped and every worker takes its next title from it.  A show moves as a block and its queued episodes stay together.  A new arrival, and a title returning through Retry or Force through, joins the back.

Clicking any tile opens its detail:  stage, provider ids, every reason it stopped where it did, both paths, and the full stage history.  A title held for a transient failure shows 'retrying in N min' as its stage until its backoff expires.  A held title's detail carries Retry, Force through and Discard, and one held at identification carries the best match, manual entry, Identify and Retry, and Discard;  a failed title's carries Retry and Discard, with a line saying why Force cannot apply.  The two counters are clickable and list what is in them.

A television tile opens the episode list instead.  Every row carries the same decisions as a tile, and the header carries them for the whole season at once, so clearing a held season is one action rather than one per episode.  A season action closes the list, because there is nothing left in it to show.

Where a title was compared against an incumbent, the detail shows a Compare button, and where it was held behind an earlier arrival of the same title a Compare sibling button beside it, the same table with the other arrival in the second column.  It opens a table of every attribute the pipeline measured on both files, side by side, with the published output as a third column once it exists.  Rows that a comparison gate acted on carry their gate number, every row whose gate cast a vote is marked, and a row that differs without any gate acting on it is marked too:  that is the case worth looking at, because the pipeline saw a difference and had no rule for it.

## Build and validate

While writing code, validate the code itself:

```
python3 -m compileall -q app
python3 -c "import app.main"
python3 -m app.check_names
```

That is the whole of local validation.  The second needs 'argon2-cffi' and 'qrcode' importable on the workstation, the two modules 'app/auth.py' imports;  a scratch venv with 'pip install argon2-cffi qrcode' is enough.  The third reports any name a function loads that its module never defines, which the first two cannot see.  None of the commands executes a pipeline stage, touches a file or opens a socket.  There is no local test suite:  a workstation and this container are different environments, so functionality is validated in the container and nowhere else.

```
docker build -t procrustes:local .
```

The image build fails if ffmpeg lacks libx265, libsvtav1, av1_qsv, hevc_qsv, av1_vaapi or hevc_vaapi, if its libx265 wrapper has no '-dolbyvision' option, if 'argon2' or 'qrcode' does not import, or if the image's openssl cannot generate and load the self-signed certificate the listener falls back to.  Those checks are deliberate:  they stop the image shipping while claiming encoders or capabilities it does not have.  If one ever fails, change where ffmpeg comes from rather than deleting the check.  The escalation is a pinned ffmpeg from Alpine's edge community repository.

The image is the latest Alpine, everything from Alpine's own repositories, including the two Python modules the login uses, 'py3-argon2-cffi' and 'py3-qrcode';  the build gate asserts both import.  Those two are the only third-party Python code in the image, and the CI validate job installs the same two from PyPI so 'import app.main' runs on a bare runner.  The image is tagged with the version in 'app/__init__.py' on the first build of that version.

Functionality is validated against the built container by hand, measuring outcome:  files, filenames, tag blocks, track lists, API responses, exit codes and health state.

Run it against a throwaway tree first:

```
docker run --rm -e PUID=1000 -e PGID=1000 -e DRY_RUN=1 \
  -e LOG_LEVEL=info \
  -v /tmp/testtree:/media \
  -p 443:443 procrustes:local
```

One root mount, deliberately.  'import', 'complete', 'complete/.quarantine' and 'hold' are created underneath it at startup, and a move between two of them is then a rename rather than a copy.  Mounting them individually turns every one of those moves into a copy at best;  at worst 'rename' refuses outright with EXDEV, because Linux will not rename across two mount points even when both sides are the same device.

DRY_RUN logs every intended move, encode and quarantine and performs none of them.

## Deploying

Three routes, one container.  Every example below uses the same values:  host port 1491 to container port 443, PUID 99 and PGID 100, and the container paths '/media', '/encode', '/config', '/library/movies' and '/library/tv'.  Replace each '/path/to/...' with a host path and change any value to suit the host.  None of them uses a GPU;  the GPU section below adds one.

No route sets a CPU or memory limit, so the container uses every core and all the memory of the host, and the encoder thread count is the host's core count.  To limit it, add '--cpus=N --memory=Ng' to Extra Parameters on Unraid, the same two flags to 'docker run', or 'cpus:' and 'mem_limit:' to the compose service;  the encoder thread count then follows the CPU limit.  'encode_threads' on Application Settings sets the thread count directly under any limit.

CI builds and publishes the image on a push to main that changes the container (the 'app' package, the icon, 'entrypoint.sh', 'Dockerfile' or '.dockerignore'), and on a manual run from the Actions tab.  The image is 'linux/amd64'.

### Docker Compose

```yaml
services:
  procrustes:
    container_name: procrustes
    image: ghcr.io/vhye76/procrustes:latest
    restart: unless-stopped
    environment:
      PUID: 99
      PGID: 100
      MEDIA_ENCODE: /encode
      MEDIA_CONFIG: /config
      LIBRARY_MOVIES: /library/movies
      LIBRARY_TV: /library/tv
      TLS_HOSTNAMES: localhost,127.0.0.1,myserver,192.168.1.10
      DRY_RUN: 0
      LOG_LEVEL: info
    volumes:
      - /path/to/media:/media
      - /path/to/fast/encode:/encode
      - /path/to/appdata/procrustes:/config
      - /path/to/movies:/library/movies:ro
      - /path/to/tv:/library/tv:ro
      #----- - /path/to/certs:/certs:ro
    ports:
      - "1491:443"
    logging:
      driver: json-file
      options:
        max-size: 50m
        max-file: "3"
```

```
docker compose up -d
```

The repository's own 'docker-compose.yml' is the same container with its host paths read from a '.env' file:  copy '.env.example' to '.env', fill it in, and run the same command.

### docker run

```
docker run -d \
  --name procrustes \
  --restart unless-stopped \
  -e PUID=99 \
  -e PGID=100 \
  -e MEDIA_ENCODE=/encode \
  -e MEDIA_CONFIG=/config \
  -e LIBRARY_MOVIES=/library/movies \
  -e LIBRARY_TV=/library/tv \
  -e TLS_HOSTNAMES=localhost,127.0.0.1,myserver,192.168.1.10 \
  -e DRY_RUN=0 \
  -e LOG_LEVEL=info \
  -v /path/to/media:/media \
  -v /path/to/fast/encode:/encode \
  -v /path/to/appdata/procrustes:/config \
  -v /path/to/movies:/library/movies:ro \
  -v /path/to/tv:/library/tv:ro \
  -p 1491:443 \
  ghcr.io/vhye76/procrustes:latest
```

### Rules for every route

- The media root is one mount.  'import', 'complete', 'complete/.quarantine' and 'hold' are created inside it, so every move between them is a rename.
- The encode and config mounts go with MEDIA_ENCODE and MEDIA_CONFIG:  keep both or remove both.  Removed, each is created inside the media root.  Config holds the database and has to be persistent.
- A library is optional.  To leave one out, remove both its mount and its LIBRARY_* line;  a LIBRARY_* line naming a path that is not mounted stops the container at startup.  Without a library every arrival is treated as new.
- Libraries are mounted read only.  Nothing is ever written to them;  finished titles wait in 'complete/' for you to move them.
- TLS_HOSTNAMES lists the names and addresses you browse to, so the generated certificate carries them.  To use your own certificate, mount a folder at '/certs' holding 'fullchain.pem' and 'privkey.pem', or set TLS_CERT_FILE and TLS_KEY_FILE to its file names.
- Set DRY_RUN to 1 to watch what the pipeline would do without moving, encoding or quarantining anything.

### GPU

GPU encoding is off by default and optional.  Intel and AMD GPUs are supported through QSV or VAAPI;  NVIDIA is not.

```
Intel Arc, Core Ultra iGPU          QSV      hevc_qsv, av1_qsv
Intel 11th to 14th gen iGPU, DG1    QSV      hevc_qsv
Intel 7th to 10th gen iGPU          VAAPI    hevc_vaapi
Intel 6th gen and earlier           none     CPU, no HEVC Main 10 encode in hardware
AMD discrete and APU                VAAPI    hevc_vaapi, and av1_vaapi where the GPU encodes AV1
NVIDIA                              none     CPU, not supported
```

The table is what each family is expected to offer;  the startup probe decides on each host from what the driver reports, and the GPU pill in the header shows the result, with the backend and driver in its tooltip.  ONLY INTEL ARC IS TESTED.  Results on any other GPU, working or not, are welcome at https://github.com/Vhye76/procrustes/issues, with the GPU model and the 'gpu' line from the startup log.

The host has to have the GPU's render node, '/dev/dri/renderD128' for the first GPU.  Find the group that owns it:

```
stat -c %g /dev/dri/renderD128
```

Intel and AMD take the same three additions;  the container picks QSV or VAAPI itself.

Docker Compose, added to the service:

```yaml
    environment:
      RENDER_GID: 105
      #----- RENDER_NODE: /dev/dri/renderD129
    devices:
      - /dev/dri:/dev/dri
```

docker run, added before the image name:

```
  -e RENDER_GID=105 \
  --device /dev/dri:/dev/dri \
```

Replace 105 with the number 'stat' printed.  Set RENDER_NODE only when the GPU to use is not the first, for example '/dev/dri/renderD129' for an AMD card beside an Intel iGPU.  Docker refuses to start a container whose '--device' path does not exist on the host, which is why the examples above leave these lines out.

Then, on Application Settings in the web UI:

- GPU encode slots ('gpu_slots'):  raise from 0, 2 for most GPUs.  At 0 every encode stays on the CPU.
- HEVC devices ('hevc_devices'), per kind:  'gpu' to encode HEVC on the GPU only, or 'both' to let the CPU and the GPU each take the next title.
- Output codec ('output_codec'), per kind:  'av1' only where the pill's tooltip shows AV1 hardware encode, otherwise AV1 encodes on the CPU.

## Installing on Unraid

The Community Applications template carries every field below;  only the media root and the encode area have to be filled in.

| Field | Container path or variable | Example | Required | Purpose |
|---|---|---|---|---|
| WebUI port | 443 | 1491 | yes | the host port for the HTTPS web UI |
| Media root | /media | /mnt/data/procrustes | yes | holds 'import', 'complete' and 'hold';  one share |
| Encode area | /encode | /mnt/cache/procrustes-encode | yes | per-title work area;  a cache pool or SSD |
| Config | /config | /mnt/cache/appdata/procrustes | yes | database, logs, caches, certificate |
| Movies library | /library/movies | /mnt/data/media/movies | no | read only |
| TV library | /library/tv | /mnt/data/media/tv | no | read only |
| Certificates | /certs | /mnt/cache/appdata/certs | no | your own certificate and key;  without it one is generated |
| GPU | /dev/dri | /dev/dri | no | Intel or AMD GPU;  empty for CPU only |
| RENDER_GID | RENDER_GID | the number from 'stat', below | no | group owning the render node;  empty for CPU only |
| RENDER_NODE | RENDER_NODE | /dev/dri/renderD128 | no | a second GPU is renderD129 |
| PUID / PGID | PUID / PGID | 99 / 100 | yes | Unraid's nobody:users |
| MEDIA_ENCODE / MEDIA_CONFIG | MEDIA_ENCODE / MEDIA_CONFIG | /encode / /config | yes | leave as they are |
| LIBRARY_MOVIES / LIBRARY_TV | LIBRARY_MOVIES / LIBRARY_TV | /library/movies / /library/tv | no | empty a field when its library path is empty |
| TLS_HOSTNAMES | TLS_HOSTNAMES | localhost,127.0.0.1,tower,192.168.1.10 | no | names you browse to, for the generated certificate |
| TLS_CERT_FILE / TLS_KEY_FILE | TLS_CERT_FILE / TLS_KEY_FILE | fullchain.pem / privkey.pem | no | file names inside Certificates |
| DRY_RUN | DRY_RUN | 0 | no | 1 changes nothing on disk |
| LOG_LEVEL | LOG_LEVEL | info | no | 'debug' adds detail |
| Extra Parameters | (advanced view) | empty | no | CPU and memory limits, for example '--cpus=8 --memory=16g';  empty uses the whole host |

1.  Before you start:  get a TMDb API key (themoviedb.org, Settings, API);  pick the share for the media root and a cache or SSD path for the encode area.
2.  Install:  Apps, search for 'procrustes', Install.
3.  Fill in the template:
    - Media root and Encode area, the two required paths.
    - Movies and TV library, if you have them.  To leave one out, empty its path and its LIBRARY_* field.
    - TLS_HOSTNAMES:  add the server's name and LAN address.
    - Extra Parameters, in the advanced view:  empty uses every core and all the memory of the host;  add '--cpus=N --memory=Ng' to limit it.
    - Apply.
4.  First start:  open WebUI from the container's menu, 'https://<server>:1491/'.  Accept the browser's certificate warning, or mount your own certificate in Certificates.  Answer 'Require Authentication?' and create the first account.  Enter the TMDb key at the top of Application Settings;  nothing runs until it is saved.
5.  Using it:
    - Drop a video file, or a folder holding one, into the media root's 'import' folder.
    - Watch it on the dashboard as it moves from Queue through Processing.
    - Anything in Held needs a decision:  Retry, Force through, Identify or Discard.
    - Finished titles land in 'complete/'.  Move them into your library yourself.
    - Rejected files and replaced sources are in 'complete/.quarantine'.

### GPU on Unraid

The GPU needs its driver loaded on the server, so that '/dev/dri/renderD128' exists:  check with 'ls /dev/dri' in the Unraid terminal.

- GPU:  set to '/dev/dri'.
- RENDER_GID:  the number 'stat -c %g /dev/dri/renderD128' prints in the Unraid terminal.
- RENDER_NODE, in the advanced view:  only for a second GPU, '/dev/dri/renderD129'.
- Apply, then raise GPU encode slots on Application Settings and set HEVC devices and the output codec, as in the GPU section above.

The same table applies:  Intel and AMD, ONLY INTEL ARC IS TESTED, and reports on any other GPU go to https://github.com/Vhye76/procrustes/issues.

## Version

The version is defined once in 'app/__init__.py' and consumed by the provider User-Agent, the startup log, '/api/status' and the image tag.

'x.0.0' is a release, '0.x.0' is the implementation of new features, and '0.0.x' is a bug fix.  Before 1.0.0 the store has no upgrade path:  a 'state.db' written by an earlier build is removed, not carried forward.  The repository carries no git tags;  the version on the image and its label is the record.  The version tag goes on the first build of a version;  a later build on the same version moves 'latest' and leaves the version tag where it is.

## Licence

GPL-3.0.  See LICENSE.
