"""Apply the declared Linux aliases in the private upstream grading directory."""
import os
import stat
from functools import wraps

ALIASES = {
    "task_0051": ("Main.tscn", "main.tscn"),
    "task_0052": ("player.tscn", "Player.tscn"),
}


def with_case_alias(validate):
    @wraps(validate)
    def aligned(runner, validation_dir, task_name):
        if task_name not in ALIASES:
            return validate(runner, validation_dir, task_name)
        alias, canonical = ALIASES[task_name]
        try:
            scenes = os.open(validation_dir / "scenes", os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return validate(runner, validation_dir, task_name)
        try:
            try:
                target = os.stat(canonical, dir_fd=scenes, follow_symlinks=False)
            except FileNotFoundError:
                return validate(runner, validation_dir, task_name)
            if not stat.S_ISREG(target.st_mode):
                return validate(runner, validation_dir, task_name)
            try:
                os.symlink(canonical, alias, dir_fd=scenes)
            except FileExistsError:
                return validate(runner, validation_dir, task_name)
            try:
                return validate(runner, validation_dir, task_name)
            finally:
                # Remove only this verifier-created link, before the upstream
                # runner checks the entire validation tree for unsafe files again.
                if os.readlink(alias, dir_fd=scenes) != canonical:
                    raise RuntimeError("Validation changed the declared case alias")
                os.unlink(alias, dir_fd=scenes)
        finally:
            os.close(scenes)
    return aligned
