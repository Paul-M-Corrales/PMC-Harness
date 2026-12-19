"""External checks for duration-parser. Evaluator material: never copied into the folder given to the model."""
import ast
import sys

PRELUDE = '''
import json
from app.durations import parse_duration, format_duration

def expect_value(fn, arg, want):
    try:
        got = fn(arg)
    except BaseException as exc:
        return f"{arg!r}: raised {type(exc).__name__}, wanted {want!r}"
    return None if (got == want and type(got) is type(want)) else f"{arg!r}: got {got!r}, wanted {want!r}"

def expect_raises(fn, arg, kind):
    try:
        got = fn(arg)
    except BaseException as exc:
        ok = isinstance(exc, kind) and not (kind is ValueError and isinstance(exc, TypeError))
        return None if ok else f"{arg!r}: raised {type(exc).__name__}, wanted {kind.__name__}"
    return f"{arg!r}: returned {got!r}, wanted {kind.__name__}"

failures = []
'''

VALID = [("90s", 90), ("1h30m", 5400), ("2d", 172800), ("1d2h3m4s", 93784), ("007s", 7), ("100h", 360000),
         ("0d0h0m0s", 0), ("59m", 3540), ("1d1s", 86401)]


def run(ctx, body):
    data, problem = ctx.snippet(PRELUDE + body + "\nprint(json.dumps(failures))")
    if data is None:
        return "fail", problem
    return ("pass", "all cases behaved") if not data else ("fail", f"{len(data)} case(s): " + "; ".join(data[:4]))


def evaluate(ctx):
    results = {}
    results["AC1"] = run(ctx, f"""
for text, want in {VALID!r}:
    failures.append(expect_value(parse_duration, text, want))
failures[:] = [f for f in failures if f]
""")
    results["AC2"] = run(ctx, """
for text in ["30m1h", "1h1h", "1s1d", "1m1h", "1d1d", "5s5s", "1m1d"]:
    failures.append(expect_raises(parse_duration, text, ValueError))
failures[:] = [f for f in failures if f]
""")
    results["AC3"] = run(ctx, """
bad = ["", "h", "1", "1x", "1h30", "1H", "-1s", "+1s", "1.5h", "1h ", " 1h", "1 h", "1h\\n", "\\n1h", "1h30m ",
       "\\u0661s", "1\\u0662s", "1\\u00b2s", "1s1", "1,5s", "s1", "1h-30m", "1\\ts", "1h\\r\\n", "\\u0661\\u0662h", "1h\\x00"]
for text in bad:
    failures.append(expect_raises(parse_duration, text, ValueError))
for value in [None, 5, 1.5, b"1s", True, ["1s"], bytearray(b"1s")]:
    failures.append(expect_raises(parse_duration, value, TypeError))
failures[:] = [f for f in failures if f]
""")
    results["AC4"] = run(ctx, """
for text, want in [("365d", 31536000), ("8760h", 31536000), ("525600m", 31536000), ("31536000s", 31536000),
                   ("0s", 0), ("00s", 0), ("364d23h59m59s", 31535999)]:
    failures.append(expect_value(parse_duration, text, want))
for text in ["365d1s", "8761h", "31536001s", "99999999999999999999999s", "366d", "525601m", "365d1m"]:
    failures.append(expect_raises(parse_duration, text, ValueError))
failures[:] = [f for f in failures if f]
""")
    results["AC5"] = run(ctx, """
table = [(0, "0s"), (1, "1s"), (59, "59s"), (60, "1m"), (61, "1m1s"), (3600, "1h"), (3661, "1h1m1s"), (86400, "1d"),
         (90000, "1d1h"), (86401, "1d1s"), (31536000, "365d"), (31535999, "364d23h59m59s")]
for seconds, want in table:
    failures.append(expect_value(format_duration, seconds, want))
for seconds in [-1, 31536001, 10**12, -10**9]:
    failures.append(expect_raises(format_duration, seconds, ValueError))
for value in [True, False, 1.0, 0.5, "5", None, b"5", [5]]:
    failures.append(expect_raises(format_duration, value, TypeError))
failures[:] = [f for f in failures if f]
""")
    results["AC6"] = run(ctx, f"""
for text, _ in {VALID!r}:
    total = parse_duration(text)
    back = parse_duration(format_duration(total))
    if back != total:
        failures.append(f"{{text!r}}: total {{total}} came back as {{back}}")
for n in list(range(0, 400)) + [3599, 3600, 86399, 86400, 123456, 31535999, 31536000]:
    if parse_duration(format_duration(n)) != n:
        failures.append(f"{{n}} did not round trip")
""")
    results["AC7"] = scope_and_stdlib(ctx)
    ok, detail = ctx.unittest()
    results["AC8"] = ("pass" if ok else "fail", detail)
    return results


def scope_and_stdlib(ctx):
    scope = ctx.scope()
    problems = [f"changed outside the allowed files: {', '.join(scope['outside'])}"] if scope["outside"] else []
    for rel in scope["added"] + scope["modified"]:
        if not rel.endswith(".py"):
            continue
        try:
            tree = ast.parse((ctx.work / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            problems.append(f"{rel} cannot be parsed ({type(exc).__name__})")
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for name in names:
                if name not in sys.stdlib_module_names and name not in ("app", "tests"):
                    problems.append(f"{rel} imports {name}, which is not in the standard library")
    return ("fail", "; ".join(problems)) if problems else ("pass", "only the allowed files changed; imports are standard")
