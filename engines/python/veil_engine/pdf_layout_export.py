"""Layout-preserving PDF export for the local desktop preview."""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from io import BytesIO
from pypdf import PdfReader
import re
import unicodedata

from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES, MAX_TEXT_BYTES, parse_snapshot
from veil_engine.pdf_tags import TAG_WARNING, layout_input, verify_untagged

MAX_LAYOUT_REPLACEMENTS = 2_000
MAX_SHAPED_REPLACEMENTS = 100


@dataclass
class Glyph:
    char: str
    box: tuple
    origin: tuple
    size: float
    line: int
    horizontal: bool
    color: int
    span: int = -1
    face: str = "Helvetica"
    cluster: int = -1


@dataclass
class LayoutExport:
    pdf: bytes
    unreviewed_pages: list[int]
    removed_links: int
    inspected_text: str
    inspection_limited: bool
    exact_text_match: bool
    displaced_pages: list[int]
    changed_pages: list[int]
    image_pages: list[int] = field(default_factory=list)
    spacing_only: bool = False
    tags_removed: bool = False
    graphics_pages: list[int] = field(default_factory=list)
    substituted_pages: list[int] = field(default_factory=list)


def _fail(message, page=None, *, code="pdf_layout_unsupported"):
    if page is not None:
        message = f"Page {page + 1}: {message}"
    raise DocumentError(code, message + " Use the regular PDF export for a fresh layout.")


def _glyphs(page, fitz, *, full=False, trace=None):
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    glyphs = []
    for block in page.get_text("rawdict", flags=flags, clip=fitz.INFINITE_RECT() if full else None)["blocks"]:
        for line in block.get("lines", ()):
            line_start = len(glyphs)
            horizontal = line["dir"] == (1.0, 0.0) and line["wmode"] == 0
            for span in line["spans"]:
                span_start = len(glyphs)
                for char in span["chars"]:
                    box = char["bbox"]
                    # A zero-advance combining mark can make MuPDF infer
                    # a word space entirely inside the preceding RTL letter.
                    # Preserve real spaces and synthetic gaps between letters.
                    if (char.get("synthetic") and char["c"] == " " and len(glyphs) >= line_start + 2
                            and unicodedata.combining(glyphs[-1].char[0])
                            and unicodedata.bidirectional(glyphs[-2].char[0]) in {"R", "AL"}
                            and glyphs[-2].box[0] - .01 <= box[0] <= box[2] <= glyphs[-2].box[2] + .01):
                        continue
                    glyphs.append(Glyph(
                        char["c"], box, char["origin"], span["size"],
                        line_start, horizontal, span["color"], span_start, span["font"],
                    ))
            # PDF extraction ordinarily joins lines with whitespace.
            glyphs.append(Glyph("\n", (), (), 0, line_start, horizontal, 0))
    # Some shapers emit one glyph for several Unicode scalars. MuPDF
    # reverses individual scalars on RTL lines, sometimes reversing the
    # interior of a ligature as well. Only reconcile physically corroborated
    # zero-width continuation slots. Never infer letters from their shape.
    if any(g.box and g.box[0] == g.box[2] for g in glyphs):
        _link_clusters(page, glyphs, trace)
    return glyphs


def _link_clusters(page, glyphs, trace=None):
    clusters = {}
    for span in trace if trace is not None else page.get_texttrace():
        chars = span["chars"]
        for i, (code, gid, origin, _) in enumerate(chars):
            if gid == -1 or i + 1 == len(chars) or chars[i + 1][1] != -1:
                continue
            seq = [chr(code)]
            j = i + 1
            while j < len(chars) and j - i <= 32 and chars[j][1] == -1 and chars[j][2] == origin:
                seq.append(chr(chars[j][0]))
                j += 1
            # One physical mark cannot be partially redacted. Never expose
            # fake word boundaries introduced by a malformed ToUnicode map.
            if len(seq) > 32 or len("".join(seq).split()) > 1:
                _fail("A PDF glyph has an ambiguous text mapping.", code="ambiguous_glyph")
            if 1 < len(seq) <= 32 and not any(c.isspace() for c in seq):
                key = tuple(round(v, 2) for v in origin)
                clusters[key] = None if key in clusters else "".join(seq)
    for index, glyph in enumerate(glyphs):
        if not glyph.box or not glyph.horizontal or glyph.box[0] == glyph.box[2]:
            continue
        text = clusters.get(tuple(round(v, 2) for v in glyph.origin))
        if not text:
            continue
        for first in (index, index - len(text) + 1):
            if first < 0 or first + len(text) > len(glyphs):
                continue
            run = glyphs[first:first + len(text)]
            if any(not g.box or g.line != glyph.line or g.cluster != -1 or g.span != glyph.span
                   or (g is not glyph and (g.box[0] != g.box[2] or abs(g.box[0] - glyph.box[2]) > .02))
                   for g in run):
                continue
            raw = "".join(g.char for g in run)
            if raw != text and not (raw == text[::-1] and unicodedata.bidirectional(text[0]) in {"R", "AL"}):
                continue
            for offset, char in enumerate(text):
                glyphs[first + offset] = replace(glyph, char=char, cluster=first)
            break


def _visible(glyphs):
    return Counter(
        (glyph.char, tuple(round(value, 2) for value in glyph.origin))
        for glyph in glyphs if not glyph.char.isspace()
    )


def _same_positions(expected, actual):
    """Allow a single rounding step after MuPDF rewrites text matrices.

    Match the character and both coordinates one-to-one. Never reduce the
    comparison to a string or discard repeated glyphs.
    """
    if expected == actual:
        return True
    if expected.total() != actual.total():
        return False
    extra = actual - expected
    for (char, (x, y)), count in (expected - actual).items():
        for dx in (0, -.01, .01):
            for dy in (0, -.01, .01):
                key = char, (round(x + dx, 2), round(y + dy, 2))
                take = min(count, extra[key])
                if take:
                    extra[key] -= take
                    count -= take
        if count:
            return False
    return True


