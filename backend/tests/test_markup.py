from letterboxd_mate.markup import safe_html


def test_keeps_formatting_and_drops_the_rest():
    assert safe_html("<p>Great <b>film</b>, <em>really</em>.</p><p>See it<br />twice</p>") == (
        "Great <b>film</b>, <em>really</em>.\n\nSee it\ntwice"
    )
    assert (
        safe_html('<span class="x" style="color:red">plain</span> <img src="x"> text')
        == "plain  text"
    )
    assert safe_html("<h2>Title</h2><ul><li>a</li><li>b</li></ul>") == "Title\n\na\nb"


def test_text_is_escaped():
    assert safe_html("a &lt; b &amp; <b>c</b>") == "a &lt; b &amp; <b>c</b>"
    assert safe_html("1 < 2 > 1") == "1 &lt; 2 &gt; 1"


def test_links_only_http_and_only_href():
    assert safe_html('<a href="https://x.org/a?b=1&c=2" onclick="evil()">x</a>') == (
        '<a href="https://x.org/a?b=1&amp;c=2">x</a>'
    )
    assert safe_html('<a href="javascript:alert(1)">x</a>') == "x"
    assert safe_html('<a href="https://a.org"><a href="https://b.org">x</a></a>') == (
        '<a href="https://a.org">x</a>'
    )


def test_script_and_style_are_dropped_with_their_content():
    assert safe_html("a<script>alert(1)</script>b<style>p{}</style>c") == "abc"


def test_unbalanced_tags_are_closed():
    assert safe_html("<b>bold <i>both</b> after") == "<b>bold <i>both</i></b> after"
    assert safe_html("<b>never closed") == "<b>never closed</b>"
    assert safe_html("stray </b> end") == "stray  end"


def test_code_stands_alone_and_nested_quotes_are_flattened():
    assert safe_html("<b>x <code>c</code></b>") == "<b>x c</b>"
    assert safe_html("<code>a <b>b</b></code>") == "<code>a b</code>"
    assert safe_html("<blockquote>a <blockquote>b</blockquote> c</blockquote>") == (
        "<blockquote>a b c</blockquote>"
    )
    assert safe_html("<code>c</code>", allow_code=False) == "c"


def test_limit_shortens_and_closes_tags():
    out = safe_html("<b>" + "x" * 50 + "</b> and more", limit=10)
    assert out == "<b>" + "x" * 10 + "…</b>"
    assert safe_html("short", limit=10) == "short"
