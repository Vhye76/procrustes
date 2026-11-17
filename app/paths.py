import errno
import logging
import os
import shutil


log = logging.getLogger("paths")


#----- a job directory renamed for deletion;  dotted, so the next reclaim pass finishes it if this one is cut short.
RECLAIM_PREFIX = ".reclaim-"


#----- A size in a log line or an error message is GB to two decimals;  the API and the store keep bytes.
def gb(n):
    return "%.2f GB" % (float(n or 0) / 1e9)


def tree_bytes(path):
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for name in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


class WriteGuardError(PermissionError):
    pass


class LayoutError(RuntimeError):
    pass


#----- Path helpers
def _norm(p):
    return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(str(p)))))


def _under(path, root):
    path = _norm(path)
    root = _norm(root)
    return path == root or path.startswith(root + os.sep)


#----- The mount contract
class Layout:
    def __init__(self, cfg):
        self.cfg = cfg
        self.media_root = _norm(cfg.media_root)

        self.imports = os.path.join(self.media_root, "import")
        self.held = os.path.join(self.media_root, "hold")
        self.completed = os.path.join(self.media_root, "complete")
        self.quarantine = os.path.join(self.completed, ".quarantine")

        self.encode = _norm(cfg.media_encode)
        self.config = _norm(cfg.media_config)

        self.libraries = {}
        if cfg.library_movies:
            self.libraries["movie"] = _norm(cfg.library_movies)
        if cfg.library_tv:
            self.libraries["tv"] = _norm(cfg.library_tv)

        self.read_only_roots = tuple(self.libraries.values())
        roots = [self.media_root]
        for extra in (self.encode, self.config):
            if not _under(extra, self.media_root):
                roots.append(extra)
        self.writable_roots = tuple(roots)
        self.work_dirs = (
            self.imports,
            self.held,
            self.completed,
            self.quarantine,
            self.config,
            self.encode,
        )

    @property
    def instance_lock(self):
        return os.path.join(self.config, "procrustes.lock")

    @property
    def state_db(self):
        return os.path.join(self.config, "state.db")

    @property
    def provider_cache(self):
        return os.path.join(self.config, "cache")

    @property
    def logs(self):
        return os.path.join(self.config, "logs")

    @property
    def tls(self):
        return os.path.join(self.config, "tls")

    #----- Write guards
    def is_read_only(self, path):
        for root in self.read_only_roots:
            if _under(path, root):
                return root
        return None

    def assert_writable(self, path):
        root = self.is_read_only(path)
        if root is not None:
            log.info("write guard refused %s, under read-only library %s", _norm(path), root)
            raise WriteGuardError(
                "refusing to write to %s: path is under read-only library %s" % (_norm(path), root)
            )
        target = _norm(path)
        if not any(_under(target, root) for root in self.writable_roots):
            log.info("write guard refused %s, outside every writable mount", target)
            log.debug("writable mounts are %s", ", ".join(self.writable_roots))
            raise WriteGuardError(
                "refusing to write to %s: path is outside every writable mount (%s)"
                % (target, ", ".join(self.writable_roots))
            )
        return target

    def guarded_makedirs(self, path, **kw):
        self.assert_writable(path)
        kw.setdefault("exist_ok", True)
        return os.makedirs(path, **kw)

    def ensure(self):
        for d in self.work_dirs:
            self.guarded_makedirs(d)
        for d in (self.config, self.logs, self.provider_cache, self.tls):
            self.guarded_makedirs(d)
        for kind, root in self.libraries.items():
            if not os.path.isdir(root):
                raise LayoutError(
                    "LIBRARY_%s points at %s which is not a directory" % (kind.upper(), root)
                )

    #----- The encode area
    def encode_is_separate(self):
        try:
            return os.stat(self.encode).st_dev != os.stat(self.completed).st_dev
        except OSError:
            return False

    def encode_free_bytes(self):
        return shutil.disk_usage(self.encode).free

    def root_free_bytes(self):
        return shutil.disk_usage(self.media_root).free

    def library_free_bytes(self, kind):
        try:
            return shutil.disk_usage(self.libraries[kind]).free
        except OSError:
            return None

    def job_dir(self, job_id):
        return self.assert_writable(os.path.join(self.encode, str(job_id)))

    def make_job_dir(self, job_id):
        d = self.job_dir(job_id)
        self.guarded_makedirs(d)
        log.info("job directory created at %s", d)
        return d

    def wipe_job_dir(self, job_id):
        d = self.job_dir(job_id)
        log.info("wiping job directory %s", d)
        shutil.rmtree(d, ignore_errors=True)

    def encode_entries(self):
        if not os.path.isdir(self.encode):
            return []
        return sorted(
            name for name in os.listdir(self.encode)
            if os.path.isdir(os.path.join(self.encode, name))
        )

    def detach_job_dir(self, name):
        source = self.job_dir(name)
        target = self.assert_writable(os.path.join(self.encode, RECLAIM_PREFIX + name))
        if os.path.exists(target):
            shutil.rmtree(target, ignore_errors=True)
        os.rename(source, target)
        return target

    def remove_encode_entry(self, name):
        target = self.assert_writable(os.path.join(self.encode, name))
        shutil.rmtree(target, ignore_errors=True)
        return not os.path.exists(target)

    #----- Reserving, moving and publishing
    def reserve(self, destination):
        self.assert_writable(destination)
        self.guarded_makedirs(os.path.dirname(destination))
        try:
            fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise FileExistsError(
                "destination already exists, refusing to overwrite: %s" % destination
            )
        os.close(fd)
        return destination

    def move_file(self, source, destination):
        self.assert_writable(destination)
        self.guarded_makedirs(os.path.dirname(destination))
        try:
            os.replace(source, destination)
        #----- rename fails across mount points even when both sides are one device.
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                self._discard_reservation(destination)
                raise
            log.debug("rename crossed a mount boundary, falling back to copy")
            staging = destination + ".incoming"
            try:
                shutil.copy2(source, staging)
                os.replace(staging, destination)
            except BaseException:
                self._discard_reservation(staging)
                self._discard_reservation(destination)
                raise
            os.remove(source)
        return destination

    def prune_empty_folders(self, path, stop):
        stop = _norm(stop)
        parent = os.path.dirname(_norm(path))
        while parent != stop and _under(parent, stop):
            self.assert_writable(parent)
            #----- rmdir refuses a folder with anything left in it, and that ends the climb.
            try:
                os.rmdir(parent)
            except OSError:
                return
            log.info("removed empty folder %s", parent)
            parent = os.path.dirname(parent)

    def prune_source_folders(self, source):
        for root in (self.imports, self.held):
            if _under(_norm(source), root):
                self.prune_empty_folders(source, root)
                return

    def _discard_reservation(self, path):
        try:
            os.remove(path)
        except OSError:
            pass

    def publish_file(self, source, destination):
        self.reserve(destination)
        self.move_file(source, destination)
        log.info("published %s", destination)
        return destination

    def unique_path(self, directory, basename):
        self.assert_writable(directory)
        self.guarded_makedirs(directory)
        stem, ext = os.path.splitext(basename)
        candidate = os.path.join(directory, basename)
        n = 0
        while True:
            try:
                fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                n += 1
                candidate = os.path.join(directory, "%s.%d%s" % (stem, n, ext))
                continue
            os.close(fd)
            return candidate

    def hold_path(self, source):
        source = _norm(source)
        #----- a file already under hold/, or anywhere outside import/, stays where it is.
        if source == self.imports or not _under(source, self.imports):
            return None
        relative = os.path.relpath(source, self.imports)
        return self.unique_path(
            os.path.join(self.held, os.path.dirname(relative)), os.path.basename(relative)
        )

    def release_path(self, source):
        #----- the inverse of hold_path:  the same path relative to hold/, back under import/.
        source = _norm(source)
        if source == self.held or not _under(source, self.held):
            return None
        relative = os.path.relpath(source, self.held)
        return self.unique_path(
            os.path.join(self.imports, os.path.dirname(relative)), os.path.basename(relative)
        )

    def quarantine_path(self, src):
        base = os.path.basename(os.path.normpath(src))
        return self.unique_path(self.quarantine, base)

    #----- the path relative to import/ is kept under quarantine, so two folders' files cannot collide.
    def leftover_path(self, source):
        source = _norm(source)
        relative = os.path.relpath(source, self.imports)
        return self.unique_path(
            os.path.join(self.quarantine, os.path.dirname(relative)), os.path.basename(relative)
        )

    def import_destination(self, source):
        source = _norm(source)
        if self.is_read_only(source) is None:
            raise WriteGuardError("refusing to import %s: it is not under a mounted library" % source)
        size = os.path.getsize(source)
        free = self.root_free_bytes()
        if free < size:
            raise OSError(
                errno.ENOSPC,
                "import area has %s free, the copy needs %s" % (gb(free), gb(size)),
            )
        destination = os.path.join(self.imports, os.path.basename(source))
        if os.path.exists(destination):
            raise FileExistsError("already present in import: %s" % destination)
        self.assert_writable(destination)
        return destination

    def copy_to_import(self, source):
        source = _norm(source)
        destination = self.import_destination(source)
        self.guarded_makedirs(self.imports)
        #----- the watcher ignores '.part', so the copy is invisible until the rename.
        staging = destination + ".part"
        try:
            shutil.copy2(source, staging)
            os.replace(staging, destination)
        except BaseException:
            self._discard_reservation(staging)
            raise
        log.info("copied %s into import for repair", os.path.basename(source))
        return destination

    #----- Reporting
    def describe(self):
        lines = [
            "import       %s" % self.imports,
            "hold         %s" % self.held,
            "complete     %s" % self.completed,
            "quarantine   %s" % self.quarantine,
            "config       %s" % self.config,
            "encode       %s  (%s)"
            % (
                self.encode,
                "separate filesystem"
                if self.encode_is_separate()
                else "SAME FILESYSTEM as complete",
            ),
        ]
        if self.libraries:
            for kind, root in sorted(self.libraries.items()):
                lines.append("library %-4s %s  (read only)" % (kind, root))
        else:
            lines.append("library      none mounted, incumbent comparison DISABLED")
        return "\n".join(lines)