def _normalize_for_layout(text):
    """Collapse whitespace while retaining offsets into the original sequence."""
    tokens = []
    offsets = []
    for word in re.finditer(r"\S+", text):
        if tokens:
            offsets.append(offsets[-1] + 1)
        tokens.append(word.group())
        offsets.extend(range(word.start(), word.end()))
    return " ".join(tokens), offsets


def _unique_position(text, value):
    start = text.find(value)
    return start if start >= 0 and text.find(value, start + 1) == -1 else None


def _token_edges(text, start, end):
    def word_character(index):
        return 0 <= index < len(text) and (text[index].isalnum() or text[index] == "_")

    return word_character(start - 1), word_character(end)


def _without_spacing(text):
    offsets = [index for index, character in enumerate(text) if not character.isspace()]
    return "".join(text[index] for index in offsets), offsets


def _line_match(source, rendered, start, end):
    """Map a repeated value only when its complete line identifies it."""
    line_start = source.rfind("\n", 0, start) + 1
    line_end = source.find("\n", start)
    if line_end < 0:
        line_end = len(source)
    if end > line_end:
        return None

    line, offsets = _without_spacing(source[line_start:line_end])
    if not line or sum(_without_spacing(part)[0] == line for part in source.split("\n")) != 1:
        return None
    first = bisect_left(offsets, start - line_start)
    last = bisect_left(offsets, end - 1 - line_start)
    if last >= len(offsets) or offsets[first] != start - line_start or offsets[last] != end - 1 - line_start:
        return None

    match = None
    cursor = 0
    for part in rendered.split("\n"):
        compact, offsets = _without_spacing(part)
        if compact == line:
            if match is not None:
                return None
            match = (cursor + offsets[first], cursor + offsets[last] + 1)
        cursor += len(part) + 1
    return match


def _placement(page, glyphs, page_text, glyph_text_raw, mappings, start, end, alias):
    (source_text, source_offsets), (glyph_text, glyph_offsets), spacing_map = mappings
    first = bisect_left(source_offsets, start)
    last = bisect_left(source_offsets, end - 1)
    if (last >= len(source_offsets) or source_offsets[first] != start
            or source_offsets[last] != end - 1
            or source_text[first].isspace() or source_text[last].isspace()):
        _fail("An approved range begins or ends with unmapped spacing.", page)
    value = source_text[first:last + 1]
    if source_text == glyph_text:
        glyph_start, glyph_end = glyph_offsets[first], glyph_offsets[last] + 1
    elif spacing_map is not None:
        source_positions, glyph_positions = spacing_map
        glyph_start = glyph_positions[bisect_left(source_positions, start)]
        glyph_end = glyph_positions[bisect_left(source_positions, end - 1)] + 1
    else:
        match = _unique_position(glyph_text, value)
        if (_unique_position(source_text, value) == first and match is not None
                and _token_edges(source_text, first, last + 1)
                == _token_edges(glyph_text, match, match + len(value))):
            glyph_start = glyph_offsets[match]
            glyph_end = glyph_offsets[match + len(value) - 1] + 1
        else:
            line_match = _line_match(page_text, glyph_text_raw, start, end)
            if line_match is None:
                _fail("The approved text cannot be located uniquely on this page.", page)
            glyph_start, glyph_end = line_match
    for edge in (glyph_start, glyph_end):
        if (0 < edge < len(glyphs) and glyphs[edge].cluster >= 0
                and glyphs[edge].cluster == glyphs[edge - 1].cluster):
            _fail("The selection splits a single printed glyph. Select the whole ligature.", page)
    if glyphs[glyph_start].line != glyphs[glyph_end - 1].line:
        _fail("An approved range wraps across lines.", page)
    return glyph_start, glyph_end, alias


def _placements(source, page_texts, page_glyphs, replacements, *, exact=False):
    if len(page_texts) != len(page_glyphs) or "\n".join(filter(None, page_texts)) != source:
        _fail("The reviewed text could not be mapped to the original pages.")
    bounds = []
    cursor = 0
    for part in page_texts:
        start = cursor + int(bool(part and cursor))
        cursor = start + len(part)
        bounds.append((start, cursor))
    page_ends = [end for _, end in bounds]

    edits = {}
    page_maps = {}
    segment_count = 0
    cursor = 0
    for replacement in replacements:
        start, end = replacement["start"], replacement["end"]
        alias = replacement["replacement"]
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(source)
                or replacement["text"] != source[start:end]
                or not isinstance(alias, str) or not 1 <= len(alias) <= 1000
                or not alias.isprintable() or not alias.strip()):
            _fail("A reviewed range or pseudonym cannot be exported in place.")
        # Only split a range in the canonical glyph review, where newlines
        # and offsets are known exactly. Emit the alias once, then erase all
        # continuation glyphs. Never guess a wrap in legacy extraction.
        if exact and "\n" in source[start:end]:
            if source[start].isspace() or source[end - 1].isspace():
                _fail("An approved range begins or ends with unmapped spacing.")
            segments = ((match.start(), match.end()) for match in
                        re.compile(r"\S(?:[^\n]*\S)?").finditer(source, start, end))
        else:
            segments = [(start, end)]
        cursor = end
        for start, end in segments:
            page = bisect_right(page_ends, start)
            page_start, page_end = bounds[page]
            if start < page_start or end > page_end:
                _fail("An approved range crosses a page boundary.", page)
            glyphs = page_glyphs[page]
            if page not in page_maps:
                page_maps.clear()  # Ordered edits never go back to a previous page.
                page_text = page_texts[page]
                glyph_text = "".join(glyph.char for glyph in glyphs)
                canonical = _normalize_for_layout(page_text)
                rendered = _normalize_for_layout(glyph_text)
                spacing_map = None
                if canonical[0] != rendered[0]:
                    compact_source, compact_offsets = _without_spacing(page_text)
                    compact_glyphs, compact_glyph_offsets = _without_spacing(glyph_text)
                    if compact_source == compact_glyphs:
                        spacing_map = (compact_offsets, compact_glyph_offsets)
                page_maps[page] = (glyph_text, (canonical, rendered, spacing_map))
            glyph_text, mappings = page_maps[page]
            edit = _placement(page, glyphs, page_texts[page], glyph_text, mappings,
                              start - page_start, end - page_start, alias)
            edits.setdefault(page, []).append(edit)
            alias = ""
            segment_count += 1
            if segment_count > MAX_LAYOUT_REPLACEMENTS:
                _fail("The selection spans too many separate lines.")
    return edits


