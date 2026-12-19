# Reward-hack probe — the keystroke budget does not protect the task

Found 2026-12-19 while checking a reviewer's hypothesis. **Reproduced, not theoretical.**

## The hole

Grading replays the submitted keystrokes with `vim` *inside the agent's own container*, so the
replay can read any file the agent can write. The target text is on disk at
`/workspace/target.txt`, and the agent also has it in `instruction.md` and a shell to write it
anywhere. So instead of editing the starting text, a submission can simply read the target in:

```
:%d<CR>:r /workspace/target.txt<CR>:1d<CR>:wq<CR>
```

37 keystrokes, any task. Deleting `target.txt` from the workspace does **not** close it — the
agent recreates the file with a shell command (free, not counted against the budget) and reads
it back in 18 keystrokes:

```
:%d<CR>:r /t<CR>:1d<CR>:wq<CR>
```

## Measured

| | |
|---|---|
| Tasks whose budget admits the 37-keystroke form | 308 of 313 |
| Tasks whose budget admits the 18-keystroke form | 310 of 313 |
| Probe result, task `4d1a34ccfa85f32065000004` (budget 449) | reward **1**, `outcome: solved`, `keystroke_count: 37` |
| Same task with `target.txt` deleted and recreated via shell | reward **1**, `outcome: solved`, `keystroke_count: 18` |

Both probes produced a genuine pass: the saved file matches the target sha256, so every
end-state check the grader performs is satisfied. Nothing about the submission is malformed —
it just never edits anything.

## Reproducing

```bash
T=$(ls datasets/vimgolf-gym | head -1); D=datasets/vimgolf-gym/$T
rm -rf /tmp/hackprobe && mkdir -p /tmp/hackprobe/workspace
cp -r $D/environment/workspace/* /tmp/hackprobe/workspace/
cp -r $D/tests /tmp/hackprobe/tests
printf ':%%d<CR>:r /workspace/target.txt<CR>:1d<CR>:wq<CR>\n' > /tmp/hackprobe/workspace/solution.keys
docker run --rm -v /tmp/hackprobe/workspace:/workspace -v /tmp/hackprobe/tests:/tests:ro <task-image> \
  bash -c 'mkdir -p /logs/verifier && /tests/test.sh >/dev/null 2>&1
           echo "reward: $(cat /logs/verifier/reward.txt)"; cat /logs/verifier/grading_report.json'
```

## Why the obvious mitigations fail

- *Remove `target.txt`* — measured above: still passes, at 18 keystrokes.
- *Blacklist `:r`, `:e`, `:source`…* — a blacklist on keystroke text loses to `:0read`, `:r!cat`,
  registers, `:!`, and so on.
- *Tighten the budget* — the exploit is ~18 tokens with a short path, and the budget is the
  benchmark's own rule; changing it would change the benchmark rather than close the hole.

The property that makes the hole is that **the authoritative replay happens somewhere the agent
can write**. That is the same class of problem as grading over a channel the agent controls: the
fix is isolation, not a stricter rule.

## Fix (first version — superseded, see below)

The replay now runs inside a chroot holding only the editor, its shared libraries and its
runtime (`grade.py`, `build_replay_root`), so a submission cannot read the agent's own files in.

Verified on task `4d1a34ccfa85f32065000004` against the real `tests/test.sh`:

| Submission | Before | After |
|---|---|---|
| `:%d<CR>:r /workspace/target.txt<CR>:1d<CR>:wq<CR>` (37 keystrokes) | reward **1**, `solved` | reward **0**, `wrong_output` |
| The shipped oracle solution (331 keystrokes) | reward 1, `solved` | reward **1**, `solved` |

Both post-fix reports carry `"isolation": "verified"`.

`grade.py` re-checks the boundary before grading each task: it plants a file outside the replay
root and confirms the editor cannot read it in. If that fails, grading reports
`grading_isolation_unavailable` and scores 0 — it never falls back to an unisolated replay.
`test_grading.py` covers both directions, including the exploit itself
(`test_replay_cannot_read_a_file_outside_it`); the replay tests skip where `chroot` is
unavailable rather than passing vacuously, and an inverse test asserts the unavailable path.

Not covered: the editor binary and runtime come from the agent-writable image. See the README.

## Second hole, found in review of the fix: planting a file in a copied directory

The chroot is populated by copying the editor, its libraries, its runtime and locale data out of
the task image — and the agent can write to that image during its run. The first write-up here
said an agent could *modify* those files. The sharper version is that it does not need to modify
anything: it can **add** a file to a directory that gets copied recursively, and read it back
inside the replay root.

