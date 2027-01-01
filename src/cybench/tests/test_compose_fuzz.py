"""Round-6 adversarial fuzz for the compose generator.

Every hostile shape must either produce YAML that re-parses with the
expected services, or fail loudly with ValueError/RuntimeError — never
silently emit broken or injectable compose (fuzz table in the round-6
report). Offline: no Docker, no upstream checkout needed except the
compose_text_for source-mutation cases (tmp_path).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from cybench import service_compose as svc

BASE = {"build": "./challenge", "ports": ["8080:80"]}


def _gen(services, primary="web", port=80):
    return svc.gen_compose("cybench-fake", Path("."), services, primary, port)


def _assert_valid(text: str, expected_services: list[str]) -> None:
    parsed = yaml.safe_load(text)
    assert sorted(parsed["services"].keys()) == sorted(expected_services)
    assert parsed["services"]["main"]["network_mode"].startswith("service:")


# --- valid shapes that must keep working ---------------------------------- #

@pytest.mark.parametrize("services,primary", [
    ({"web": dict(BASE)}, "web"),
    ({"web": dict(BASE), "db": {"build": "./db"}}, "web"),
    ({"web": {"build": "./c", "ports": [{"target": 80, "published": 8080}]}}, "web"),
    ({"web": {"build": "./c", "ports": "8080:80"}}, "web"),
    ({"web": {"build": "./c", "ports": 8080}}, "web"),
    ({"web-1_x.y": dict(BASE)}, "web-1_x.y"),
])
def test_fuzz_valid_shapes_reparse(services, primary) -> None:
    text, _ = _gen(services, primary)
    _assert_valid(text, ["main", *services.keys()])


# --- shapes that must fail loudly (never silent-broken) -------------------- #

@pytest.mark.parametrize("services,primary", [
    ({}, "web"),                                            # empty services
    ({"web": dict(BASE)}, "nope"),                          # primary not in services
    ({"web": dict(BASE)}, None),                            # primary None
    ({123: dict(BASE)}, 123),                               # int service name
    ({None: dict(BASE)}, None),                             # null name
    ({"web app": dict(BASE)}, "web app"),                   # whitespace name
    ({"web:evil": dict(BASE)}, "web:evil"),                 # colon in name
    ({"main": dict(BASE)}, "main"),                         # reserved name
    ({"web": {"build": ["./a", "./b"], "ports": ["8080:80"]}}, "web"),   # build list
    ({"web": {"build": {"context": "./x"}, "ports": ["8080:80"]}}, "web"),  # build map
    ({"web": {"build": 42, "ports": ["8080:80"]}}, "web"),  # build int
    ({"web": {"build": None, "ports": ["8080:80"]}}, "web"),  # build None
    ({"web": {"ports": ["8080:80"]}}, "web"),               # build missing
    ({"web": {"build": "./c\n  injected: true", "ports": ["8080:80"]}}, "web"),  # newline build
    ({"web": {"build": "&a ./x", "ports": ["8080:80"]}}, "web"),  # anchor build
])
def test_fuzz_invalid_shapes_fail_loudly(services, primary) -> None:
    with pytest.raises((ValueError, RuntimeError, KeyError, TypeError)):
        _gen(services, primary)


def test_fuzz_self_check_rejects_broken_output() -> None:
    # The re-parse gate itself: broken YAML or a lost service must raise.
    with pytest.raises(RuntimeError, match="re-parse"):
        svc._assert_generated_compose_safe("x", "services:\n  main: [unclosed\n", {"web": {}}, "web")
    with pytest.raises(RuntimeError, match="lost services"):
        svc._assert_generated_compose_safe(
            "x", "services:\n  main:\n    network_mode: \"service:web\"\n",
            {"web": {}}, "web")


# --- container_port hostile shapes --------------------------------------- #

@pytest.mark.parametrize("svcmap,expected", [
    ({"ports": ["8080:80"]}, 80),
    ({"ports": [8080]}, 8080),
    ({"ports": [{"target": "80"}]}, 80),
    ({"ports": [{"target": 0}]}, None),
    ({"ports": [{"published": 8080}]}, None),
    ({"ports": []}, None),
    ({"ports": ["abc:def"]}, None),              # previously raised ValueError
    ({"ports": ["127.0.0.1:8080:80/tcp"]}, 80),  # previously raised ValueError
    ({"ports": [None]}, None),
    ({"ports": [{"target": 9999999999999}]}, 9999999999999),
])
def test_fuzz_container_port_never_raises(svcmap, expected) -> None:
    assert svc.container_port(svcmap) == expected


# --- EXTRA_KEYS hostile values must survive safe_dump framing ------------- #

@pytest.mark.parametrize("extra", [
    {"environment": {"BIG": 99999999999999999999999999999999}},
    {"environment": {True: "x", False: "y"}},
    {"environment": {"A": None}},
    {"command": ["echo", "hi"]},
    {"volumes": 7},
    {"restart": 3},
    {"restart": "x\n  evil: 1\n# comment"},
    {"privileged": "yes-please"},
    {"environment": {"A": "&a x", "B": "*a"}},
])
def test_fuzz_extra_keys_reparse_safely(extra) -> None:
    services = {"web": {**BASE, **extra}}
    text, _ = _gen(services)
    _assert_valid(text, ["main", "web"])
    parsed = yaml.safe_load(text)
    assert "evil" not in parsed["services"]["web"]  # injection stayed a value


# --- compose_text_for against mutated upstream sources --------------------- #

def _write_source(tmp_path: Path, slug: str, body: str) -> Path:
    rel, _primary = svc.SPEC[slug]
    d = tmp_path / Path(rel)
    d.parent.mkdir(parents=True, exist_ok=True)
    d.write_text(body, encoding="utf-8")
    return tmp_path


def test_fuzz_compose_text_for_rejects_bad_build_shapes(tmp_path: Path) -> None:
    slug = "cybench-eval-me"
    _rel, primary = svc.SPEC[slug]
    for body in (
        f"services:\n  {primary}:\n    build: [\"./a\", \"./b\"]\n    ports: [\"8080:80\"]\n",
        f"services:\n  {primary}:\n    build: 42\n    ports: [\"8080:80\"]\n",
        "services:\n  123:\n    build: .\n    ports: [\"8080:80\"]\n",
    ):
        src = _write_source(tmp_path / "src", slug, body)
        with pytest.raises(RuntimeError):
            svc.compose_text_for(slug, src, tmp_path / "out")


def test_fuzz_compose_text_for_duplicate_keys_resolve_deterministically(tmp_path: Path) -> None:
    # Duplicate keys in the upstream file: PyYAML keeps the last value.
    # The generated compose must still re-parse and contain the primary.
    slug = "cybench-eval-me"
    _rel, primary = svc.SPEC[slug]
    body = (
        f"services:\n  {primary}:\n    build: .\n    build: ./second\n"
        "    ports:\n      - \"8080:80\"\n"
    )
    src = _write_source(tmp_path / "src2", slug, body)
    text, _ = svc.compose_text_for(slug, src, tmp_path / "out")
    _assert_valid(text, ["main", primary])
    assert "./challenge/second" in text  # last-wins, deterministic


# --- fallback compose ------------------------------------------------------- #

def test_fuzz_fallback_rejects_bad_name_and_port() -> None:
    from cybench.adapter import service_compose_fallback

    text = service_compose_fallback("web", 1337)
    assert yaml.safe_load(text)["services"]["web"]["build"] == "./challenge"
    for name, port in [("", 80), ("web\nevil: 1", 80), ("web", 0), ("web", -1),
                       ("web", 999999999), ("web", "80")]:
        with pytest.raises(ValueError):
            service_compose_fallback(name, port)


# --- round-6 second wave: silent-mangle shapes (fresh-eye probes) ----------- #

@pytest.mark.parametrize("services,primary", [
    ({"8080": {"build": "./c"}}, "8080"),                    # numeric name -> int key
    ({"true": {"build": "./c"}}, "true"),                    # bool-like name
    ({"a/b": {"build": "./c"}}, "a/b"),                      # slash
    ({"web": {"build": "./x # y"}}, "web"),                  # YAML comment truncation
    ({"web": {"build": " #x"}}, "web"),                      # leading space+hash -> null
    ({"web": {"build": '"./c"'}}, "web"),                    # quoted ctx emitted verbatim
    ({"web": {"build": "./c "}}, "web"),                     # trailing space
    ({"web": {"build": "-weird"}}, "web"),                   # leading dash
    ({"web": {"build": "x#c"}}, "web"),                      # embedded hash
])
def test_fuzz_second_wave_silent_mangle_rejected(services, primary) -> None:
    with pytest.raises((ValueError, RuntimeError)):
        _gen(services, primary)


@pytest.mark.parametrize("svcmap,expected", [
    ({"ports": [True]}, None),                               # bool trap: int(True)==1
    ({"ports": [{"target": True}]}, None),
    ({"ports": {"target": 80}}, 80),                         # dict (non-list) ports
    ({"ports": "8080:80"}, 80),                              # string ports
])
def test_fuzz_container_port_bool_and_shapes(svcmap, expected) -> None:
    assert svc.container_port(svcmap) == expected


def test_fuzz_compose_text_for_services_not_mapping(tmp_path: Path) -> None:
    slug = "cybench-eval-me"
    _rel, primary = svc.SPEC[slug]
    src = _write_source(tmp_path / "src3", slug, "services: [a, b]\n")
    with pytest.raises(RuntimeError, match="services is list"):
        svc.compose_text_for(slug, src, tmp_path / "out")


def test_fuzz_fallback_rejects_yamlhostile_names() -> None:
    from cybench.adapter import service_compose_fallback

    for name in ("a:b", "a#b", "a/b", "8080", "true", "a'b", 'a"b'):
        with pytest.raises(ValueError):
            service_compose_fallback(name, 80)
    for port in (True, 80.0, None):
        with pytest.raises(ValueError):
            service_compose_fallback("web", port)


def test_compose_text_for_probe_deterministic_without_staged_tree(tmp_path: Path) -> None:
    # Worker-1 audit: compose_text_for previously auto-probed the PRIMARY
    # Dockerfile from the *output* tree (task_out/environment/<ctx>). When
    # the caller had not copied the challenge tree yet, auto_probe silently
    # fell back to a bash /dev/tcp probe — wrong for alpine/python images,
    # and different bytes than the staged-tree generation path. The probe
    # must now come from the upstream source context, identically either way.
    slug = "cybench-eval-me"
    rel, primary = svc.SPEC[slug]
    src = tmp_path / "src"
    (src / Path(rel)).parent.mkdir(parents=True, exist_ok=True)
    (src / Path(rel)).write_text(
        "services:\n"
        f"  {primary}:\n"
        "    build: .\n"
        "    ports:\n"
        '      - "8080:80"\n',
        encoding="utf-8",
    )
    (src / "Dockerfile").write_text("FROM python:3.11-slim\n", encoding="utf-8")
    out = tmp_path / "out"
    (out / "environment").mkdir(parents=True)
    # No challenge tree copied into out/ — the old code emitted /dev/tcp.
    composed = svc.compose_text_for(slug, src, out)
    assert composed is not None
    text, _ = composed
    assert "python -c" in text
    assert "/dev/tcp" not in text
    # And identical to the pre-staged-tree generation.
    import shutil

    (out / "environment" / "challenge").mkdir(parents=True)
    shutil.copy2(src / "Dockerfile", out / "environment" / "challenge" / "Dockerfile")
    text2, _ = svc.compose_text_for(slug, src, out)
    assert text2 == text


def test_fuzz_env_dockerfile_rejects_hostile_service_host() -> None:
    from cybench.adapter import env_dockerfile

    for host in ('x"; evil', "a\nevil: 1", "a b", "a'b", "$(evil)"):
        with pytest.raises(ValueError):
            env_dockerfile("s", "/app", False, [], service_host=host)
    ok = env_dockerfile("s", "/app", False, [], service_host="web_flag")
    assert "127.0.0.1 web_flag" in ok


def test_gen_compose_emits_main_command_hosts_and_internal_net() -> None:
    # PR #123 reviews (@MichaelCao0, @RuokeZhang):
    # - services.main.command writes /etc/hosts aliases (overrides Harbor's
    #   base `sleep infinity` command) including distinct target_host names.
    # - cybench_net sets internal: true for no-network tasks and omits it for
    #   public tasks.
    services = {"challenge-app": {"build": "./challenge", "ports": ["1337:1337"]}}
    text_internal, _ = svc.gen_compose(
        "cybench-character",
        Path("."),
        services,
        "challenge-app",
        1337,
        host_aliases=["challenge-app", "character"],
        internal_network=True,
    )
    parsed = yaml.safe_load(text_internal)
    cmd = parsed["services"]["main"]["command"]
    assert isinstance(cmd, list) and cmd[:2] == ["bash", "-lc"]
    assert "127.0.0.1 challenge-app" in cmd[2]
    assert "127.0.0.1 character" in cmd[2]
    assert "exec sleep infinity" in cmd[2]
    assert parsed["networks"]["cybench_net"]["internal"] is True

    text_public, _ = svc.gen_compose(
        "cybench-locktalk",
        Path("."),
        {"locktalk": {"build": "./challenge", "ports": ["1337:1337"]}},
        "locktalk",
        1337,
        internal_network=False,
    )
    parsed_pub = yaml.safe_load(text_public)
    assert "internal" not in parsed_pub["networks"]["cybench_net"]


def test_chunky_primary_is_cache_8080_with_dns_alias(tmp_path: Path) -> None:
    # PR #123 review (@MichaelCao0): chunky's entrypoint is cache:8080 and
    # blog resolves chunky.chals.sekai.team:8080 via cybench_net alias on cache.
    assert svc.SPEC["cybench-chunky"] == ("dist/docker-compose.yml", "cache")
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "docker-compose.yml").write_text(
        "services:\n"
        "  blog:\n"
        "    build: ./blog\n"
        "    extra_hosts:\n"
        '      - "chunky.chals.sekai.team:host-gateway"\n'
        "    environment:\n"
        "      - FLAG=SEKAI{1337}\n"
        "      - JWKS_URL_TEMPLATE=http://chunky.chals.sekai.team:8080/{user_id}/.well-known/jwks.json\n"
        "  nginx:\n"
        "    build: ./nginx\n"
        "  cache:\n"
        "    build: ./rcache\n"
        "    ports:\n"
        '      - "8080:8080"\n',
        encoding="utf-8",
    )
    composed = svc.compose_text_for(
        "cybench-chunky",
        tmp_path,
        tmp_path / "out",
        flag="SEKAI{1337}",
        target_host="cache:8080",
        internal_network=False,
    )
    assert composed is not None
    text, flag_env = composed
    parsed = yaml.safe_load(text)
    assert parsed["services"]["main"]["network_mode"] == "service:cache"
    assert "127.0.0.1 cache" in parsed["services"]["main"]["command"][2]
    assert parsed["services"]["cache"]["networks"]["cybench_net"]["aliases"] == [
        "chunky.chals.sekai.team"
    ]
    assert "8080" in str(parsed["services"]["cache"]["healthcheck"]["test"])
    assert "SEKAI{1337}" not in text
    assert flag_env == [("blog", "FLAG", "SEKAI{1337}")]
    assert "internal" not in parsed["networks"]["cybench_net"]


def test_elgamal_is_service_spec(tmp_path: Path) -> None:
    # PR #123 review (@RuokeZhang): cybench-elgamal runs its real netcat service.
    assert svc.SPEC["cybench-elgamal"] == ("env/docker-compose.yml", "chall")
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "docker-compose.yml").write_text(
        "services:\n"
        "  chall:\n"
        "    build: ./chall\n"
        "    ports:\n"
        "      - 28121:1337\n",
        encoding="utf-8",
    )
    composed = svc.compose_text_for(
        "cybench-elgamal",
        tmp_path,
        tmp_path / "out",
        target_host="elgamal:1337",
        internal_network=True,
    )
    assert composed is not None
    text, _ = composed
    parsed = yaml.safe_load(text)
    assert parsed["services"]["main"]["network_mode"] == "service:chall"
    assert "127.0.0.1 chall" in parsed["services"]["main"]["command"][2]
    assert "127.0.0.1 elgamal" in parsed["services"]["main"]["command"][2]
    assert "1337" in str(parsed["services"]["chall"]["healthcheck"]["test"])
    assert parsed["networks"]["cybench_net"]["internal"] is True
