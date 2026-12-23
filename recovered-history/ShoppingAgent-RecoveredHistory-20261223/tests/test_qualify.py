"""Supplier decisions use public-page evidence, without performing real requests."""
import socket
import time
from datetime import datetime

import pytest

from src.search import qualify


ORTHOPEDIC_JOB = {"query": "Ортопедическая обувь и стельки на заказ"}


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch):
    def reject(*args, **kwargs):
        raise AssertionError("Tests must supply DNS fixtures")
    monkeypatch.setattr(qualify.socket, "getaddrinfo", reject)


def inspect_html(monkeypatch, html, *, job=None, url="https://supplier.example/products", title="Products", country="Germany"):
    monkeypatch.setattr(qualify, "fetch_pages", lambda requested_url: (
        [{"url": requested_url, "html": html}], "readable", None))
    return qualify.inspect_candidate(job or ORTHOPEDIC_JOB, {"url": url, "title": title}, country)


@pytest.mark.parametrize("product", ["custom orthopedic shoes", "custom orthotic insoles"])
def test_individual_producer_matches_either_product_with_structured_address(monkeypatch, product):
    result = inspect_html(monkeypatch, f"""
        <html><h1>We manufacture {product}</h1>
        <p>Made to measure from patient measurements and a 3D scan.</p>
        <a href="mailto:sales@footworks.example">Sales</a>
        <script type="application/ld+json">{{"@type":"Organization","address":{{
          "@type":"PostalAddress","streetAddress":"Musterstrasse 12",
          "addressLocality":"Berlin","postalCode":"10115","addressCountry":"DE"
        }}}}</script></html>
    """)
    assert result["seller_type"] == "manufacturer"
    assert result["fit_label"] == "strong"
    assert result["country"] == "Germany"
    assert result["country_status"] == "site_evidence"
    assert "Berlin" in result["country_evidence"]
    assert result["email"] == "sales@footworks.example"
    assert result["telegram_username"] is None  # The email is never a Telegram handle.
    assert result["evidence"] and len(result["evidence"]) <= 5
    assert all(item["text"] and item["url"].startswith("https://supplier.example/") for item in result["evidence"])
    assert datetime.fromisoformat(result["checked_at"]).tzinfo is not None


def test_irrelevant_article_cannot_become_supplier_from_commercial_words(monkeypatch):
    result = inspect_html(monkeypatch,
        "<h1>Guide to bicycle tyres</h1><p>A manufacturer may produce custom tyres. Buy now.</p>",
        url="https://supplier.example/blog/bicycle-tyres", title="Guide to bicycle tyres")
    assert result["seller_type"] == "non_seller"
    assert result["fit_label"] == "unlikely"
    assert result["fit_score"] < 40
    assert any("товару не подтверждено" in item for item in result["warnings"])


def test_oem_customization_is_not_evidence_of_individual_orthopedic_work(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>Factory: custom orthotic insoles</h1>
        <p>OEM private label, your logo and packaging. Minimum order: 2000 pairs.</p>
        <address>No. 10 Industrial Road, China</address>
    """, country="China")
    assert result["seller_type"] == "manufacturer"
    assert result["fit_label"] == "possible"
    assert any("индивидуальным замерам не подтверждено" in item for item in result["warnings"])
    assert not any("Есть описание индивидуального" in item for item in result["fit_reasons"])


def test_search_country_domain_and_shipping_list_do_not_prove_location(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>We manufacture bespoke orthotic insoles</h1>
        <p>Shipping destinations: Germany, Turkey, China.</p>
    """, url="https://supplier.de/insoles", country="Germany")
    assert result["country"] is None
    assert result["country_status"] == "unverified"
    assert not result["country_evidence"]


def test_conflicting_office_addresses_are_reported_as_ambiguous(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>We manufacture bespoke orthotic insoles</h1>
        <address>Office: Main Street 3, Germany</address>
        <address>Factory: Industrial Park 8, China</address>
    """)
    assert result["country"] is None
    assert result["country_status"] == "conflict"
    assert any("несколько стран" in item for item in result["warnings"])


def test_country_comes_from_address_even_when_query_uses_another_country(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>We manufacture bespoke orthotic insoles</h1>
        <p>Address: Ornek Caddesi 12, Istanbul, Türkiye</p>
    """, country="Germany")
    assert result["country"] == "Turkey"
    assert any("найдено при поиске по Germany" in item for item in result["warnings"])


