"""One switch for cloud persistence: GitHub (no card needed) or Google Drive, whichever is configured."""
import gdrive
import ghstore


def backend():
    if ghstore.enabled():
        return ghstore
    if gdrive.enabled():
        return gdrive
    return None


def name():
    b = backend()
    return {ghstore: "github", gdrive: "drive"}.get(b)


def enabled():
    return backend() is not None


def schedule_backup():
    b = backend()
    if b:
        b.schedule_backup()


def backup_now():
    b = backend()
    if not b:
        raise RuntimeError("ক্লাউড ব্যাকআপ সেট করা নেই")
    return b.backup_now()


def restore_now():
    b = backend()
    if not b:
        raise RuntimeError("ক্লাউড ব্যাকআপ সেট করা নেই")
    return b.restore_now()


def restore_if_empty():
    b = backend()
    if b:
        b.restore_if_empty()


def status():
    b = backend()
    if b:
        return {**b.status(), "provider": name()}
    return {"enabled": False, "provider": None, "github": ghstore.status(), "drive": gdrive.status()}
