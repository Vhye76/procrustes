import logging
import os
import threading
import time

from . import state

log = logging.getLogger("repair")


#----- Library repair copies into import/
class RepairCopies:
    def __init__(self, cfg, layout, store):
        self.cfg = cfg
        self.layout = layout
        self.store = store
        self._copies = {}
        self._lock = threading.Lock()

    def start(self, finding_id):
        finding = self.store.finding(finding_id)
        if finding is None:
            raise ValueError("no such finding")
        if finding.get("imported_title_id"):
            row = self.store.get(finding["imported_title_id"])
            if row and state.in_pipeline(row["stage"]):
                raise ValueError(
                    "already in the pipeline as title %d at %s"
                    % (row["id"], row["stage"])
                )
        if self.cfg.dry_run:
            log.info("DRY RUN would copy %s into import for repair", finding["path"])
            return {"ok": True, "action": "dry run", "path": finding["path"]}
        #----- the test and the record share the lock, so two requests cannot both start a copy.
        with self._lock:
            record = self._copies.get(finding_id)
            if record and not record["done"] and record["error"] is None:
                raise ValueError("copy already running for finding %d" % finding_id)
            try:
                destination = self.layout.import_destination(finding["path"])
                total = os.path.getsize(finding["path"])
            except OSError as exc:
                raise ValueError(str(exc))
            for other in self._copies.values():
                if other["destination"] == destination and not other["done"] and other["error"] is None:
                    raise ValueError("a copy to %s is already running" % destination)
            self._copies[finding_id] = {
                "destination": destination,
                "total": total,
                "started_at": time.time(),
                "error": None,
                "done": False,
            }
        threading.Thread(
            target=self._copy, args=(finding_id, finding["path"]),
            name="import-%d" % finding_id, daemon=True,
        ).start()
        log.info("finding %d copy started, %s -> %s", finding_id, finding["path"], destination)
        return {"ok": True, "action": "copy started", "path": destination}

    def _copy(self, finding_id, source):
        try:
            destination = self.layout.copy_to_import(source)
        except Exception as exc:
            log.warning("finding %d copy failed: %s", finding_id, exc)
            with self._lock:
                self._copies[finding_id]["error"] = str(exc)
            return
        self.store.finding_mark_import(finding_id, destination)
        with self._lock:
            self._copies[finding_id]["done"] = True
        log.info("finding %d queued for repair, copied to %s", finding_id, destination)

    def progress(self, finding_id):
        with self._lock:
            record = self._copies.get(finding_id)
            if record is None:
                return None
            record = dict(record)
        copying = not record["done"] and record["error"] is None
        copied = None
        #----- progress is the size of the growing '.part', no callback in the copy.
        if copying:
            try:
                copied = os.path.getsize(record["destination"] + ".part")
            except OSError:
                copied = None
        return {
            "copying": copying,
            "copied_bytes": copied,
            "total_bytes": record["total"],
            "error": record["error"],
        }