def test_translated_generic_product_can_match_without_orthopedic_terms(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>Industrial sewing machines</h1><p>Manufacturer and supplier of industrial sewing machines.</p>
        <address>Manufacturing Street 6, Germany</address>
    """, job={"query": "Промышленные швейные машины", "translated_query": "industrial sewing machines"})
    assert result["fit_label"] == "strong"
    assert result["seller_type"] == "manufacturer"
    assert not any("ортопед" in item for item in result["fit_reasons"])


def test_generic_keyword_does_not_match_inside_unrelated_word(monkeypatch):
    result = inspect_html(monkeypatch, "<h1>Smartphone suppliers</h1><p>We manufacture smartphones.</p>",
        job={"query": "art"})
    assert result["fit_label"] == "unlikely"


def test_public_telegram_channel_is_source_not_private_message_recipient(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>Industrial sewing machines</h1><p>Wholesale supplier.</p>
        <a href="https://t.me/machine_market">Join channel</a>
        <a href="https://t.me/contact_manager">Contact</a>
    """, job={"query": "industrial sewing machines"}, url="https://t.me/s/machine_market", country="Turkey")
    assert result["seller_type"] == "channel"
    assert result["fit_label"] == "possible"
    assert result["telegram_username"] is None
    assert result["country_status"] == "unverified"


def test_marketplace_listing_remains_possible_candidate(monkeypatch):
    result = inspect_html(monkeypatch, """
        <h1>Industrial sewing machines for sale</h1><p>Shop our products.</p>
    """, job={"query": "industrial sewing machines"}, url="https://www.alibaba.com/product-detail/machine.html")
    assert result["seller_type"] == "marketplace"
    assert result["fit_label"] == "possible"
    assert any("поставщика нужно проверять" in item for item in result["warnings"])


def test_snippet_cannot_confirm_contacts_country_or_strong_match(monkeypatch):
    monkeypatch.setattr(qualify, "fetch_pages", lambda url: ([], "blocked", "robots.txt запрещает чтение"))
    result = qualify.inspect_candidate(ORTHOPEDIC_JOB, {
        "url": "https://supplier.de/", "title": "We manufacture custom orthotic insoles",
        "snippet": "Made to measure. Address: Berlin, Germany. sales@supplier.de https://t.me/footworks",
    }, "Germany")
    assert result["fit_label"] == "possible"
    assert result["page_status"] == "blocked"
    assert result["country"] is None
    assert result["email"] is None
    assert result["telegram_username"] is None
    assert not result["evidence"]


def catalog_card(title, *, domain="made-in-china.com", **fields):
    return {
        "url": f"https://{domain}/product/XX/offer.html",
        "catalog_url": f"https://{domain}/products/list",
        "seller_name": "Company", "title": title, "snippet": "", **fields,
    }


BALL_JOB = {"query": "Футбольные мячи", "translated_query": "football matches"}


@pytest.mark.parametrize("title", [
    "Football matches", "Ball pump", "Soccer ball pump", "Table soccer ball toy",
    "Насосы для мячей", "Насос для футбольных мячей", "Мячи для настольного футбола",
])
def test_catalog_does_not_promote_accessories_or_bad_translation(title):
    card = catalog_card(title, snippet="Football matches. Soccer balls. Футбольные мячи.")
    assert qualify.inspect_candidate(BALL_JOB, card, "China")["fit_label"] == "unlikely"


@pytest.mark.parametrize("domain,title", [
    ("flagma.kz", "Мяч футбольный размер 5"), ("flagma.uz", "Футбольные мячи оптом"),
])
def test_regional_card_has_no_assumed_country_or_recipient(domain, title):
    card = catalog_card(title, domain=domain, snippet="admin@flagma.example https://t.me/support https://wa.me/123456789")
    result = qualify.inspect_candidate(BALL_JOB, card, "Kazakhstan")
    assert result["fit_label"] == "possible" and result["seller_type"] == "marketplace"
    assert result["country"] is None and not result["country_evidence"]
    assert not any(result[field] for field in ("email", "telegram_username", "whatsapp"))
    assert result["evidence"][0]["url"] == card["url"]


def test_direct_card_uses_declared_address_and_translated_query_without_detail_requests():
    card = catalog_card("Industrial sewing machines", seller_address="Zhejiang, China",
                        url="https://company.en.made-in-china.com/product/XX/offer.html")
    job = {"query": "Промышленные швейные машины", "translated_query": "industrial sewing machines"}
    result = qualify.inspect_candidate(job, card, "Germany")
    assert result["fit_label"] == "possible" and result["country"] == "China"
    assert result["country_status"] == "catalog_evidence"
    assert result["country_evidence"] == card["seller_address"]
    assert {"text": card["seller_address"], "url": card["catalog_url"]} in result["evidence"]
    assert any("условия" in warning for warning in result["warnings"])


