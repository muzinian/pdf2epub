"""Turn the generic layout into unlinked chapters and navigation."""

from concurrent.futures import ThreadPoolExecutor
from html import escape

from ...mathematics import serialize_parts
from ...typography import body_family
from .binding import bind
from .continuations import connect, repair_wraps, vocabulary
from .destinations import Destinations
from ...api import Compilation, LogicalDocument, Reference, Resource, Source, Symbol

STYLE = b"""
body{line-height:1.5;margin:5%;font-family:"Latin Modern Roman","Times New Roman",serif}
img{max-width:100%;height:auto} pre{white-space:pre-wrap}
p{margin:.45em 0} p.indent:before{content:"";display:inline-block;width:1em}
.sans{font-family:"Latin Modern Sans","Helvetica Neue",Arial,sans-serif}
.small-caps{font-family:Arial,sans-serif;font-size:75%}
.serif{font-family:"Latin Modern Roman","Times New Roman",serif}
.mono{font-family:"Latin Modern Mono",Menlo,monospace}
.linked-image{position:relative;display:block;max-width:100%;margin:auto}
.linked-image img{display:block;width:100%}
.linked-image a{position:absolute;display:block}
.linked-image a:focus{outline:2px solid currentColor}
.operator{font-size:1.25em;line-height:1;vertical-align:middle}
.math,.operator,math{font-family:"STIX Two Math","Cambria Math","STIXGeneral",serif}
.overline{text-decoration:overline}
.end-mark{float:right;margin-left:.5em;font-style:normal;font-family:"Latin Modern Roman","Times New Roman",serif}
p.item,p.hanging{position:relative;padding-left:3.5em;text-indent:0}
.marker{position:absolute;left:0;top:0;width:3em;text-align:right;text-indent:0}
math,.math,.operator{text-indent:0;white-space:normal}
math{font-style:normal}
.math-italic{font-style:italic}
.expression,.equation{max-width:100%;overflow-x:auto;text-indent:0}
.expression{display:inline-block;vertical-align:middle;line-height:1.3}
.equation{display:block;margin:.6em auto}
.equation math{width:max-content;margin:auto}
.derivation{max-width:100%;overflow-x:auto;margin:.55em 0}
.derivation>div{display:table;margin:auto;border-spacing:.8em .3em}
.derivation p{display:table-row;white-space:nowrap}
.derivation p>span{display:table-cell;vertical-align:baseline}
.derivation .marker{position:static;width:auto}
img.inline-formula{vertical-align:middle;width:auto}
blockquote{margin:1em 6%}
blockquote.epigraph{text-align:right;margin:1em 6% 0}
p.attribution{text-align:right;margin:.15em 6% 1em}
aside.footnote{font-size:.85em;margin:1em 0 .4em;line-height:1.35}
aside.footnote p{margin:0}
"""


def stylesheet(family):
    if family == "sans":
        return STYLE.replace(b'"Latin Modern Roman","Times New Roman",serif',
                             b'"Latin Modern Sans","Helvetica Neue",Arial,sans-serif', 1)
    return STYLE


def toc(outline, destinations):
    root = []
    stack = [(0, root)]
    for level, n, title in outline:
        while len(stack) > 1 and stack[-1][0] >= level:
            stack.pop()
        children = []
        stack[-1][1].append((destinations.bookmark(n, title), title, children))
        stack.append((level, children))

    def branch(nodes):
        content = "".join(
            f'<li><a href="symbol:{n}">{escape(title)}</a>{branch(children)}</li>'
            for n, title, children in nodes
        )
        return f"<ol>{content}</ol>" if nodes else ""

    pages = "".join(
        f'<li><a href="symbol:p{n}">{escape(label)}</a></li>'
        for n, label in destinations.labels.items()
    )
    return ('<nav epub:type="toc">' + branch(root) + "</nav>"
            '<nav epub:type="page-list" hidden="hidden"><ol>' + pages + "</ol></nav>")


def inline(run, links, page, family="serif", images=None):
    crop = run.words[0][1].inline_crop if run.words else None
    if crop:
        src = images[Source(page, crop)]
        word = run.words[0][1]
        size = min(5, (crop.bottom-crop.top)/word.size) if word.size else 1
        return (run.prefix + f'<img class="inline-formula" src="{src}" '
                f'alt="{escape(word.crop_alt or run.text)}" style="height:{size:g}em"/>')
    text = escape(run.text)
    if run.italic:
        text = f"<em>{text}</em>"
    if run.script:
        text = f"<{run.script}>{text}</{run.script}>"
    if run.parts:
        text = serialize_parts(run.parts, family)
    link = run.link
    if link and link.target.startswith("#p"):
        dest = link.target[1:]
        position = (int(dest[1:]), *link.position) if link.position else None
        links.append(Reference(pdf=dest, source_page=page, position=position))
        text = f'<a href="ref:">{text}</a>'
    elif link:
        text = f'<a href="{escape(link.target)}">{text}</a>'
    return run.prefix + text


