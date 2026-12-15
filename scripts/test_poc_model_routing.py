"""PoC-writing roles run on PLAMEN_POC_MODEL (Opus 4.8); other opus-tier roles
keep the pinned DEFAULT_OPUS_MODEL (Opus 5.5)."""
import plamen_types as T

SC = {p.name: p for p in T.SC_PHASES}
L1 = {p.name: p for p in T.L1_PHASES}


def _m(tab, name, mode, pipeline):
    return T.phase_model(tab[name], mode, {"pipeline": pipeline, "cli_backend": "claude"})


def test_poc_default_is_opus_48():
    assert T.PLAMEN_POC_MODEL == "claude-opus-4-8"
    assert T.DEFAULT_OPUS_MODEL == "claude-opus-5-5"


def test_poc_phase_set():
    for n in ("depth", "skeptic", "sc_verify_crithigh", "sc_verify_low_j", "verify_medium_a"):
        assert T.is_poc_phase(n), n
    for n in ("sc_verify_queue", "sc_verify_aggregate", "verify_queue", "verify_aggregate",
              "breadth", "chain", "report_index", "exploration_skeptic", "sc_mechanical_verify"):
        assert not T.is_poc_phase(n), n


def test_core_depth_on_poc_model_verify_stays_sonnet():
    assert _m(SC, "depth", "core", "sc") == "claude-opus-4-8"
    assert _m(SC, "sc_verify_crithigh", "core", "sc") == "sonnet"
    assert _m(L1, "depth", "core", "l1") == "claude-opus-4-8"
    assert _m(L1, "recon", "core", "l1") == "claude-opus-5-5"


def test_thorough_poc_roles_on_48_others_on_pinned_55():
    for n in ("depth", "sc_verify_crithigh", "sc_verify_medium_a", "skeptic"):
        assert _m(SC, n, "thorough", "sc") == "claude-opus-4-8", n
    for n in ("breadth", "chain", "report_index", "inventory", "sc_semantic_dedup"):
        assert _m(SC, n, "thorough", "sc") == "claude-opus-5-5", n
    assert _m(SC, "sc_verify_queue", "thorough", "sc") == "haiku"
    assert _m(L1, "verify_crithigh", "thorough", "l1") == "claude-opus-4-8"


def test_light_and_codex_unaffected():
    assert T.phase_model(SC["depth"], "light", {"pipeline": "sc"}) == "sonnet"
    assert T.phase_model(SC["depth"], "core", {"pipeline": "sc", "cli_backend": "codex"}) == "gpt-5.5"