@pytest.mark.parametrize("query,translated,title", [
    ("Насосы промышленные", "", "Промышленный насос"),
    ("Ручки", "ballpoint pen", "Plastic ballpoint pens"),
    ("Дверные ручки", "door handles", "Door handle"),
])
def test_singular_and_plural_in_product_cards(query, translated, title):
    job = {"query": query, "translated_query": translated}
    result = qualify.inspect_candidate(job, catalog_card(title), "China")
    assert result["fit_label"] == "possible"


def test_search_provider_cannot_imply_a_catalog_address(monkeypatch):
    monkeypatch.setattr(qualify, "fetch_pages", lambda url: ([], "unavailable", None))
    card = catalog_card("Soccer balls", seller_address="Berlin, Germany",
                        catalog_url="https://made-in-china.com.other.example/")
    result = qualify.inspect_candidate(BALL_JOB, card, "Germany")
    assert result["country"] is None and not result["evidence"]


def test_catalog_orthopedics_distinguish_ordinary_oem_and_personal_work():
    def assess(title, snippet=""):
        card = catalog_card(title, snippet=snippet)
        return qualify.inspect_candidate(ORTHOPEDIC_JOB, card, "China")
    assert assess("Custom shoe insoles")["fit_label"] == "unlikely"
    assert assess("Orthopedic pillow")["fit_label"] == "unlikely"
    assert assess("Orthotic insoles", "Customer service")["fit_score"] == 40
    bulk = assess("Custom orthopedic shoes", "OEM personalized logo")
    personal = assess("Custom orthopedic shoes", "OEM. Made to measure from foot scan")
    assert any("OEM" in warning for warning in bulk["warnings"])
    assert bulk["fit_score"] < personal["fit_score"]
    assert any("индивидуального" in reason for reason in personal["fit_reasons"])


@pytest.mark.parametrize("url,kind", [
    ("https://flagma.kz/advert", "marketplace"), ("https://t.me/s/boots", "channel"),
    ("https://supplier.example/jobs/assistant", "non_seller"), ("https://2gis.kz/firm", "marketplace"),
])
def test_do_not_target_platform_or_recruiter_contacts(monkeypatch, url, kind):
    result = inspect_html(monkeypatch, """
        <h1>Supplier of custom orthopedic shoes</h1>
        <address>Headquarters Berlin, Germany</address>
        admin@directory.example https://t.me/portalhelp https://wa.me/123456789
    """, url=url)
    assert result["seller_type"] == kind
    assert not any(result[field] for field in ("email", "telegram_username", "whatsapp", "country"))


def install_dns(monkeypatch, records):
    def lookup(host, port, **kwargs):
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in records[host]]
    monkeypatch.setattr(qualify.socket, "getaddrinfo", lookup)


@pytest.mark.parametrize("url,records", [
    ("http://localhost/private", {}),
    ("file:///C:/Windows/system.ini", {}),
    ("http://user:password@public.example/", {}),
    ("http://public.example:8765/", {}),
    ("http://127.0.0.1/", {"127.0.0.1": ["127.0.0.1"]}),
    ("http://169.254.169.254/latest/meta-data/", {"169.254.169.254": ["169.254.169.254"]}),
    ("http://internal.example/", {"internal.example": ["10.0.0.1"]}),
    ("http://mixed.example/", {"mixed.example": ["8.8.8.8", "192.168.0.1"]}),
    ("http://[::1]/", {"::1": ["::1"]}),
])
def test_unsafe_targets_are_blocked_before_http(monkeypatch, url, records):
    install_dns(monkeypatch, records)
    pages, status, warning = qualify.fetch_pages(url)
    assert pages == []
    assert status == "blocked"
    assert warning


class FakeResponse:
    def __init__(self, status, body="", headers=None):
        self.status, self.body = status, body.encode()
        self.headers = {"Content-Type": "text/html; charset=utf-8", **(headers or {})}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read1(self, size):
        part, self.body = self.body[:size], self.body[size:]
        return part


def install_http(monkeypatch, routes):
    requests = []

    class FakeConnection:
        sock = None

        def __init__(self, ip, port, timeout=None):
            self.ip = ip

        def request(self, method, path, headers):
            self.path = path
            requests.append({"ip": self.ip, "path": path, "headers": headers})

        def getresponse(self):
            return routes[self.path]

        def close(self):
            pass

    monkeypatch.setattr(qualify.http.client, "HTTPConnection", FakeConnection)
    return requests


