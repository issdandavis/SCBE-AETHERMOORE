"""loomfn: arrays (data structures) and user-defined functions (call/return, recursion) emit +
run identically across language faces.

The Python interpreter of the IR is the reference; emitted faces are RUN and compared. Reference,
parsing, array semantics, and recursion are checked unconditionally; js/rust agreement runs only
when the toolchain is present (skipped otherwise, never faked).
"""

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from python.scbe.loomfn import EXAMPLES, _index, emit, interpret, parse, verify  # noqa: E402

_HAVE_NODE = shutil.which("node") is not None
_HAVE_RUST = shutil.which("rustc") is not None

_EXPECT = {
    "array_sum": 15.0,
    "array_max": 9.0,
    "add_fn": 7.0,
    "factorial_recursive": 120.0,
    "fib_recursive": 55.0,
    "sum_array_fn": 60.0,
}


def _ref(name):
    return interpret(parse(EXAMPLES[name]))[-1]


# --- data structures (arrays) --------------------------------------------------


def test_reference_arrays_build_index_and_aggregate():
    assert _ref("array_sum") == 15.0  # push 1..5, then sum the array
    assert _ref("array_max") == 9.0  # index every element, keep the max


def test_array_ops_round_trip():
    # set overwrites by index; get reads it back; alen tracks length
    prog = parse(
        "arr a / const v 5 / push a v / const v 9 / push a v / const i 0 / const w 42 / set a i w / "
        "get r a i / alen n a / print r / halt"
    )
    assert interpret(prog)[-1] == 42.0
    prog2 = parse("arr a / const v 5 / push a v / const v 9 / push a v / alen n a / print n / halt")
    assert interpret(prog2)[-1] == 2.0


def test_array_words_replace_outputs_after_reading_inputs():
    prog = parse(
        "strlit ids axbx / chr needle x / whereeq ids ids needle / reverse ids ids / "
        "strlit payload ABCD / gather ids payload ids / prints ids / "
        "arr ix / const i 2.8 / push ix i / const i -0.5 / push ix i / const i 2 / push ix i / "
        "gather payload payload ix / prints payload / "
        "arr both / const i 1 / push both i / const i 0 / push both i / gather both both both / "
        "get first both i / print first / "
        "arr empty / reverse ids empty / whereeq ids ids needle / gather payload empty ids / "
        "alen n payload / print n / halt"
    )
    assert interpret(prog) == ["DB", "CAC", 0.0, 0.0]


@pytest.mark.parametrize("source", ["whereeq out ids", "gather out values indices extra", "reverse out"])
def test_array_word_arity(source):
    with pytest.raises(ValueError, match="expects"):
        parse(source)


@pytest.mark.parametrize("face,tool", [("python", None), ("javascript", "node"), ("rust", "rustc")])
def test_array_words_run_in_emitted_face(face, tool):
    if tool and not shutil.which(tool):
        pytest.skip(f"{tool} needed")
    # Reused input names exercise aliasing. The order and multiplicity of the
    # resulting payload make a wrong match position or overwritten input visible.
    prog = parse(
        "strlit ids axbx / chr needle x / whereeq ids ids needle / reverse ids ids / "
        "const last 1.9 / push ids last / const first -0.5 / push ids first / "
        "strlit payload ABCD / gather payload payload ids / prints payload / halt"
    )
    assert verify(prog, faces=(face,))["results"][face] == {"status": "AGREE", "value": "DBBA"}
    # An invalid index late in the selection stops execution before the sentinel.
    for index in ("-1", "2"):
        invalid = parse(
            f"strlit values AB / arr ix / const x 0 / push ix x / const x {index} / push ix x / "
            "gather ix values ix / const sentinel 999 / print sentinel / halt"
        )
        with pytest.raises(IndexError, match="out of contract"):
            interpret(invalid)
        result = verify(invalid, faces=(face,))
        assert result["verified"] == []
        assert result["results"][face] == {"status": "NO_REFERENCE", "value": None}


# --- user-defined functions (call / return / recursion) ------------------------


def test_reference_functions_and_recursion():
    assert _ref("add_fn") == 7.0  # 2-arg function
    assert _ref("factorial_recursive") == 120.0  # 5! via recursion
    assert _ref("fib_recursive") == 55.0  # fib(10), two recursive calls per frame


def test_recursion_uses_independent_frames():
    # if frames were not saved/restored, n would be clobbered by the recursive call and 5! would be wrong
    assert _ref("factorial_recursive") == 120.0
    assert _ref("sum_array_fn") == 60.0  # a function reading a shared (heap) array


def test_unknown_op_and_unknown_function_raise():
    with pytest.raises(ValueError, match="unknown op"):
        parse("frobnicate a b")
    with pytest.raises(ValueError, match="unknown function"):
        interpret(parse("call r nope / halt"))


# --- strings (a string is an array of char codes) ------------------------------


def test_strlit_loads_a_string_as_char_codes():
    # strlit builds the code-point array; get reads one code back
    assert interpret(parse("strlit s abc / const i 0 / get c s i / print c / halt"))[-1] == 97.0  # 'a'
    assert interpret(parse("strlit s abc / alen n s / print n / halt"))[-1] == 3.0  # length
    assert interpret(parse("strlit s / alen n s / print n / halt"))[-1] == 0.0  # empty string


def test_chr_gives_a_char_code():
    assert interpret(parse("chr d a / print d / halt"))[-1] == 97.0
    assert interpret(parse("chr d z / print d / halt"))[-1] == 122.0