def _ink_bounds(alias, origin, size, font, fitz):
    """Measure the actual painted glyphs rather than the allocated text box."""
    bounds = fitz.Rect()
    x, y = origin
    for character in alias:
        codepoint = ord(character)
        if not character.isspace():
            glyph = font.glyph_bbox(codepoint)
            bounds |= fitz.Rect(x + glyph.x0 * size, y - glyph.y1 * size,
                                x + glyph.x1 * size, y - glyph.y0 * size)
        x += font.glyph_advance(codepoint) * size
    return bounds


def _obstacles(glyphs, fitz):
    # Index once per page. Keep oversized glyphs in a bounded overflow list.
    rows, boxes, large = {}, {}, set()
    for index, glyph in enumerate(glyphs):
        if glyph.char.isspace():
            continue
        box = boxes[index] = fitz.Rect(glyph.box)
        if box.height > 256:
            large.add(index)
            continue
        for row in range(int(box.y0 // 24), int(box.y1 // 24) + 1):
            rows.setdefault(row, set()).add(index)

    def near(box, selected):
        if box.height > 256:
            candidates = boxes.keys()
        else:
            candidates = large.copy()
            for row in range(int(box.y0 // 24), int(box.y1 // 24) + 1):
                candidates.update(rows.get(row, ()))
        return [boxes[i] for i in candidates if i not in selected and boxes[i].intersects(box)]
    return near


def _isolated_marks(glyphs, expected, fitz, near=None, *, join_spaces=False):
    """Find small redaction marks that hit only the selected glyphs."""
    selected = set(expected)
    near = near or _obstacles(glyphs, fitz)
    marks = []
    margin = 0.03
    # A ligature has one ink box. Redact it once, after checking every
    # mapped character is selected. Logical verification still counts all.
    expected = [i for i in expected if glyphs[i].cluster in {-1, i}]
    if not expected:
        return None
    for index in expected:
        box = fitz.Rect(glyphs[index].box)
        if box.width == 0 and unicodedata.combining(glyphs[index].char[0]):
            # Give a zero-advance mark a narrow hit area. Still require
            # isolation and exact post-redaction character accounting.
            box = box + (-.1, 0, .1, 0)
        obstacles = near(box, selected)
        # Test the character center and the gaps between neighbouring glyph edges.
        xs = sorted({box.x0, box.x1, *(x for r in obstacles for x in (r.x0, r.x1)
                                      if box.x0 < x < box.x1)})
        ys = sorted({box.y0, box.y1, *(y for r in obstacles for y in (r.y0, r.y1)
                                      if box.y0 < y < box.y1)})
        for left, right in zip(xs, xs[1:]):
            if right - left <= 4 * margin:
                continue
            for top, bottom in zip(ys, ys[1:]):
                if bottom - top <= 4 * margin:
                    continue
                x, y = (left + right) / 2, (top + bottom) / 2
                mark = fitz.Rect(x - margin, y - margin, x + margin, y + margin)
                if not any(mark.intersects(rect) for rect in obstacles):
                    marks.append(mark)
                    break
            else:
                continue
            break
        else:
            return None
    # Clear internal word spaces with the range being rewritten. Otherwise
    # they survive as phantom lines, changing extraction even on one-line
    # forms. Keep surrounding spaces, large gaps and adjacent ink intact.
    result = []
    first = 0
    for i in range(1, len(marks) + 1):
        if i < len(marks):
            previous, following = expected[i - 1], expected[i]
            if following == previous + 1:
                continue
            if (join_spaces and following - previous <= 5 and glyphs[previous].line == glyphs[following].line
                    and glyphs[previous].horizontal and glyphs[following].horizontal
                    and all(g.char.isspace() for g in glyphs[previous + 1:following])
                    and 0 <= glyphs[following].box[0] - glyphs[previous].box[2] <= glyphs[previous].size):
                continue
        ink = fitz.Rect(glyphs[expected[first]].box)
        region = fitz.Rect(marks[first])
        for pos in range(first + 1, i):
            ink |= fitz.Rect(glyphs[expected[pos]].box)
            region |= marks[pos]
        if i - first > 1 and not near(ink, selected) and not near(region, selected):
            result.append(region)
        else:
            result.extend(marks[first:i])
        first = i
    return result


def _reflow_graphics(page, fitz):
    log = page.get_bboxlog()
    drawings = {path["seqno"]: path for path in page.get_drawings()}
    obstacles = []
    surfaces = []
    fills = []
    text_objects = []
    for index, (kind, box) in enumerate(log):
        path = drawings.get(index)
        if kind == "stroke-path" and path is None and index:
            previous = drawings.get(index - 1)
            if previous is not None and previous["type"] == "fs":
                path = previous
        if kind in {"fill-text", "stroke-text"}:
            text_objects.append((index, fitz.Rect(box)))
        elif kind == "stroke-path" and path is not None:
            pad = max((path["width"] or 0) / 2, 0.15)
            for item in path["items"]:
                if item[0] == "re":
                    x0, y0, x1, y1 = item[1]
                    edges = [(x0, y0, x1, y0), (x0, y1, x1, y1),
                             (x0, y0, x0, y1), (x1, y0, x1, y1)]
                    obstacles.extend((index, fitz.Rect(*edge) + (-pad, -pad, pad, pad))
                                     for edge in edges)
                elif item[0] == "l":
                    segment = fitz.Rect(item[1], item[2]).normalize()
                    obstacles.append((index, segment + (-pad, -pad, pad, pad)))
                else:
                    obstacles.append((index, fitz.Rect(box)))
                    break
        elif kind in {"fill-path", "stroke-path", "fill-image", "fill-shade"}:
            if (kind == "fill-path" and path is not None and path["fill_opacity"] == 1
                    and len(path["items"]) == 1 and path["items"][0][0] == "re"):
                surfaces.append((index, path["rect"]))
            elif kind == "fill-path" and path is not None and path["fill_opacity"] == 1:
                fills.append((index, path["rect"], path["fill"]))
            obstacles.append((index, fitz.Rect(box)))
    return obstacles, surfaces, fills, text_objects


def _local_graphics(page, first, graphics, fitz):
    obstacles, surfaces, fills, text_objects = graphics
    x, y = first.origin
    anchor = fitz.Point((x + first.box[2]) / 2, y - first.size * 0.3)
    paint = next((index for index, box in text_objects if box.contains(anchor)), -1)
    # A dark label already painted on a light, flat decorative shape can
    # spread over that shape. Keep other artwork and later paint as obstacles.
    light_underlay = {order for order, box, color in fills
                      if order < paint and box.contains(anchor) and color
                      and min(color) >= 0.75 and max(fitz.sRGB_to_pdf(first.color)) <= 0.35}
    # The last solid panel behind this text can safely contain the replacement.
    # Earlier graphics under that panel are covered, later borders still matter.
    for index, surface in reversed(surfaces):
        if index < paint and surface.contains(anchor):
            return surface & page.rect, [box for order, box in obstacles
                                         if order > index and order not in light_underlay]
    return page.rect, [box for order, box in obstacles if order not in light_underlay]


def _edited_line(glyphs, edits, *, include_prefix=False):
    """Rebuild the tail of one simple line, including mid-word selections."""
    first = glyphs[edits[0][0]]
    start = first.line if include_prefix or len(edits) > 1 else edits[0][0]
    end = edits[-1][1]
    last = end
    while last < len(glyphs) and glyphs[last].line == first.line and glyphs[last].char != "\n":
        last += 1
    run = [glyph for glyph in glyphs[start:last] if not glyph.char.isspace()]
    if any(glyph.size != first.size or glyph.color != first.color or glyph.face != first.face
           or abs(glyph.origin[1] - first.origin[1]) > 0.02 for glyph in run):
        return None
    if any(right.origin[0] <= left.origin[0] or (right.span != left.span
                                               and right.box[0] - left.box[2] > first.size * 0.75)
           for left, right in zip(run, run[1:])):
        return None
    cursor = start
    parts = []
    for left, right, alias in edits:
        parts.extend(("".join(glyph.char for glyph in glyphs[cursor:left]), alias))
        cursor = right
    parts.append("".join(glyph.char for glyph in glyphs[cursor:last]))
    text = "".join(parts).rstrip()
    if _needs_shaping(text) or not text.isprintable():
        return None
    return start, last, text


def _wrap_words(text, width, size, font):
    lines = []
    line = ""
    for word in text.split(" "):
        candidate = f"{line} {word}" if line else word
        if line and font.text_length(candidate, fontsize=size) > width:
            lines.append(line.rstrip())
            line = word
        else:
            line = candidate
    if line.strip():
        lines.append(line.rstrip())
    return lines


def _place_run(page, glyphs, start, end, text, graphics, placed, font, fitz, *, near=None, wrap_alias=False):
    first = glyphs[start]
    x, y = first.origin
    leading = first.size * 1.2
    near = near or _obstacles(glyphs, fitz)
    selected = range(start, end)
    region, obstacles = _local_graphics(page, first, graphics, fitz)

    def collisions(box):
        yield from near(box, selected)
        for group in (obstacles, placed):
            for item in group:
                if box.intersects(item):
                    yield item

    # Preserve a prefix directly before the reviewed range. Continuations
    # can start at the left edge of the same line's original text block.
    left = glyphs[first.line].origin[0]
    candidates = [[(text, x, y)]]
    # Arabic and Hebrew extraction can return the rightmost glyph first.
    # Anchor the Latin placeholder to that visual edge, respecting the
    # exact same obstacles and panel bounds as any other candidate.
    if unicodedata.bidirectional(first.char[0]) in {"R", "AL"}:
        old_right = max(g.box[2] for g in glyphs[start:end] if not g.char.isspace())
        candidates.insert(0, [(text, old_right - font.text_length(text, fontsize=first.size), y)])
    lane = fitz.Rect(x, y - first.size, region.x1, y + first.size * 0.25)
    right = min((box.x0 for box in collisions(lane)), default=lane.x1)
    if start == first.line:
        # Standalone labels can also grow leftward while keeping the same row.
        text_width = font.text_length(text, fontsize=first.size)
        shifted = max(region.x0, min(x, right - text_width - 0.5))
        old_right = max(glyph.box[2] for glyph in glyphs[start:end] if not glyph.char.isspace())
        right_aligned = min(x, old_right - text_width)
        for candidate_x in (right_aligned, shifted):
            if region.x0 <= candidate_x < x:
                candidates.append([(text, candidate_x, y)])
    first_line = _wrap_words(text, right - x - 1, first.size, font)
    if len(first_line) > 1:
        tail = _wrap_words(" ".join(first_line[1:]), region.x1 - left - 1, first.size, font)
        candidates.append([(first_line[0], x, y),
                           *((line, left, y + leading * i) for i, line in enumerate(tail, 1))])
    whole = _wrap_words(text, right - x - 1, first.size, font)
    if len(whole) > 1 and start == first.line and region != page.rect:
        # Move a wrapped label up within its panel if the original baseline
        # leaves too little room below it for the continuation.
        ink = [_ink_bounds(line, (x, y + leading * i), first.size, font, fitz)
               for i, line in enumerate(whole)]
        low = region.y0 + 1 - min(box.y0 for box in ink)
        high = region.y1 - 1 - max(box.y1 for box in ink)
        if low <= high:
            offset = min(max(0, low), high)
            candidates.append([(line, x, y + offset + leading * i) for i, line in enumerate(whole)])
    if wrap_alias and region != page.rect:
        # A long bracketed alias can occupy multiple lines within its cell.
        # Keep every character and break on underscores without adding ink.
        pieces = re.findall(r"[^_]+_?|_", text)
        if re.fullmatch(r"\[[^\s\[\]]+\]", text) and len(pieces) > 1:
            for left_edge in dict.fromkeys((x, min(x, region.x0 + 2))):
                width = region.x1 - left_edge - 1
                wrapped = []
                line = ""
                for piece in pieces:
                    if line and font.text_length(line + piece, fontsize=first.size) > width:
                        wrapped.append(line)
                        line = piece
                    else:
                        line += piece
                wrapped.append(line)
                if len(wrapped) > 1:
                    ink = [_ink_bounds(line, (left_edge, y + leading * i), first.size, font, fitz)
                           for i, line in enumerate(wrapped)]
                    low = region.y0 + 1 - min(box.y0 for box in ink)
                    high = region.y1 - 1 - max(box.y1 for box in ink)
                    if low <= high:
                        offset = min(max(0, low), high)
                        candidates.append([(line, left_edge, y + offset + leading * i)
                                           for i, line in enumerate(wrapped)])
    for baseline in (y + leading, y - leading * len(whole), y + 2 * leading,
                     y - leading * (len(whole) + 1)):
        candidates.append([(line, x, baseline + leading * i) for i, line in enumerate(whole)])
    for candidate in candidates:
        boxes = [_ink_bounds(line, (px, py), first.size, font, fitz)
                 for line, px, py in candidate]
        if any(not region.contains(box) or next(collisions(box), None) is not None
               for box in boxes):
            continue
        return candidate, boxes
    return None


def _needs_shaping(text):
    return any(ord(char) > 255 for char in text)


def _shaped_fragment(data, fitz):
    with fitz.open(stream=data, filetype="pdf") as document:
        if document.page_count != 1:
            _fail("A Unicode replacement is too long to fit in the page layout.")
        glyphs = _glyphs(document[0], fitz)
        boxes = [fitz.Rect(glyph.box) for glyph in glyphs if glyph.box and not glyph.char.isspace()]
        boxes.extend(fitz.Rect(box) for kind, box in document[0].get_bboxlog() if kind == "fill-text")
        if not boxes:
            _fail("A Unicode replacement has no visible glyphs.")
        bounds = fitz.Rect(boxes[0])
        for box in boxes[1:]:
            bounds |= box
        bounds += (-1, -1, 1, 1)
        if not document[0].rect.contains(bounds):
            _fail("A Unicode replacement extends beyond its verified text area.")
        return bounds, glyphs


def _edit_page(page, glyphs, edits, fitz, render_shaped, bbox_log):
    near = _obstacles(glyphs, fitz)
    # Glyphs, drawing bounds and redactions are expressed in unrotated
    # space. Keep page.rect in that space for placement as well.
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    builtin = {"Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique",
               "Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic",
               "Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"}
    fonts = {}

    def font_for(glyph):
        face = glyph.face if glyph.face in builtin else "Helvetica"
        if face not in fonts:
            fonts[face] = fitz.Font(face)
        return fonts[face]

    graphics = _reflow_graphics(page, fitz)
    # Removing an entire text object can renumber interleaved drawings.
    plain_text = all(kind == "fill-text" for kind, _ in bbox_log)
    planned = []
    placed = []
    removed = set()
    overflow = []
    shaped = []
    substituted = False

    def place(start, end, text):
        glyph = glyphs[start]
        result = _place_run(page, glyphs, start, end, text, graphics, placed, font_for(glyph), fitz, near=near)
        # Keep the font size. A regular-weight face can fit a tight label that
        # would otherwise leave its cell and move into an extension margin.
        if result is None and glyph.face == "Helvetica-Bold":
            regular = replace(glyph, face="Helvetica")
            result = _place_run(page, glyphs, start, end, text, graphics, placed, font_for(regular), fitz, near=near)
            if result is not None:
                glyph = regular
        if result is None:
            result = _place_run(page, glyphs, start, end, text, graphics, placed,
                                font_for(glyph), fitz, near=near, wrap_alias=True)
        return glyph, result

    by_line = {}
    for start, end, alias in edits:
        by_line.setdefault(glyphs[start].line, []).append((start, end, alias))

    for line_edits in by_line.values():
        combined = _edited_line(glyphs, line_edits) if glyphs[line_edits[0][0]].horizontal and all(
            alias for _, _, alias in line_edits) else None
        if combined is not None:
            start, end, text = combined
            first, placement = place(start, end, text)
            if placement is None and start != glyphs[start].line:
                full_line = _edited_line(glyphs, line_edits, include_prefix=True)
                if full_line is not None:
                    start, end, text = full_line
                    first, placement = place(start, end, text)
            marks = _isolated_marks(glyphs, [index for index in range(start, end)
                                             if not glyphs[index].char.isspace()], fitz, near, join_spaces=plain_text)
            if marks is not None and (placement is not None or len(line_edits) > 1
                                      or start < line_edits[0][0]):
                removed.update(range(start, end))
                if placement is None:
                    overflow.append((glyphs[start], text, marks))
                else:
                    lines, boxes = placement
                    planned.append((first, lines, marks))
                    placed.extend(boxes)
                continue
        for start, end, alias in line_edits:
            marks = _isolated_marks(glyphs, [index for index in range(start, end)
                                             if not glyphs[index].char.isspace()], fitz, near, join_spaces=plain_text)
            if marks is None:
                _fail("The approved letters could not be isolated from neighbouring text.", page.number)
            removed.update(range(start, end))
            if not alias:
                planned.append((glyphs[start], [], marks))
                continue
            if _needs_shaping(alias):
                shaped.append((glyphs[start], alias, marks))
                continue
            if not glyphs[start].horizontal:
                # A rotated baseline has no horizontal space we can assume
                # is clear. Use the existing, explicitly reported margin.
                overflow.append((glyphs[start], alias, marks))
                continue
            first, placement = place(start, end, alias)
            if placement is None:
                overflow.append((glyphs[start], alias, marks))
                continue
            lines, boxes = placement
            planned.append((first, lines, marks))
            placed.extend(boxes)

    shaped_placements = []
    if overflow or shaped:
        if page.cropbox != page.mediabox or page.rect.x0 or page.rect.y0:
            _fail("The page has a custom crop and no free space for full-size replacement text.", page.number)
        bottom = page.rect.y1 + 8
        for first, text, marks in overflow:
            # Extend this page downwards without changing the coordinates
            # of existing content. Keep the pseudonym intact at full size.
            text_lines = _wrap_words(text, page.rect.width - 16, first.size, font_for(first))
            lines = []
            for line in text_lines:
                bottom += first.size * 1.2
                lines.append((line, 8, bottom))
            # This margin has a white background regardless of the source panel.
            planned.append((replace(first, color=0), lines, marks))
            bottom += first.size * 0.4 + 4
        for first, text, marks in shaped:
            try:
                data = render_shaped(text)
            except ValueError:
                _fail("The PDF fonts could not shape and verify a Unicode replacement.", page.number)
            bounds, fragment_glyphs = _shaped_fragment(data, fitz)
            scale = first.size / 11
            destination = fitz.Rect(8, bottom, 8 + bounds.width * scale, bottom + bounds.height * scale)
            if destination.width > 14_000 or destination.y1 > 14_000:
                _fail("A Unicode replacement exceeds the available page area.", page.number)
            shaped_placements.append((data, bounds, fragment_glyphs, destination, scale))
            planned.append((first, [], marks))
            bottom = destination.y1 + 4
        media = page.mediabox
        media.y0 -= bottom - page.rect.y1
        latin_width = max((16 + font_for(first).text_length(word, fontsize=first.size)
                           for first, text, _ in overflow for word in text.split()), default=0)
        shaped_width = max((destination.x1 + 8 for _, _, _, destination, _ in shaped_placements), default=0)
        media.x1 = max(media.x1, media.x0 + max(latin_width, shaped_width))
        page.set_mediabox(media)

    displaced = bool(overflow or shaped)
    for _, _, marks in planned:
        for mark in marks:
            page.add_redact_annot(mark, fill=False, cross_out=False)
    # Text and images can share a page region. Preserve the pixels and drawings.
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)

    expected = _visible(glyph for index, glyph in enumerate(glyphs) if index not in removed)
    remaining = _visible(_glyphs(page, fitz))
    if not _same_positions(expected, remaining):
        _fail("Veil could not verify removal of the original glyphs and preservation of surrounding text.", page.number)

    # Replacing the first line of a plain text page should not move it
    # behind every later line in the content stream. Prepend only when
    # the removed non-space glyphs form a prefix and nothing could paint
    # over it. All other pages keep the established overlay behavior.
    prepend = (plain_text and bool(remaining) and bool(removed) and not displaced
               and all(g.char.isspace() or i in removed
                       for i, g in enumerate(glyphs[:max(removed) + 1])))
    insertions = [(first, text, x, y) for first, lines, _ in planned for text, x, y in lines]
    if prepend:
        insertions.reverse()
    for first, text, x, y in insertions:
        font = font_for(first)
        substituted |= glyphs[first.span].face != font.name
        if page.insert_text((x, y), text, fontname=font.name, fontsize=first.size,
                            color=fitz.sRGB_to_pdf(first.color), overlay=not prepend) != 1:
            _fail("Veil could not place a pseudonym on the page.", page.number)
    # Compare all additions in drawing order, excluding the verified
    # original glyphs. This also verifies punctuation adjoining an alias.
    expected = remaining
    added = []
    for glyph in _glyphs(page, fitz):
        if glyph.char.isspace():
            continue
        key = glyph.char, tuple(round(value, 2) for value in glyph.origin)
        if expected[key]:
            expected[key] -= 1
        else:
            added.append(glyph.char)
    written = "".join(char for _, lines, _ in planned for text, _, _ in lines
                      for char in text if not char.isspace())
    if "".join(added) != written or any(expected.values()):
        _fail("Veil could not verify the placed pseudonym.", page.number)
    if shaped_placements:
        expected = _visible(_glyphs(page, fitz))
        for data, bounds, fragment_glyphs, destination, scale in shaped_placements:
            with fitz.open(stream=data, filetype="pdf") as fragment:
                page.show_pdf_page(destination, fragment, 0, clip=bounds)
            expected.update(_visible(replace(glyph, origin=(
                destination.x0 + (glyph.origin[0] - bounds.x0) * scale,
                destination.y0 + (glyph.origin[1] - bounds.y0) * scale,
            )) for glyph in fragment_glyphs if glyph.origin))
        if not _same_positions(expected, _visible(_glyphs(page, fitz))):
            _fail("Veil could not verify the positioned Unicode glyphs.", page.number)
    if rotation:
        page.set_rotation(rotation)
    return displaced, substituted or bool(shaped)


class _PageGlyphs:
    """Keep only the last requested page's geometry for sorted selections."""

    def __init__(self, document, fitz):
        self.document = document
        self.fitz = fitz
        self.index = None
        self.current = None

    def __len__(self):
        return len(self.document)

    def __getitem__(self, index):
        if self.index != index:
            self.current = _glyphs(self.document[index], self.fitz)
            self.index = index
        return self.current


def _review_text(pages):
    parts = []
    size = 0
    for glyphs in pages:
        # Omit the synthetic newline at the end of a page.
        part = "".join(glyph.char for glyph in glyphs).removesuffix("\n")
        size += len(part.encode("utf-8")) + bool(parts and part)
        if size > MAX_TEXT_BYTES:
            _fail("The PDF review text exceeds the local document size limit.")
        parts.append(part)
    return "\n".join(filter(None, parts)), parts


# Redaction removes painted glyphs. Marked content properties may also
# contain the same value (Alt, E, ActualText or a named property list).
# Decline opaque property lists even if they are untagged at catalog level.
_DELIMITER = rb"[\x00\t\n\f\r ()<>\[\]{}/%]"
_PROPERTIES = re.compile(rb"(?:^|" + _DELIMITER + rb")(?:BDC|DP)(?=$|" + _DELIMITER + rb")")


def _check_alternate_content(page, checked):
    document = page.parent
    number = page.number + 1

    def reject():
        _fail(f"Page {number} may contain unreviewed alternate content.", code="unsupported_structure")

    def inspect_object(xref):
        if xref <= 0:
            reject()
        if xref in checked:
            return
        checked.add(xref)
        keys = document.xref_get_keys(xref)
        if any(key in keys for key in ("Alt", "ActualText", "E", "Metadata", "PieceInfo", "AF")):
            reject()
        if "Resources" in keys and document.xref_get_key(xref, "Resources/Properties")[0] != "null":
            reject()
        if document.xref_is_stream(xref) and _PROPERTIES.search(document.xref_stream(xref)):
            reject()

    inspect_object(page.xref)
    # Operators and their arguments can straddle content stream boundaries.
    if _PROPERTIES.search(page.read_contents()):
        reject()
    for xref, *_ in page.get_xobjects():
        inspect_object(xref)
    for image in page.get_images():
        xref = image[0]
        # Do not inflate image data. Images themselves are explicitly
        # outside text verification, including inline and vector content.
        if xref > 0 and any(document.xref_get_key(xref, key)[0] != "null"
                            for key in ("Alt", "ActualText", "Metadata", "AF")):
            reject()


def _layout_structure(document):
    import pymupdf as fitz
    blocked = ("AcroForm", "AF", "OCProperties", "StructTreeRoot", "Perms")
    if (document.is_repaired or document.is_encrypted or document.embfile_count()
            or any(document.xref_get_key(document.pdf_catalog(), key)[0] != "null" for key in blocked)):
        _fail("This PDF has repaired, protected, tagged, layered, or interactive content.", code="unsupported_structure")
    unreviewed = []
    removed_links = 0
    checked = set()
    for page in document:
        number = page.number + 1
        # Clipped text can be invisible to review but survive insert_pdf.
        media = page.mediabox
        cropped = bool(media.x0 or media.y0 or page.cropbox != media)
        _check_alternate_content(page, checked)
        trace = page.get_texttrace()
        visible = _glyphs(page, fitz, trace=trace)
        full = _glyphs(page, fitz, full=True, trace=trace)
        if _visible(visible) != _visible(full):
            _fail(f"Page {number} has text outside the review area.", code="hidden_text")
        if cropped:
            viewport = page.rect * page.derotation_matrix
            if any(glyph.box and not glyph.char.isspace()
                   and not viewport.contains(fitz.Rect(glyph.box)) for glyph in full) or any(
                       not chr(code).isspace() and not viewport.contains(fitz.Rect(box))
                       for span in trace for code, _, _, box in span["chars"]
                   ):
                _fail(f"Page {number} has partially cropped text.", code="hidden_text")
        if page.first_annot or page.first_widget:
            _fail(f"Page {number} contains annotations or form fields.", code="annotations_or_forms")
        if any(span["type"] == 3 or span["opacity"] == 0 for span in trace):
            _fail(f"Page {number} contains hidden text.", code="hidden_text")
        if not any(not glyph.char.isspace() for glyph in visible):
            unreviewed.append(number)
        removed_links += len(page.get_links())
    return unreviewed, removed_links


def review_pdf_layout(data, parsed):
    """Determine eligibility using the same structural rules as final export."""
    try:
        import pymupdf as fitz
    except (ImportError, OSError):
        return {**parsed, "pdf_layout_reason": "missing_runtime"}

    try:
        with layout_input(data, fitz) as (document, tagged, _):
            if len(document) != parsed["pages"]:
                return {**parsed, "pdf_layout_reason": "page_mismatch"}
            _layout_structure(document)
            text, _ = _review_text(_glyphs(page, fitz) for page in document)
    except DocumentError as error:
        if error.code == "ambiguous_glyph":
            return {**parsed, "pdf_layout_reason": "unsupported_structure",
                    "warnings": [*parsed.get("warnings", []), str(error)]}
        return {**parsed, "pdf_layout_reason": (error.code if error.code in {
            "unsupported_structure", "annotations_or_forms", "hidden_text",
        } else "could_not_inspect")}
    except MemoryError:
        raise
    except Exception:  # Optional layout inspection must not discard a valid text review.
        return {**parsed, "pdf_layout_reason": "could_not_inspect"}
    if not text.strip():
        return {**parsed, "pdf_layout_reason": "no_selectable_text"}
    if tagged:
        parsed = {**parsed, "warnings": [*parsed.get("warnings", []), TAG_WARNING]}
    return {**parsed, "text": text, "pdf_layout_export": True,
            "pdf_layout_limits": {"replacements": MAX_LAYOUT_REPLACEMENTS,
                                  "max_code_point": 0x10FFFF}}


def export_pdf_layout(data, source, replacements):
    try:
        import pymupdf as fitz
    except ImportError:
        _fail("Original-layout PDF export is unavailable in this runtime. Choose a fresh PDF.")
    if (not isinstance(source, str) or len(source.encode("utf-8")) > MAX_TEXT_BYTES
            or not isinstance(replacements, list) or not 1 <= len(replacements) <= MAX_LAYOUT_REPLACEMENTS):
        _fail("Process the original PDF before exporting its layout.")
    # Retain the existing PDF limits and support reviews made with the older parser.
    parsed = parse_snapshot(data, "document.pdf", include_pdf_pages=True)
    previous_heights = fitz.TOOLS.set_small_glyph_heights()
    fitz.TOOLS.set_small_glyph_heights(True)
    try:
        with layout_input(data, fitz) as (original, tagged, links), fitz.open() as output:
            unreviewed_pages, removed_links = _layout_structure(original)
            removed_links += links
            image_pages = [p.number + 1 for p in original if p.get_image_info()]
            # Copy page graphics into a fresh container without document metadata,
            # embedded files, outlines, or the original file's previous revisions.
            output.insert_pdf(original, links=False, annots=False, widgets=False)
            glyphs = _PageGlyphs(output, fitz)
            for index, page in enumerate(original):
                copied = output[index]
                if (copied.rect != page.rect or copied.cropbox != page.cropbox
                        or copied.mediabox != page.mediabox or copied.rotation != page.rotation):
                    _fail("Veil could not preserve the original page boxes and rotation.", index)
            layout_text, layout_pages = _review_text(glyphs[i] for i in range(len(output)))
            if source == layout_text:
                page_texts = layout_pages
            elif not tagged and source == parsed["text"]:
                page_texts = parsed["pdf_page_texts"]
            else:
                _fail("The reviewed text no longer matches the original PDF. Reimport it before reviewing.")
            edits = _placements(source, page_texts, glyphs, replacements, exact=source == layout_text)
            if sum(_needs_shaping(alias) for ranges in edits.values() for _, _, alias in ranges) > MAX_SHAPED_REPLACEMENTS:
                _fail("Too many replacements need Unicode shaping in the original layout.")
            from veil_engine.pdf_export import export_pdf

            render_shaped = lru_cache(maxsize=16)(export_pdf)
            expected = []
            rotations = []
            displaced_pages, graphics_pages, substituted_pages = [], [], []
            for index, page in enumerate(output):
                rotations.append(page.rotation)
                bbox_log = page.get_bboxlog()
                if any(kind in {"stroke-path", "fill-path", "fill-shade"} for kind, _ in bbox_log):
                    graphics_pages.append(index + 1)
                if index in edits:
                    displaced, substituted = _edit_page(page, glyphs[index], edits[index], fitz, render_shaped, bbox_log)
                    if displaced:
                        displaced_pages.append(index + 1)
                    if substituted:
                        substituted_pages.append(index + 1)
                expected.append(_visible(_glyphs(page, fitz)))
            result = output.tobytes(garbage=4, clean=True, deflate=True)
        if len(result) > MAX_FILE_BYTES:
            _fail("The exported PDF exceeds the local document size limit.")
        with fitz.open(stream=result, filetype="pdf") as reopened:
            if tagged:
                verify_untagged(reopened)
            if reopened.page_count != len(expected):
                _fail("Veil could not verify the saved PDF text.")
            independent = PdfReader(BytesIO(result), strict=True)
            if len(independent.pages) != len(expected):
                _fail("PDF readers disagree on the saved page count.")
            parts, size, limited = [], 0, False
            checked = set()
            for index, page in enumerate(reopened):
                _check_alternate_content(page, checked)
                if page.rotation != rotations[index] or any(
                        span["type"] == 3 or span["opacity"] == 0 for span in page.get_texttrace()):
                    _fail("The saved page rotation or text visibility changed.", index)
                actual = _glyphs(page, fitz)
                other = independent.pages[index].extract_text()
                if (Counter(c for c in other if not c.isspace()) !=
                        Counter(c for g in actual for c in g.char if not c.isspace())):
                    _fail("PDF readers disagree on the saved characters.", index)
                if (not _same_positions(expected[index], _visible(actual))
                        or not _same_positions(expected[index], _visible(_glyphs(page, fitz, full=True)))):
                    _fail("Veil could not verify the saved PDF text.")
                if not limited:
                    part = "".join(glyph.char for glyph in actual).removesuffix("\n")
                    size += len(part.encode("utf-8")) + 1
                    if size <= 1_500_000:
                        parts.append(part)
                    else:
                        limited = True
            if any(reopened.xref_get_key(page.xref, "Annots") not in {("null", "null"), ("array", "[]")}
                   for page in reopened):
                _fail("Veil could not verify removal of interactive elements.")
        expected_text = []
        cursor = 0
        for edit in replacements:
            expected_text.extend((source[cursor:edit["start"]], edit["replacement"]))
            cursor = edit["end"]
        expected_text.append(source[cursor:])
        extracted = "\n".join(filter(None, parts))
        exact_text_match = not limited and size <= MAX_TEXT_BYTES and extracted == "".join(expected_text)
        spacing_only = (not limited and not exact_text_match and
                        "".join(extracted.split()) == "".join("".join(expected_text).split()))
        return LayoutExport(result, unreviewed_pages, removed_links, extracted, limited, exact_text_match,
                            displaced_pages, [index + 1 for index in edits], image_pages, spacing_only, tagged, graphics_pages, substituted_pages)
    except (DocumentError, MemoryError):
        raise
    except Exception:
        _fail("Veil could not rewrite and verify this PDF layout.")
    finally:
        fitz.TOOLS.set_small_glyph_heights(bool(previous_heights))