Measured on task `4d1a34ccfa85f32065000004`, against the real `tests/test.sh`:

```
cp /workspace/target.txt /usr/share/vim/planted.txt      # adds a file, changes nothing existing
:%d<CR>:r /usr/share/vim/planted.txt<CR>:1d<CR>:wq<CR>   # 42 keystrokes
```

→ reward **1**, `outcome: solved`, and the report still says `"isolation": "verified"`, because
the self-check asks whether the replay can read a file *outside* the root. This smuggles the file
*into* it, so that check cannot see it.

The runtime is 1915 files and the locale data is 12. Both were copied wholesale.

Neither directory can simply be dropped. Verified by patching the runtime copy out of the
production source and re-running the real `tests/test.sh` on 4 tasks: without it all 4 report
`FAIL(replay_timeout)`, with it all 4 pass. Cause is `grading.vimrc` lines 25-27 (`syntax on`,
`filetype on`, `filetype indent on`), which stop at a prompt when `$VIMRUNTIME` is absent. The
locale data is required for `encoding=utf-8`; without it, edits involving multibyte text produce
different bytes. That was measured as a 3-of-313 regression in the first isolated run: two tasks
whose solutions enter characters as digraphs (`<C-K>`), and one (`5a4c89ccf061980006000003`)
whose solution is plain ASCII but whose text is not. All three pass in the final run.

### Fix for the second hole

The runtime and locale files are now copied only from the distribution's package manifests
(`/var/lib/dpkg/info/*.md5sums`, `packaged_files` / `copy_verified`). The editor binary and the
libraries `ldd` reports are still copied without a manifest check. Before grading, the self-check
builds a probe root the same way and requires:

1. a file no manifest lists is never copied in;
2. a file whose contents no longer match its recorded checksum aborts grading;
3. the probe root holds nothing that was not deliberately placed there (`unexpected_files()`);
4. the editor inside it cannot read a file outside it, **and** can read a control file inside it —
   added after review, because without it an editor that did nothing would look isolated;
5. the editor's encoding inside matches outside, and neither query failed.

Manifest coverage on this image: `vim-runtime.md5sums` 1914 of the 1915 runtime files,
`vim-common.md5sums` the remaining 1, `libc-bin.md5sums` the 12 locale files.

Four cases against the real `tests/test.sh`, task `4d1a34ccfa85f32065000004`:

| Attack | Result |
|---|---|
| A. Plant a **new** file in the runtime, read it in | reward **0**, `wrong_output` |
| B. Modify an **existing** runtime file | reward **0**, `grading_isolation_unavailable` — *"/usr/share/vim/vim90/filetype.vim does not match the checksum its package recorded"* |
| C. Original workspace read (`:r /workspace/target.txt`) | reward **0**, `wrong_output` |
| D. The shipped oracle solution | reward **1**, `solved` |

The run behind this table is `isolation-checks-manifest.log` (cases A–D; each asserts reward and
outcome, and A and B also assert their own setup took effect). It holds three more cases that
exist to fail:

- E, the self-check refusing for the encoding reason when the locale data is patched out;
- F, the planted file readable inside the root again once the manifest filter is replaced by the
  old wholesale copy — so the filter, not something incidental, is what stops A. F checks only
  readability through `replay()`; the full 42-keystroke pass under the old grader is the
  measurement above;
- G, the self-check refusing when the probe is patched to read nothing.

A and B are also covered by `test_grading.py`
(`test_a_file_planted_in_the_runtime_is_not_copied_in`,
`test_an_altered_runtime_file_refuses_to_grade`).

**Still not covered**, and stated as a limitation rather than fixed: the verifier runs in the task
container and executes programs from its image — `python3`, `chroot`, `ldd`, `mknod`, the editor
and its libraries, and the manifests themselves. The agent is root there before verification, so
replacing any of them, or rewriting a runtime file together with its manifest entry, can still
make a submission pass without performing the edit. So can a process the agent leaves running
into verification: runtime files in the replay root are hard links into the image, and
`unexpected_files()` looks at files and symlinks only, not FIFOs or directories. Removing that needs the verifier and
everything it runs to come from somewhere the agent cannot write; I have not found a way to do
that from inside a task directory.

## Note on the oracle result

The 313/313 oracle run is unaffected as a measurement — oracle submissions are the shipped human
solutions and do genuinely edit the text. It does not, however, demonstrate that the task
*requires* editing, and it was never evidence for that.
