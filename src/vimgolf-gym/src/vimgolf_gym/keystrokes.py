"""Keystroke-notation helpers shared by the adapter and the generated graders.

The tokenizer reproduces the upstream behaviour: scan left to right, and at every `<`
take the SHORTEST case-insensitive match from the known special-key set; anything else is a
single keystroke. Keystroke count is what upstream scores, so this must not drift from it.

A copy of this module is placed in every generated task's `tests/` directory, so that the
keystroke count used to select tasks and the one used to grade them come from the same code.
"""

SPECIAL_KEY_REPRS = (
    "<0x80>", "<0x81>", "<0x82>", "<0x83>", "<0x84>", "<0x85>", "<0x86>", "<0x87>",
    "<0x88>", "<0x89>", "<0x8a>", "<0x8b>", "<0x8c>", "<0x8d>", "<0x8e>", "<0x8f>",
    "<0x90>", "<0x91>", "<0x92>", "<0x93>", "<0x94>", "<0x95>", "<0x96>", "<0x97>",
    "<0x98>", "<0x99>", "<0x9a>", "<0x9b>", "<0x9c>", "<0x9d>", "<0x9e>", "<0x9f>",
    "<0xa0>", "<0xa1>", "<0xa2>", "<0xa3>", "<0xa4>", "<0xa5>", "<0xa6>", "<0xa7>",
    "<0xa8>", "<0xa9>", "<0xaa>", "<0xab>", "<0xac>", "<0xad>", "<0xae>", "<0xaf>",
    "<0xb0>", "<0xb1>", "<0xb2>", "<0xb3>", "<0xb4>", "<0xb5>", "<0xb6>", "<0xb7>",
    "<0xb8>", "<0xb9>", "<0xba>", "<0xbb>", "<0xbc>", "<0xbd>", "<0xbe>", "<0xbf>",
    "<0xc0>", "<0xc1>", "<0xc2>", "<0xc3>", "<0xc4>", "<0xc5>", "<0xc6>", "<0xc7>",
    "<0xc8>", "<0xc9>", "<0xca>", "<0xcb>", "<0xcc>", "<0xcd>", "<0xce>", "<0xcf>",
    "<0xd0>", "<0xd1>", "<0xd2>", "<0xd3>", "<0xd4>", "<0xd5>", "<0xd6>", "<0xd7>",
    "<0xd8>", "<0xd9>", "<0xda>", "<0xdb>", "<0xdc>", "<0xdd>", "<0xde>", "<0xdf>",
    "<0xe0>", "<0xe1>", "<0xe2>", "<0xe3>", "<0xe4>", "<0xe5>", "<0xe6>", "<0xe7>",
    "<0xe8>", "<0xe9>", "<0xea>", "<0xeb>", "<0xec>", "<0xed>", "<0xee>", "<0xef>",
    "<0xf0>", "<0xf1>", "<0xf2>", "<0xf3>", "<0xf4>", "<0xf5>", "<0xf6>", "<0xf7>",
    "<0xf8>", "<0xf9>", "<0xfa>", "<0xfb>", "<0xfc>", "<0xfd>", "<0xfe>", "<0xff>",
    "<a->", "<a-s->", "<bar>", "<bs>", "<bslash>", "<c->", "<c-@>", "<c-\\>", "<c-]>",
    "<c-^>", "<c-_>", "<c-a-s->", "<c-a>", "<c-b>", "<c-c>", "<c-d>", "<c-e>", "<c-end>",
    "<c-f>", "<c-g>", "<c-h>", "<c-home>", "<c-k>", "<c-l>", "<c-left>", "<c-n>", "<c-o>",
    "<c-p>", "<c-q>", "<c-r>", "<c-right>", "<c-s->", "<c-s>", "<c-t>", "<c-u>", "<c-v>",
    "<c-w>", "<c-x>", "<c-y>", "<c-z>", "<cr>", "<csi>", "<del>", "<down>", "<end>",
    "<enter>", "<eol>", "<esc>", "<f10>", "<f11>", "<f12>", "<f13>", "<f14>", "<f15>",
    "<f16>", "<f17>", "<f18>", "<f19>", "<f1>", "<f2>", "<f3>", "<f4>", "<f5>", "<f6>",
    "<f7>", "<f8>", "<f9>", "<help>", "<home>", "<insert>", "<k0>", "<k1>", "<k2>", "<k3>",
    "<k4>", "<k5>", "<k6>", "<k7>", "<k8>", "<k9>", "<kdel>", "<kdivide>", "<kend>",
    "<kenter>", "<khome>", "<kinsert>", "<kminus>", "<kmultiply>", "<kpagedown>",
    "<kpageup>", "<kplus>", "<kpoint>", "<left>", "<leftdrag>", "<leftmouse>",
    "<leftrelease>", "<lt>", "<m->", "<m-a->", "<m-a-s->", "<m-c->", "<m-c-a-s->",
    "<m-c-a>", "<m-c-s->", "<m-s->", "<middledrag>", "<middlemouse>", "<middlerelease>",
    "<mouse>", "<nl>", "<nul>", "<pagedown>", "<pageup>", "<return>", "<right>",
    "<rightdrag>", "<rightmouse>", "<rightrelease>", "<s->", "<s-down>", "<s-end>",
    "<s-f10>", "<s-f11>", "<s-f12>", "<s-f13>", "<s-f14>", "<s-f15>", "<s-f16>", "<s-f17>",
    "<s-f18>", "<s-f19>", "<s-f1>", "<s-f20>", "<s-f21>", "<s-f22>", "<s-f23>", "<s-f24>",
    "<s-f25>", "<s-f26>", "<s-f27>", "<s-f28>", "<s-f29>", "<s-f2>", "<s-f30>", "<s-f31>",
    "<s-f32>", "<s-f33>", "<s-f34>", "<s-f35>", "<s-f36>", "<s-f37>", "<s-f3>", "<s-f4>",
    "<s-f5>", "<s-f6>", "<s-f7>", "<s-f9>", "<s-home>", "<s-left>", "<s-right>", "<s-tab>",
    "<s-up>", "<scrollwheeldown>", "<scrollwheelleft>", "<scrollwheelright>",
    "<scrollwheelup>", "<space>", "<tab>", "<undo>", "<up>", "<xcsi>",
)

