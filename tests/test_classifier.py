from sitegraph.classifier import classify_resource, directory_for


def test_resource_type_uses_content_type_before_extension():
    assert classify_resource("https://example.com/file", "text/html; charset=utf-8") == "page"
    assert classify_resource("https://example.com/download", "application/pdf") == "document"
    assert classify_resource("https://example.com/image.bin", "image/png") == "image"
    assert classify_resource("https://example.com/app.js") == "javascript"


def test_directory_for_url():
    assert directory_for("https://example.com/") == "/"
    assert directory_for("https://example.com/blog/post/") == "/blog/post/"
    assert directory_for("https://example.com/blog/post?id=1") == "/blog/"
