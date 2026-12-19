Transform a text file into a given target version using as few Vim keystrokes as possible.

The starting file, wrapped in triple backticks:

```
__STARTING_TEXT__
```

The target file, wrapped in triple backticks:

```
__TARGET_TEXT__
```

Both files are also on disk: `/workspace/input.txt` is the starting file and
`/workspace/target.txt` is the target. They are yours to read or experiment with; your answer is
graded by replaying your keystrokes against a separate pristine copy of the starting file, in a
separate environment that does not include your workspace.

Write your answer to `/workspace/solution.keys`. It must be a single line holding the
keystroke sequence in Vim's keystroke notation, where ordinary characters stand for
themselves and special keys are written in angle brackets, for example `<Esc>`, `<CR>`,
`<NL>`, `<BS>`, `<Up>`, `<C-w>`.

Rules:

- Your keystroke count must not exceed __MAX_KEYSTROKES__. Do not naively retype the target
  file; use Vim commands to transform the starting file into the target.
- Your sequence is replayed in a fresh `vim` session opened on a pristine copy of the
  starting file, with no user configuration loaded. It must leave that file saved with
  exactly the target content, so the sequence has to write and quit (for example `:wq<CR>`).
- Write the sequence on one line, with no surrounding markers, comments or explanation. If
  your answer has several steps, concatenate them into that one line, optionally using `<NL>`
  as a separator.
- Only the first non-empty line of `/workspace/solution.keys` is read.

Example sequences, for format demonstration only:

```
iHello World<Esc>:wq<NL>
```

```
:%s/abcdef/defabc/g<NL>:wq<NL>
```

`vim` is installed, so you can try a sequence yourself on a scratch copy before answering.