def original_lines(page, block):
    ids = block.source.lines
    return ids + tuple(i for i, line in enumerate(page.lines) if line.absorbed_by in ids)


def check_coverage(page, blocks, omitted=()):
    claimed = sorted([i for b in blocks for i in original_lines(page, b)] + list(omitted))
    if claimed != list(range(len(page.lines))):
        raise ValueError(f"Page {page.number}: inconsistent line coverage")
    for b in blocks:
        if b.kind == "image":
            continue
        expected = "".join(page.lines[i].text for i in b.source.lines)
        actual = b.text
        if b.kind == "code":
            actual = "".join(f.text for f in b.fragments)
        if b.kind == "table":
            actual = "".join(v for row in b.cells for v in row)
        if "".join(expected.split()) != "".join(actual.split()):
            raise ValueError(f"Page {page.number}: inconsistent fragment coverage")


def render_images(doc, raw, result, render, dpi, jobs, report):
    tasks = {}
    for page in raw.pages:
        for group in doc.pages[page.number]:
            for block in group.leaves():
                if block.kind == "image" and block.crop_source not in tasks:
                    tasks[block.crop_source] = dpi(block.crop_source)
                if block.kind in ("paragraph", "heading", "footnote", "contents"):
                    for i in block.source.lines:
                        for word in page.lines[i].fragments:
                            if word.inline_crop:
                                source = Source(page.number, word.inline_crop)
                                tasks[source] = dpi(source)

    def crop(source):
        resolution, _ = tasks[source]
        box = source.box
        bounds = next(p.bounds for p in raw.pages if p.number == source.page)
        if not (bounds.left <= box.left < box.right <= bounds.right
                and bounds.top <= box.top < box.bottom <= bounds.bottom):
            raise ValueError(f"Page {source.page}: crop outside source")
        return render(source.page, source.box, resolution)

    images = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for source, data in zip(tasks, pool.map(crop, tasks), strict=True):
            resolution, rule = tasks[source]
            images[source] = result.add_resource(Resource(f"i{len(images) + 1}", data))
            report.records.append(dict(
                page=source.page, kind="image", dpi=resolution, rule=rule,
                rotation=raw.pages[source.page-1].rotation, bounds=vars(source.box),
            ))
    return images


def image_hit(run, crop, page, links):
    link = run.link
    rect = link.box
    dx, dy = crop.right-crop.left, crop.bottom-crop.top
    style = (f"left:{100*(rect.left-crop.left)/dx:.4f}%;top:{100*(rect.top-crop.top)/dy:.4f}%;"
             f"width:{100*(rect.right-rect.left)/dx:.4f}%;height:{100*(rect.bottom-rect.top)/dy:.4f}%")
    label = " ".join(w.text for line in page.lines for w in line.fragments
                     if rect.overlaps(w.box)) or link.target
    target = link.target
    if target.startswith("#p"):
        dest = target[1:]
        pos = (int(dest[1:]), *link.position) if link.position else None
        links.append(Reference(pdf=dest, source_page=page.number, position=pos))
        target = "ref:"
    return f'<a href="{escape(target)}" style="{style}" aria-label="{escape(label)}"></a>'


