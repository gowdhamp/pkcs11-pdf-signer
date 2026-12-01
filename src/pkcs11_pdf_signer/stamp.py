"""Visible signature stamp: Acrobat-style two columns, Helvetica."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import ConfigError

TS_FORMAT = "%Y.%m.%d %H:%M:%S %z"  # pyHanko's {ts} format, also shown on the stamp
FONT_SIZE = 8.96
LEADING = 1.2
NAME_SCALE = 12.604 / 8.96  # left (name) column font size relative to the detail font size
LEFT_RATIO = 0.494          # width of the left column

# Helvetica advance widths for ASCII 32..126 (Adobe core-14 metrics, 1000 units/em)
_HELV = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]
HELVETICA_WIDTHS = [0] * 32 + _HELV + [556] * (256 - 32 - len(_HELV))
HELVETICA_WIDTHS[160] = 278


def text_width(s: str, size: float) -> float:
    return sum(HELVETICA_WIDTHS[b] for b in s.encode("cp1252", "replace")) * size / 1000.0


def get_tz(name: str):
    if name.lower() == "local":
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"HYP_TIMEZONE: unknown time zone '{name}'") from None


class _Safe(dict):
    def __missing__(self, key):
        return ""


def fill(template: str, **values) -> str:
    """Fill {signer} {date} {reason} {location}; a literal \\n becomes a line break."""
    try:
        return template.replace("\\n", "\n").format_map(_Safe(values))
    except (ValueError, IndexError, AttributeError) as e:
        raise ConfigError(f"HYP_TEXT: invalid template {template!r}: {e}") from None


def wrap(text: str, size: float, maxw: float) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            trial = f"{cur} {word}" if cur else word
            if cur and text_width(trial, size) > maxw:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
    return lines


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_style_class():
    """Build the pyHanko stamp style lazily (keeps import cost off --help)."""
    from pyhanko.pdf_utils import generic
    from pyhanko.pdf_utils.generic import pdf_name as pn
    from pyhanko.stamp import TextStampStyle
    from pyhanko.stamp.base import BaseStamp

    def rect(*v):
        return generic.ArrayObject([generic.FloatObject(round(x, 6)) for x in v])

    def form(bbox, resources, data):
        return generic.StreamObject(
            dict_data={pn("/Type"): pn("/XObject"), pn("/Subtype"): pn("/Form"),
                       pn("/BBox"): bbox, pn("/Resources"): resources},
            stream_data=data)

    def xobjects(d):
        return generic.DictionaryObject({pn("/XObject"): generic.DictionaryObject(d)})

    def column(x, y, size, lines, cw, cx, height):
        out = ["q", "%g 1 %g %g re" % (cx, cw, height - 2), "W* n", "BT", "0 g", "/T1_0 1 Tf",
               "0 Tc 0 Tw 0 Ts 100 Tz 0 Tr %g 0 0 %g %g %g Tm" % (size, size, x, y)]
        for i, ln in enumerate(lines):
            out.append("0 -%g TD" % LEADING if i == 1 else "T*" if i > 1 else "")
            out.append("(%s)Tj" % _esc(ln))
        return "\n".join(o for o in out + ["ET", "Q"] if o)

    class Stamp(BaseStamp):
        def __init__(self, writer, style, box, text_params):
            super().__init__(writer, style, box=box)
            self.tp = text_params

        def render(self):
            return b"/FRM Do"

        def register(self):
            if self._content_xobj_ref is not None:
                return self._content_xobj_ref
            st, wr = self.style, self.writer
            W, H = (round(v, 6) for v in st.size)
            font_ref = wr.add_object(generic.DictionaryObject({
                pn("/Type"): pn("/Font"), pn("/Subtype"): pn("/Type1"),
                pn("/BaseFont"): pn("/Helvetica"), pn("/Encoding"): pn("/WinAnsiEncoding")}))
            ts = datetime.strptime(self.tp["ts"], TS_FORMAT).astimezone(st.tz).strftime(TS_FORMAT)
            vals = dict(signer=self.tp.get("signer", ""), date=ts, reason=st.reason or "",
                        location=st.location or "")
            left_txt = vals["signer"]
            right_txt = fill(st.text, **vals) if st.text else ""
            rs, ls = FONT_SIZE, FONT_SIZE * NAME_SCALE
            # column geometry: left column [0, lw], right column [rx, W-1]
            lw, rx = (W * LEFT_RATIO, W * LEFT_RATIO + W * 0.0159) if left_txt else (0.0, 1.0)
            rw = W - 1 - rx
            left = wrap(left_txt, ls, lw - 1) if left_txt else []
            right = wrap(right_txt, rs, rw - 1) if right_txt else []
            parts = []
            if left:
                parts.append(column(1, H / 2 + 3.882, ls, left, lw, 1, H))
            if right:
                parts.append(column(rx, H / 2 + 13.512, rs, right, rw, rx, H))
            stream = "".join("q\n%s\nQ\n" % p for p in parts)

            res = generic.DictionaryObject({
                pn("/Font"): generic.DictionaryObject({pn("/T1_0"): font_ref}),
                pn("/ProcSet"): generic.ArrayObject([pn("/PDF"), pn("/Text")])})
            n2 = form(rect(1, 1, W - 1, H - 1), res, stream.encode("latin-1", "replace"))
            n2.compress()
            n0 = form(rect(0, 0, 100, 100), generic.DictionaryObject(), b"% blank\n")
            inner = {pn("/n0"): wr.add_object(n0), pn("/n2"): wr.add_object(n2)}
            frm = form(rect(0, 0, W, H), xobjects(inner),
                       b"q 1 0 0 1 0 0 cm /n0 Do Q\nq 1 0 0 1 0 0 cm /n2 Do Q\n")
            frm.compress()
            top = form(rect(0, 0, W, H), xobjects({pn("/FRM"): wr.add_object(frm)}), b"/FRM Do")
            self._content_xobj_ref = wr.add_object(top)
            return self._content_xobj_ref

        def apply_appearance(self, annot_dict):
            super().apply_appearance(annot_dict)
            annot_dict[pn("/MK")] = generic.DictionaryObject()
            annot_dict[pn("/DA")] = generic.pdf_string("/Helvetica 0 Tf 0 Tz 0 g")

    @dataclass(frozen=True)
    class StampStyle(TextStampStyle):
        border_width: int = 0
        timestamp_format: str = TS_FORMAT
        stamp_text: str = ""
        size: tuple = (180.0, 50.0)
        tz: object = None
        text: str = ""
        reason: str | None = None
        location: str | None = None

        def create_stamp(self, writer, box, text_params):
            return Stamp(writer, self, box, text_params)

    return StampStyle
