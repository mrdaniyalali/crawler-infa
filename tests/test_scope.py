from sitegraph import scope


def test_normalize_url_resolves_and_removes_fragment():
    assert scope.normalize_url("../about#team", "https://example.com/docs/") == "https://example.com/about"


def test_normalize_url_rejects_non_web_and_unsafe_ports():
    assert scope.normalize_url("ftp://example.com/file") is None
    assert scope.normalize_url("http://example.com:8080/") is None
    assert scope.normalize_url("https://user:pass@example.com/") is None


def test_scope_requires_explicit_subdomain_authorization(monkeypatch):
    monkeypatch.setattr(scope, "is_public_host", lambda host: True)
    target = scope.Scope("https://example.com")
    assert target.allows("https://example.com/contact")
    assert not target.allows("https://docs.example.com/")
    assert not target.allows("https://example.org/")

    expanded = scope.Scope("https://example.com", {"docs.example.com"})
    assert expanded.allows("https://docs.example.com/guide")
    assert not expanded.allows("https://other.example.com/")


def test_scope_rejects_unrelated_subdomain(monkeypatch):
    monkeypatch.setattr(scope, "is_public_host", lambda host: True)
    try:
        scope.Scope("https://example.com", {"not-example.net"})
    except scope.ScopeError:
        pass
    else:
        raise AssertionError("Unrelated host should be rejected")
