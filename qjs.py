"""QuickJS integration test script"""

import json
import pathlib
import shutil
import subprocess
import sys
import time

QJS = shutil.which("qjs")

if not QJS:
    print("qjs not found in PATH")
    sys.exit(1)

# TODO @everyone: Keep this in sync with yt-dlp (yt_dlp/extractor/youtube/_video.py)
DEFAULT_VARIANTS = ["tv", "tv_tcl"]


class FailedTest(Exception):
    pass


def hex_to_sig(value):
    return bytes.fromhex(value).decode()


def sig_to_hex(value):
    return value.encode().hex().upper()


tests_path = pathlib.Path("./tests.json")
script_path = pathlib.Path("./qjs-test.js")
core_js_path = pathlib.Path("./dist/yt.solver.core.min.js")
lib_js_path = pathlib.Path("./dist/yt.solver.lib.min.js")

if not tests_path.is_file():
    print(f"{tests_path} not found! generate it with deno/node")
    sys.exit(1)

for js in (core_js_path, lib_js_path):
    if not js.is_file():
        print(f"{js} not found! ejs needs to be bundled")
        sys.exit(1)

lib_js_code = lib_js_path.read_text()
core_js_code = core_js_path.read_text()

with tests_path.open("rb") as f:
    tests = json.load(f)

passed = []
failed = {}
started = time.time()

for test in tests:
    player = test["player"]
    challenge_requests = []
    expected = {}

    for challenge_type in ("n", "sig"):
        if challenge_type not in test:
            continue
        inp = test[challenge_type][0]["input"]
        exp = test[challenge_type][0]["expected"]
        if challenge_type == "sig":
            inp = hex_to_sig(inp)
            exp = hex_to_sig(exp)
        challenge_requests.append({"type": challenge_type, "challenges": [inp]})
        expected[inp] = exp

    # quickjs is quite slow so only test the yt-dlp default (or first) variant from each test
    variants = test.get("variants", DEFAULT_VARIANTS)
    variant = next((v for v in variants if v in DEFAULT_VARIANTS), variants[0])
    identifier = f"{player}-{variant}"
    padding = "." * (30 - len(identifier))

    data = {
        "type": "player",
        "player": pathlib.Path(
            f"./src/yt/solver/test/players/{identifier}"
        ).read_text(),
        "output_preprocessed": False,
        "requests": challenge_requests,
    }
    script_path.write_text(f"""\
        {lib_js_code}
        function require(name) {{
          const result = (lib?.lib ?? lib)[name];
          if (!result) {{
            throw `Missing library: ${{name}}`;
          }}
          return result;
        }}
        if (typeof structuredClone !== "function") {{
          function structuredClone(x) {{ return JSON.parse(JSON.stringify(x)); }}
        }}
        {core_js_code}
        console.log(JSON.stringify(jsc.default({json.dumps(data)})));
        """)

    try:
        try:
            output = json.loads(
                subprocess.check_output(
                    [QJS, "--script", str(script_path)],
                    text=True,
                    stderr=subprocess.PIPE,
                )
            )
        except (json.JSONDecodeError, subprocess.CalledProcessError) as error:
            if isinstance(error, subprocess.CalledProcessError):
                errnote = error.stderr or str(error.output)
            else:
                errnote = str(error)
            raise FailedTest(errnote)

        if output["type"] == "error":
            raise FailedTest(output["error"])

        responses = output["responses"]
        for response in responses:
            if response["type"] == "error":
                raise FailedTest(response["error"])
            for challenge, result in response["data"].items():
                exp = expected[challenge]
                if result != exp:
                    got = result
                    if len(exp) > 30:
                        got = got and sig_to_hex(got)
                        exp = sig_to_hex(exp)
                    raise FailedTest(f"expected {exp!r}, got {got!r}")

        print(f"{identifier} {padding} PASS")
        passed.append(identifier)

    except FailedTest as failure:
        print(f"{identifier} {padding} FAIL")
        failed[identifier] = str(failure)

print(f"elapsed: {round(time.time() - started, 2)}s")
print(f"tested:  {len(passed) + len(failed)}")
print(f"passed:  {len(passed)}")
print(f"failed:  {len(failed)}")

if failed:
    print(json.dumps(failed, indent=2))
    sys.exit(1)