def test_reference_string_programs():
    assert _ref("str_len") == 5.0  # len('hello')
    assert _ref("vowel_count") == 3.0  # 'programming' -> o, a, i


@pytest.mark.skipif(not (_HAVE_NODE and _HAVE_RUST), reason="node+rustc needed")
def test_string_program_agrees_across_faces():
    # the real point: a string program computes the same answer in python, js, and rust
    r = verify(parse(EXAMPLES["vowel_count"]))
    assert r["reference"] == 3.0
    assert r["verified_count"] == 3 and not r["disagree"]


# --- text OUTPUT (prints): the verified answer can now be a string --------------


def test_prints_makes_the_answer_text():
    assert _ref("string_reverse") == "olleh"  # read s back-to-front, print the new string
    assert _ref("string_concat") == "foobar"  # concat then prints
    # prints decodes the code array; concat appends B onto A in place
    assert interpret(parse("strlit a ab / strlit b cd / concat a b / prints a / halt"))[-1] == "abcd"


def test_text_answer_is_compared_as_an_exact_string():
    # the reference is a str, so verify compares strings (not floats) and python matches unconditionally
    r = verify(parse(EXAMPLES["string_reverse"]), faces=("python",))
    assert r["reference"] == "olleh"
    assert r["results"]["python"] == {"status": "AGREE", "value": "olleh"}


def test_numeric_answers_still_compare_as_numbers():
    # regression: adding the text path must not break numeric verification
    r = verify(parse(EXAMPLES["factorial_recursive"]), faces=("python",))
    assert r["reference"] == 120.0
    assert r["results"]["python"] == {"status": "AGREE", "value": 120.0}


@pytest.mark.skipif(not (_HAVE_NODE and _HAVE_RUST), reason="node+rustc needed")
def test_text_output_agrees_across_faces():
    # "olleh" in python must equal "olleh" in js and rust -- text answers are cross-face verified too
    for name in ("string_reverse", "string_concat"):
        r = verify(parse(EXAMPLES[name]))
        assert isinstance(r["reference"], str)
        assert r["verified_count"] == 3 and not r["disagree"]


# --- emit + cross-face agreement ----------------------------------------------


def test_emit_produces_a_dispatch_loop_for_each_face():
    prog = parse(EXAMPLES["factorial_recursive"])
    assert "while 0 <= pc" in emit(prog, "python")
    assert "while (pc >= 0" in emit(prog, "javascript")
    assert "while pc >= 0" in emit(prog, "rust")


def test_python_face_matches_reference_unconditionally():
    for name in ("array_sum", "factorial_recursive", "sum_array_fn"):
        r = verify(parse(EXAMPLES[name]), faces=("python",))
        assert r["reference"] == _EXPECT[name]
        assert r["results"]["python"] == {"status": "AGREE", "value": _EXPECT[name]}


@pytest.mark.skipif(not _HAVE_NODE, reason="node not installed")
def test_javascript_face_agrees_on_arrays_and_recursion():
    for name in ("array_max", "factorial_recursive", "fib_recursive", "sum_array_fn"):
        r = verify(parse(EXAMPLES[name]), faces=("javascript",))
        assert r["results"]["javascript"] == {"status": "AGREE", "value": _EXPECT[name]}


@pytest.mark.skipif(not _HAVE_RUST, reason="rustc not installed")
def test_rust_face_agrees_on_arrays_and_recursion():
    for name in ("array_max", "factorial_recursive", "fib_recursive", "sum_array_fn"):
        r = verify(parse(EXAMPLES[name]), faces=("rust",))
        assert r["results"]["rust"] == {"status": "AGREE", "value": _EXPECT[name]}


# --- index contract: the one place the faces genuinely disagree must never be silently "verified" ----


def test_index_contract_helper_truncates_and_rejects_out_of_contract():
    # in-bounds, non-negative: ok (fractional truncates toward zero, matching int())
    assert _index(2.0, 5, "get") == 2
    assert _index(2.9, 5, "get") == 2
    assert _index(-0.5, 5, "get") == 0  # truncates to 0 -- still in contract (all three faces agree)
    # truncates negative (Python wraps, JS undefined, Rust saturates to 0) and OOB -> reject
    for bad in (-1.0, -1.5, 5.0, 100.0):
        with pytest.raises(IndexError, match="out of contract"):
            _index(bad, 5, "get")


def test_out_of_bounds_index_is_a_reference_error_not_a_silent_pass():
    # get index 5 from a length-1 array: Python raises, JS is undefined, Rust panics -- three behaviours.
    # The reference enforces the contract, so verify reports reference_error and certifies NOTHING.
    prog = parse("arr a / const v 3 / push a v / const i 5 / get r a i / print r / halt")
    with pytest.raises(IndexError):
        interpret(prog)
    r = verify(prog, faces=("python",))
    assert r["reference_error"] is not None and r["reference"] is None
    assert r["verified"] == []  # an out-of-contract program is never "verified"


def test_reference_exception_does_not_crash_the_verifier():
    # the guard: a reference that raises must surface as reference_error, not propagate out of verify().
    prog = parse("arr a / const i 0 / get r a i / print r / halt")  # get from an empty array
    r = verify(prog, faces=("python",))
    assert r["reference_error"] is not None
    assert all(res["status"] != "AGREE" for res in r["results"].values())