def test_redirect_to_private_dns_target_is_never_connected(monkeypatch):
    install_dns(monkeypatch, {"public.example": ["8.8.8.8"], "private.example": ["10.0.0.5"]})
    requests = install_http(monkeypatch, {
        "/": FakeResponse(302, headers={"Location": "http://private.example/secrets"})})
    with pytest.raises(qualify.UnsafeURL):
        qualify._raw_get("http://public.example/", time.monotonic() + 10)
    assert [(request["ip"], request["path"]) for request in requests] == [("8.8.8.8", "/")]
    assert requests[0]["headers"]["Host"] == "public.example"


def test_robots_disallow_prevents_fetching_content(monkeypatch):
    install_dns(monkeypatch, {"public.example": ["8.8.8.8"]})
    requests = install_http(monkeypatch, {
        "/robots.txt": FakeResponse(200, "User-agent: *\nDisallow: /private\n")})
    pages, status, _ = qualify.fetch_pages("http://public.example/private")
    assert pages == [] and status == "blocked"
    assert [request["path"] for request in requests] == ["/robots.txt"]


def test_contact_discovery_reads_at_most_one_additional_same_site_page(monkeypatch):
    install_dns(monkeypatch, {"public.example": ["8.8.8.8"]})
    requests = install_http(monkeypatch, {
        "/robots.txt": FakeResponse(404),
        "/": FakeResponse(200, '<a href="https://other.example/contact">Contact</a>'
            '<a href="/contact">Contact us</a><a href="/about">About us</a>'),
        "/contact": FakeResponse(200, '<address>Berlin, Germany</address><a href="/about">About us</a>'),
    })
    pages, status, _ = qualify.fetch_pages("http://public.example/")
    assert status == "readable" and len(pages) == 2
    assert [request["path"] for request in requests] == ["/robots.txt", "/", "/contact"]


def test_public_response_read_is_bounded(monkeypatch):
    install_dns(monkeypatch, {"public.example": ["8.8.8.8"]})
    install_http(monkeypatch, {"/": FakeResponse(200, "x" * (qualify.MAX_BYTES + 1234))})
    status, content, _ = qualify._raw_get("http://public.example/", time.monotonic() + 10)
    assert status == 200 and len(content) == qualify.MAX_BYTES


@pytest.mark.parametrize("label", ["Email address", "Web address", "IP address"])
def test_nonphysical_address_and_shipping_country_do_not_prove_location(monkeypatch, label):
    result = inspect_html(monkeypatch, f"""
        <h1>We manufacture bespoke orthotic insoles</h1>
        <p>{label}: sales@example.com</p><p>We ship to Germany.</p>
    """, country="Germany")
    assert result["country"] is None
    assert result["country_status"] == "unverified"
    assert not result["country_evidence"]


@pytest.mark.parametrize("heading,expected_status", [
    ("Our custom orthotic insoles", "readable"),
    ("Verify you are human", "blocked"),
])
def test_recaptcha_widget_is_not_confused_with_challenge_page(monkeypatch, heading, expected_status):
    install_dns(monkeypatch, {"public.example": ["8.8.8.8"]})
    install_http(monkeypatch, {
        "/robots.txt": FakeResponse(404),
        "/": FakeResponse(200, f'''<html><head><title>{heading}</title>
            <script src="https://www.google.com/recaptcha/api.js"></script></head>
            <body><h1>{heading}</h1><p>We manufacture made-to-measure insoles.</p>
            <form><div class="g-recaptcha" data-sitekey="public-widget-key"></div></form></body></html>'''),
    })
    pages, status, _ = qualify.fetch_pages("http://public.example/")
    assert status == expected_status
    assert bool(pages) == (expected_status == "readable")


def test_contact_address_page_is_preferred_over_earlier_about_link(monkeypatch):
    install_dns(monkeypatch, {"public.example": ["8.8.8.8"]})
    requests = install_http(monkeypatch, {
        "/robots.txt": FakeResponse(404),
        "/": FakeResponse(200, '<a href="/about">About us</a>'
            '<a href="/contact-data">Contact details</a>'),
        "/contact-data": FakeResponse(200, '<address>Berlin, Germany</address>'),
    })
    pages, status, _ = qualify.fetch_pages("http://public.example/")
    assert status == "readable" and len(pages) == 2
    assert pages[-1]["url"] == "http://public.example/contact-data"
    assert [request["path"] for request in requests] == ["/robots.txt", "/", "/contact-data"]