def block_markup(block, attrs, runs, links, images, page, family="serif"):
    if block.kind == "image":
        source = block.crop_source
        width = 100 * (source.box.right - source.box.left) / page.bounds.right
        if runs:
            hits = "".join(image_hit(run, source.box, page, links) for run in runs)
            return (f'<figure{attrs}><span class="linked-image" style="width:{width:.2f}%">'
                    f'<img src="{images[source]}" alt="Page {page.number}"/>{hits}</span></figure>')
        return (f'<figure{attrs}><img src="{images[source]}" alt="Page {page.number}" '
                f'style="width:{width:.2f}%"/></figure>')
    if block.kind == "table":
        headings = "".join(f'<th scope="col">{escape(v)}</th>' for v in block.cells[0])
        rows = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in row) + "</tr>"
                       for row in block.cells[1:])
        return f"<table{attrs}><thead><tr>{headings}</tr></thead><tbody>{rows}</tbody></table>"
    if block.kind == "code":
        code = "\n".join(escape(f.text) for f in block.fragments)
        return f"<pre{attrs}><code>{code}</code></pre>"
    actual = "".join(r.text for r in runs)
    if "".join(actual.split()) != "".join(block.text.split()):
        raise ValueError(f"Page {page.number}: lost text during link binding")
    # Check all original fragments above, but display only the title of confirmed entries.
    visible = [r for r in runs if not r.label]
    if block.end_mark and visible and visible[-1].text == block.end_mark and not visible[-1].link:
        visible.pop()
    parts = [inline(r, links, page.number, family, images) for r in visible]
    if (block.role in ("item", "hanging") and len(parts) > 1
            and runs[0].text == block.text.split(maxsplit=1)[0]):
        parts[0] = '<span class="marker">' + parts[0] + '</span>'
    text = "".join(parts)
    if block.end_mark:
        text += f'<span class="end-mark">{escape(block.end_mark)}</span>'
    if block.kind == "footnote":
        return (f'<aside{attrs} class="footnote" epub:type="footnote" role="doc-footnote">'
                f'<p>{text}</p></aside>')
    if block.role in ("epigraph", "inset"):
        return f'<blockquote{attrs} class="{block.role}"><p>{text}</p></blockquote>'
    tag = "h2" if block.kind == "heading" else "p"
    if block.kind == "contents":
        indent = max(0, int(block.role or 1) - 1)
        attrs += f' class="contents" style="margin-left:{indent}em"'
    elif block.role in ("item", "hanging", "indent", "attribution"):
        attrs += f' class="{block.role}"'
    return f"<{tag}{attrs}>{text}</{tag}>"


def note_references(document, result, destinations, page):
    """Backlinks are generated navigation, separate from original PDF annotations."""
    notes = {node.getAttribute("id"): node for node in document.root.getElementsByTagName("aside")}
    if not notes:
        return
    for node in document.root.getElementsByTagName("a"):
        ref = result.references.get(node)
        if (not ref or ref.position not in destinations.notes or ref.position[0] != page
                or not node.getElementsByTagName("sup")):
            continue
        key = destinations.anchor(page, destinations.notes[ref.position])
        if key not in notes:
            continue
        node.setAttribute("epub:type", "noteref")
        node.setAttribute("role", "doc-noteref")
        note = notes.pop(key)
        marker = note.getElementsByTagName("sup")[0]
        if marker.parentNode.tagName == "a":
            continue
        anchor = f"ref-{key}"
        node.setAttribute("id", anchor)
        result.register_symbol(Symbol(anchor, document.id, anchor))
        back = node.ownerDocument.createElementNS(node.namespaceURI, "a")
        back.setAttribute("href", "symbol:" + anchor)
        back.setAttribute("role", "doc-backlink")
        marker.parentNode.replaceChild(back, marker)
        back.appendChild(marker)


def step_parts(p, numbered):
    """Match only a formula followed by a parenthesized justification."""
    if not p or p.nodeName != "p" or p.getAttribute("class") != ("item" if numbered else ""):
        return
    children = [c for c in p.childNodes if c.nodeType != c.TEXT_NODE or c.data.strip()]
    if numbered:
        if not children or children[0].nodeName != "span" or children[0].getAttribute("class") != "marker":
            return
        children.pop(0)
    if len(children) < 2 or children[0].nodeName != "math":
        return
    last = children[-1]
    while last.nodeName in ("a", "span", "em") and last.lastChild:
        last = last.lastChild
    if (children[1].nodeType != p.TEXT_NODE or not children[1].data.lstrip().startswith("(")
            or last.nodeType != p.TEXT_NODE or not last.data.rstrip().endswith(")")):
        return
    math = children[0]
    for index, node in enumerate(math.firstChild.childNodes):
        if node.nodeName == "mo" and node.firstChild and node.firstChild.nodeValue == "=":
            if bool(index) == numbered:
                return math, list(math.firstChild.childNodes[:index])
            return