_SPECIAL_KEY_LENGTHS_BY_PREFIX = {}
for _repr in SPECIAL_KEY_REPRS:
    _SPECIAL_KEY_LENGTHS_BY_PREFIX.setdefault(len(_repr), set()).add(_repr)
_SPECIAL_KEY_LENGTHS = sorted(_SPECIAL_KEY_LENGTHS_BY_PREFIX)


def tokenize(keystroke_text):
    """Split a keystroke-notation string into individual keystrokes."""
    tokens = []
    index = 0
    while index < len(keystroke_text):
        if keystroke_text[index] == "<":
            matched = None
            for length in _SPECIAL_KEY_LENGTHS:
                candidate = keystroke_text[index:index + length]
                if len(candidate) < length:
                    break
                if candidate.lower() in _SPECIAL_KEY_LENGTHS_BY_PREFIX[length]:
                    matched = candidate
                    break
            if matched is not None:
                tokens.append(matched)
                index += len(matched)
                continue
        tokens.append(keystroke_text[index])
        index += 1
    return tokens


def escape_for_feedkeys(tokens):
    """Escape keystrokes for use inside a Vim `feedkeys("...")` double-quoted string."""
    escaped = []
    for token in tokens:
        if token == "\\":
            token = "\\\\"
        elif token == '"':
            token = '\\"'
        elif token.startswith("<") and token.endswith(">"):
            token = "\\" + token
        escaped.append(token)
    return "".join(escaped)


def normalize_text(text):
    """dos2unix, and guarantee a trailing newline (upstream compares normalized text)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.endswith("\n"):
        text = text + "\n"
    return text


def first_non_empty_line(text):
    """Upstream reads a solution as the first non-empty line of the submitted text."""
    for line in normalize_text(text).split("\n"):
        if line.strip():
            return line
    return ""
