# Controller callback compatibility

The pinned Godot 4.4 build is `4.4.stable.official.4c311cbee`. The worker keeps the first public declaration of each method because [GDScript enumerates the derived script first](https://github.com/godotengine/godot/blob/4c311cbee68c0b66ff8ebb8b0defdd9979dd2a41/modules/gdscript/gdscript.cpp#L299-L316). The trusted reader still rejects duplicate names. Only the number of optional parameters crosses the interface. The proxy strips omitted trailing arguments before dispatch so the worker evaluates defaults. Explicit nulls are preserved.

## Direct and proxy tests

From the adapter directory, use the pinned runtime with Python and Godot on PATH. The tests skip when Godot is unavailable.

```bash
python3 -m unittest discover -s tests -p test_controller_rpc.py -v
```

Each test checks a direct call against an expected value and compares it with the response from the generated proxy over the real worker connection. One covers omitted, partially supplied and explicitly null arguments. The other covers a base callback calling a child override. Both failed on `aaa6eb3` and passed with the updated templates.

## Generated task check

We built the generated `atom_active_frames/tests` image and ran its `/tests/test.sh` entry point offline on two separate workspaces. Both used the reference logic. In one, the callback gained a trailing optional debug flag defaulting to false. In the other, a base callback dispatched to an overridden child method containing the reference logic. Both variants passed 15/15 cells and earned reward 1. These are compatibility checks, excluded from parity.

## Historical scope

We inspected the entry scripts of the 190 saved workspaces using this proxy across the pilot, four paired rounds and two registry trials. They directly extended RefCounted and we found no optional public method parameters. The other 16 workspaces used the rendered light or harvest observation paths. This was a static screen of declarations, not a replay of historical scores. The archived trial digests belong to earlier packages. The updated worker and verifier are included in all 72 packages, so their digests change even on tasks that bypass the proxy.
