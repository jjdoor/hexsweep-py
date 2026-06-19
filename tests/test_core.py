from hexsweep import core


def scan(text, ext, allow=None, strict=False):
    return core.scan_text(text, "f." + ext, ext, {"allow": core.build_allow(allow or []), "strict": strict})


def lits(fs):
    return [f["literal"] for f in fs]


def test_hex_lengths():
    f = scan("a: #abc #abcd #aabbcc #aabbccdd #12345 #1234567 #deadbeef0;", "css")
    assert lits(f) == ["#abc", "#abcd", "#aabbcc", "#aabbccdd"]


def test_categories():
    f = scan("a: #abc; b: #aabb; c: #aabbcc; d: #aabbccdd; e: rgb(1,2,3); g: hsla(1,2%,3%,.4);", "css")
    assert [x["category"] for x in f] == ["hex3", "hex4", "hex6", "hex8", "rgb", "hsla"]


def test_functional():
    f = scan("a: rgb(255, 0, 0); b: rgba(0,0,0,.5); c: hsl(210 100% 50% / 50%);", "scss")
    assert lits(f) == ["rgb(255, 0, 0)", "rgba(0,0,0,.5)", "hsl(210 100% 50% / 50%)"]


def test_id_selector_vs_value():
    f = scan("#fff { color: #fff; }", "css")
    assert len(f) == 1
    assert f[0]["column"] == core.byte_len("#fff { color: ") + 1


def test_selector_list_and_box_shadow():
    assert len(scan("#abc, #def { x: 1 }", "css")) == 0
    assert len(scan("a { box-shadow: 0 0 #000, 0 0 #111; }", "css")) == 2


def test_url_reference_skipped():
    assert len(scan("a { fill: url(#a1b2c3); }", "css")) == 0
    assert len(scan("a { mask: url(#deadbe) }", "css")) == 0


def test_definitions_exempt_by_default():
    css = ":root { --primary: #3f82f0; } .x { color: #3f82f0; }"
    assert [x["property"] for x in scan(css, "css")] == ["color"]
    assert [x["isDefinition"] for x in scan(css, "css", strict=True)] == [True, False]


def test_scss_less_var_defs():
    assert len(scan("$brand: #3f82f0;", "scss")) == 0
    assert len(scan("@brand: #3f82f0;", "less")) == 0
    assert len(scan("$brand: #3f82f0;", "scss", strict=True)) == 1


def test_comments_blanked():
    assert len(scan("a { color: #fff; /* #deadbe */ }", "css")) == 1
    assert len(scan("a: #fff // #deadbe\n", "scss")) == 1
    assert len(scan('x; // #deadbe\nconst c = "#abc";', "js")) == 1
    assert len(scan("a /* #dead\n beef */ b: #fff;", "css")) == 1
    assert len(scan("<p>x</p><!-- #deadbe -->", "html")) == 0


def test_strings_kept():
    assert len(scan("const s = { color: '#abc' };", "tsx")) == 1
    assert len(scan("const s = `color:#abcdef`;", "tsx")) == 1
    assert len(scan('const u = "http://x#abcdef";', "js")) == 0


def test_byte_column_astral_safe():
    f = scan("x😀: #fff;", "css")
    assert len(f) == 1
    assert f[0]["column"] == core.byte_len("x😀: ") + 1


def test_line_normalize_crlf_cr():
    f = scan("a:#fff;\r\nb:#000;\rc:#111;", "css")
    assert [x["line"] for x in f] == [1, 2, 3]


def test_allowlist_case_shorthand():
    assert len(scan("a: #FFF; b: #ffffff; c: #000;", "css", allow=["#fff"])) == 1


def test_strip_comments_positions():
    src = "a/* xx */b\n// y\nc"
    out = core.strip_comments(src, "js")
    assert len(out) == len(src)
    assert out == "a        b\n    \nc"


def test_normalize_color():
    assert core.normalize_color("#ABC") == "#aabbcc"
    assert core.normalize_color("#AbCd") == "#aabbccdd"
    assert core.normalize_color("#A1B2C3") == "#a1b2c3"
    assert core.normalize_color("RGB(1, 2, 3)") == "rgb(1,2,3)"


def test_sort_findings():
    fs = [
        {"file": "b.css", "line": 1, "column": 1}, {"file": "a.css", "line": 2, "column": 1},
        {"file": "a.css", "line": 1, "column": 5}, {"file": "a.css", "line": 1, "column": 2},
    ]
    s = core.sort_findings(fs)
    assert [f"{x['file']}:{x['line']}:{x['column']}" for x in s] == ["a.css:1:2", "a.css:1:5", "a.css:2:1", "b.css:1:1"]


def test_f1_allow_functional_paren_split():
    assert core.split_color_list("#000,rgb(0,0,0),#fff") == ["#000", "rgb(0,0,0)", "#fff"]
    assert len(scan(".a { color: rgb(0, 0, 0); }", "css", allow=["rgb(0,0,0)"])) == 0


def test_f2_id_selector_gate_fragment_scoped():
    assert len(scan("a:hover, #beef { color: red; }", "css")) == 0
    assert len(scan(".foo::before, #abc123 { x: 1 }", "css")) == 0
    assert len(scan("input:focus #fff { x: 1 }", "css")) == 0
    assert len(scan("a:hover { color: #beef0a; }", "css")) == 1


def test_f3_functional_left_boundary():
    assert len(scan(".a { width: brgb(0,0,0); }", "scss")) == 0
    assert len(scan(".a { x: to-hsl(10deg); }", "scss")) == 0
    assert len(scan(".a { color: rgb(0,0,0); }", "css")) == 1


def test_json_and_report_shapes():
    f = scan("a { color: #fff; }", "css")
    summary = core.summarize(f, 1)
    j = core.to_json(f, summary)
    assert j["version"] == 1
    assert j["summary"] == {"filesScanned": 1, "filesWithFindings": 1, "findingCount": 1}
    assert j["findings"][0]["literal"] == "#fff"
    assert "1 hardcoded color in 1 file" in core.format_report(f, summary, None, {})
    assert "no hardcoded colors found" in core.format_report([], core.summarize([], 3), None, {})
