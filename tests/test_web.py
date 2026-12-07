import io

import pytest

pytest.importorskip("flask")
from pypdf import PdfReader, PdfWriter  # noqa: E402

from pkcs11_pdf_signer.config import settings  # noqa: E402
from pkcs11_pdf_signer.web import MockBackend, create_app  # noqa: E402


@pytest.fixture(scope="module")
def backend():
    return MockBackend(("Alice",))


@pytest.fixture
def client(backend):
    return create_app(settings({}), backend).test_client()


def make_pdf(pages=2, rotate=0):
    w = PdfWriter()
    for _ in range(pages):
        p = w.add_blank_page(width=595, height=842)
        if rotate:
            p.rotate(rotate)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def form(pdf=None, **kw):
    d = {"pdf": (io.BytesIO(pdf or make_pdf()), "My Doc.pdf") if pdf != "none" else None,
         "cert_label": "Alice", "pin": "1234",
         "page": "1", "x1": "50", "y1": "60", "x2": "230", "y2": "110", "reason": "Approved", "location": "X"}
    d.update(kw)
    return {k: v for k, v in d.items() if v is not None}


def test_index_and_static(client):
    assert b"PDF signer" in client.get("/").data
    r = client.get("/static/pdfjs/pdf.min.mjs")
    assert r.status_code == 200 and "javascript" in r.mimetype
    assert client.get("/static/../web.py").status_code == 404


def test_certs(client):
    c = client.get("/api/certs").get_json()["certs"]
    assert c[0]["label"] == "Alice" and c[0]["subject"] == "Alice" and not c[0]["is_ca"]


def test_sign_ok_places_signature(client):
    r = client.post("/api/sign", data=form(page="2"))
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert 'filename="My Doc-signed.pdf"' in r.headers["Content-Disposition"]
    rd = PdfReader(io.BytesIO(r.data))
    annot = rd.pages[1]["/Annots"][0].get_object()
    assert [round(float(v)) for v in annot["/Rect"]] == [50, 60, 230, 110]
    assert not rd.pages[0].get("/Annots")
    sig = annot["/V"]
    assert sig["/Reason"] == "Approved" and sig["/Location"] == "X"
    assert annot["/V"]["/Type"] == "/Sig"


def test_reversed_corners_normalised(client):
    r = client.post("/api/sign", data=form(x1="230", y1="110", x2="50", y2="60"))
    rect = PdfReader(io.BytesIO(r.data)).pages[0]["/Annots"][0].get_object()["/Rect"]
    assert [round(float(v)) for v in rect] == [50, 60, 230, 110]


def test_rotated_page_uses_unrotated_user_space(client):
    r = client.post("/api/sign", data=form(pdf=make_pdf(1, 90)))
    assert r.status_code == 200


def test_wrong_pin_is_clear_and_not_echoed(client):
    r = client.post("/api/sign", data=form(pin="9999"))
    assert r.status_code == 502 and "wrong PIN" in r.get_json()["error"]
    assert "9999" not in r.get_data(as_text=True)


@pytest.mark.parametrize("kw,msg", [
    ({"pdf": "none"}, "no PDF"), ({"cert_label": ""}, "choose a certificate"), ({"pin": ""}, "PIN"),
    ({"page": "9"}, "out of range"), ({"x2": "55"}, "too small"), ({"x2": "9999"}, "outside"),
    ({"x1": "abc"}, "invalid 'x1'"), ({"cert_label": "Nope"}, "unknown certificate"),
])
def test_validation(client, kw, msg):
    r = client.post("/api/sign", data=form(**kw))
    assert r.status_code in (400, 502) and msg in r.get_json()["error"]


def test_not_a_pdf(client):
    r = client.post("/api/sign", data=form(pdf=b"hello"))
    assert r.status_code == 400 and "not a PDF" in r.get_json()["error"]


def test_invisible(client):
    r = client.post("/api/sign", data=form(visible="false", x1=None, y1=None, x2=None, y2=None))
    assert r.status_code == 200


def test_cross_origin_refused(client):
    r = client.post("/api/sign", data=form(), headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_temp_dirs_removed(client):
    import glob
    import tempfile
    client.post("/api/sign", data=form())
    client.post("/api/sign", data=form(pin="bad"))
    assert not glob.glob(tempfile.gettempdir() + "/hyp-sign-*")


def test_cli_web_flags():
    from pkcs11_pdf_signer.cli import web_parser
    a = web_parser().parse_args(["--web", "--port", "9000"])
    assert (a.host, a.port, a.mock_token) == ("127.0.0.1", 9000, False)


def test_position_line_roundtrips_through_config_parser(client):
    """The UI shows HYP_PAGE / HYP_BOX lines; the CLI/.env parser must accept exactly that."""
    js = client.get("/static/app.js").get_data(as_text=True)
    assert "HYP_PAGE=${b.page}" in js and "HYP_BOX=${[b.x1, b.y1, b.x2 - b.x1, b.y2 - b.y1]" in js
    # same construction as envLines() in app.js: x,y,w,h from the bottom-left, 1 decimal at most
    x1, y1, x2, y2 = 50.04, 60.0, 230.5, 110.26
    num = lambda v: str(round(v * 10) / 10).removesuffix(".0")  # noqa: E731
    line = f"HYP_PAGE=2\nHYP_BOX={','.join(num(v) for v in (x1, y1, x2 - x1, y2 - y1))}"
    env = dict(p.split("=", 1) for p in line.splitlines())
    s = settings(env)
    assert s.page == "2"
    assert s.box == pytest.approx((50.0, 60.0, 180.5, 50.3), abs=0.06)
