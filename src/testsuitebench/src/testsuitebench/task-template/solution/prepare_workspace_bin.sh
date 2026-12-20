#!/bin/sh
# Verbatim from programbench.eval.eval.Evaluator._prepare_workspace_bin
# (eth-sri/testsuitebench@583d2eb, MIT). Run from /workspace before each
# reference branch, exactly as upstream's reference evaluation does.
mkdir -p .programbench-bin && for f in ./*; do [ -f "$f" ] && [ -x "$f" ] || continue; name=${f#./}; [ "$name" = compile.sh ] && continue; ln -sf "$PWD/$name" ".programbench-bin/$name"; done; real_go=$(command -v go || true); if [ -n "$real_go" ]; then cat > .programbench-bin/go <<'PROGRAMBENCH_GO_WRAPPER'
#!/bin/sh
real_go="__PROGRAMBENCH_REAL_GO__"
if [ "$1" = build ] && [ -f /workspace/go.mod ]; then
  out=
  prev=
  for arg in "$@"; do
    if [ "$prev" = -o ]; then out=$arg; prev=; continue; fi
    if [ "$arg" = -o ]; then prev=-o; continue; fi
    case "$arg" in
      ./cmd/*)
        bin=${arg##*/}
        prebuilt=/workspace/$bin
        if [ -n "$out" ] && [ -x "$prebuilt" ]; then
          case "$out" in
            /*) out_abs=$out ;;
            ./*) out_abs=$PWD/${out#./} ;;
            *) out_abs=$PWD/$out ;;
          esac
          if [ "$out_abs" != "$prebuilt" ]; then
            cp "$prebuilt" "$out" || exit 1
            chmod +x "$out"
          fi
          exit 0
        fi
        ;;
    esac
  done
fi
if [ "$1" = build ] && [ -f /workspace/.programbench-test-go.mod ]; then
  for arg in "$@"; do
    case "$arg" in
      ./cmd/*)
        rel=${arg#./}
        if [ -e "$arg" ] || [ -e "/workspace/$rel" ]; then
          old_pwd=$PWD
          if [ ! -e "$arg" ] && [ -e "/workspace/$rel" ]; then cd /workspace || exit 1; fi
          tmp_dir=$(mktemp -d)
          [ -f /workspace/go.mod ] && cp /workspace/go.mod "$tmp_dir/candidate-go.mod"
          [ -f /workspace/go.sum ] && cp /workspace/go.sum "$tmp_dir/candidate-go.sum"
          cp /workspace/.programbench-test-go.mod /workspace/go.mod
          if [ -f /workspace/.programbench-test-go.sum ]; then cp /workspace/.programbench-test-go.sum /workspace/go.sum; else rm -f /workspace/go.sum; fi
          "$real_go" "$@"
          status=$?
          if [ -f "$tmp_dir/candidate-go.mod" ]; then cp "$tmp_dir/candidate-go.mod" /workspace/go.mod; else rm -f /workspace/go.mod; fi
          if [ -f "$tmp_dir/candidate-go.sum" ]; then cp "$tmp_dir/candidate-go.sum" /workspace/go.sum; else rm -f /workspace/go.sum; fi
          rm -rf "$tmp_dir"
          cd "$old_pwd" || exit 1
          exit $status
        fi
        ;;
    esac
  done
fi
if [ "$1" = build ] && [ "$PWD" != /workspace ] && [ -f /workspace/go.mod ]; then
  for arg in "$@"; do
    case "$arg" in
      ./*)
        rel=${arg#./}
        if [ ! -e "$arg" ] && [ -e "/workspace/$rel" ]; then
          cd /workspace || exit 1
          exec "$real_go" "$@"
        fi
        ;;
    esac
  done
fi
exec "$real_go" "$@"
PROGRAMBENCH_GO_WRAPPER
sed -i "s#__PROGRAMBENCH_REAL_GO__#$real_go#g" .programbench-bin/go; chmod +x .programbench-bin/go; fi