def align_derivations(document):
    """Keep math intact and move the actual explanation nodes, including anchors."""
    root = document.root
    doc = root.ownerDocument

    def element(name, style=""):
        node = doc.createElementNS(root.namespaceURI, name)
        if style:
            node.setAttribute("class", style)
        return node

    for first in list(root.getElementsByTagName("p")):
        if first.parentNode.nodeName != "body" or not (start := step_parts(first, True)):
            continue
        math, lhs = start
        steps = [(first, math)]
        p = first.nextSibling
        while match := step_parts(p, False):
            steps.append((p, match[0]))
            p = p.nextSibling
        if len(steps)<2:
            continue
        wrapper = element("div", "derivation")
        grid = element("div")
        wrapper.appendChild(grid)
        first.parentNode.insertBefore(wrapper, first)
        for p, math in steps:
            grid.appendChild(p)
            if p is not first:
                # Match the width of the real left side even at a different font size.
                phantom = doc.createElementNS(math.namespaceURI, "mphantom")
                phantom.setAttribute("aria-hidden", "true")
                for node in lhs:
                    phantom.appendChild(node.cloneNode(True))
                math.firstChild.insertBefore(phantom, math.firstChild.firstChild)
                p.insertBefore(element("span", "marker"), math)
            reason = element("span", "reason")
            while math.nextSibling:
                reason.appendChild(math.nextSibling)
            cell = element("span", "step-formula")
            p.replaceChild(cell, math)
            cell.appendChild(math)
            p.appendChild(reason)


def layout_math(document):
    """Contain wide expressions without splitting script or operator groups."""
    for node in document.root.getElementsByTagName("math"):
        parent = node.parentNode
        if parent.getAttribute("class") == "step-formula":
            continue
        doc = node.ownerDocument
        trailing = node.nextSibling
        tail = trailing
        while tail and tail.nodeName in ("span", "em") and len(tail.childNodes) == 1:
            tail = tail.firstChild
        standalone = (parent.nodeName == "p" and not parent.hasAttribute("class")
                      and parent.parentNode.nodeName == "body" and node is parent.firstChild
                      and (not trailing or (trailing is parent.lastChild
                           and tail.nodeType == tail.TEXT_NODE
                           and tail.data.strip() in (".", ",", ";"))))
        if standalone:
            node.setAttribute("display", "block")
            if trailing:
                punctuation = doc.createElementNS(node.namespaceURI, "mo")
                parent.removeChild(trailing)
                punctuation.appendChild(doc.createTextNode(tail.data.strip()))
                node.firstChild.appendChild(punctuation)
                node.setAttribute("alttext", node.getAttribute("alttext")+tail.data.strip())
        # A scrolling inline-block can reserve WebKit's maximum delimiter
        # width and clip accents. Let short expressions use native inline math.
        elif len(node.getAttribute("alttext")) <= 20 and len(node.firstChild.childNodes) <= 14:
            continue
        wrapper = doc.createElementNS(parent.namespaceURI, "span")
        wrapper.setAttribute("class", "equation" if standalone else "expression")
        parent.replaceChild(wrapper,node)
        wrapper.appendChild(node)


def compile_document(doc, raw, render, dpi, report, jobs=1, *, math=True, choices=None, math_regions=None):
    result = Compilation(
        doc.title, "urn:sha256:" + raw.digest, doc.language, (doc.author,) if doc.author else ()
    )
    family = body_family(raw.pages)
    result.style = stylesheet(family)
    destinations = Destinations(doc, raw)
    result.navigation.append(
        LogicalDocument.from_body("nav", toc(doc.outline, destinations), doc.title, doc.language)
    )
    lexicon = vocabulary(raw)
    images = render_images(doc, raw, result, render, dpi, jobs, report)
    for page in raw.pages:
        n = page.number
        key = f"p{n}"
        label = escape(doc.labels[n])
        body = [
            f'<span epub:type="pagebreak" role="doc-pagebreak" id="{key}" '
            f'title="{label}" aria-label="{label}"></span>'
        ]
        links = []
        blocks = [b for parent in doc.pages[n] for b in parent.leaves()]
        omitted = doc.omitted_lines.get(n, ())
        check_coverage(page, blocks, omitted)
        page = repair_wraps(page, blocks, lexicon, report)
        runs = bind(page, blocks, report, destinations, math=choices[n].math if choices else math,
                    eligible=(math_regions or {}).get(n))
        for i, b in enumerate(blocks):
            attrs = destinations.attributes(result, n, i)
            body.append(block_markup(b, attrs, runs[i], links, images, page, family))
        document = result.add_document(
            LogicalDocument.from_body(key, "".join(body), doc.title, doc.language)
        )
        align_derivations(document)
        layout_math(document)
        result.register_symbol(Symbol(key, key, key))
        refs = (
            a for a in document.root.getElementsByTagName("a") if a.getAttribute("href") == "ref:"
        )
        for node, ref in zip(refs, links, strict=True):
            result.add_reference(node, ref)
        note_references(document, result, destinations, n)
        report.records.append(dict(
            kind="layout", page=n, source_lines=len(page.lines), blocks=len(blocks), omitted=omitted,
            coverage=[dict(kind=b.kind, lines=original_lines(page, b), reason=b.role) for b in blocks],
        ))
    connect(result, raw, doc, report, lexicon)
    return result
