from sitegraph.extractor import extract_css, extract_html, find_endpoints


def test_html_extracts_links_assets_forms_and_metadata():
    html = """
    <html><head><title>Store</title>
      <link rel="canonical" href="/shop">
      <meta name="generator" content="ExampleCMS 2.0">
      <link rel="stylesheet" href="/assets/site.css">
      <script src="/assets/app.js"></script>
    </head><body>
      <a href="/products">Products</a>
      <img src="/img/logo.png" srcset="/img/logo@2x.png 2x">
      <form action="/search" method="get"><input name="q"></form>
      <script>fetch("/api/v1/items");</script>
    </body></html>
    """
    result = extract_html(html, "https://example.com/")
    assert result.title == "Store"
    assert result.canonical == "https://example.com/shop"
    assert ("https://example.com/products", "links_to") in result.links
    assert ("https://example.com/assets/app.js", "loads") in result.assets
    assert any("logo@2x.png" in asset[0] for asset in result.assets)
    assert result.forms[0]["action"] == "https://example.com/search"
    assert result.forms[0]["fields"][0]["name"] == "q"
    assert ("ExampleCMS", "meta generator: ExampleCMS 2.0") in result.technologies
    assert ("https://example.com/api/v1/items", "api") in result.endpoints


def test_javascript_endpoint_discovery_handles_relative_and_absolute_urls():
    found = find_endpoints(
        'fetch("/api/v2/users"); const graph = "/graphql"; const socket = "wss://example.com/live";',
        "https://example.com/app.js",
    )
    assert ("https://example.com/api/v2/users", "api") in found
    assert ("https://example.com/graphql", "graphql") in found
    assert ("wss://example.com/live", "websocket") in found


def test_css_extracts_imports_and_urls():
    refs = extract_css(
        '@import "/css/theme.css"; .logo{background:url("../img/logo.svg")}',
        "https://example.com/css/main.css",
    )
    assert "https://example.com/css/theme.css" in refs
    assert "https://example.com/img/logo.svg" in refs
