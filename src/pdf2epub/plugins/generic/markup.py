"""Turn the generic layout into unlinked chapters and navigation."""

from concurrent.futures import ThreadPoolExecutor
from html import escape

from ...mathematics import render_inline
from ...typography import body_family
from .binding import bind
from .continuations import connect
from .destinations import Destinations
from ...api import Compilation, LogicalDocument, Reference, Resource, Symbol

STYLE = b"""
body{line-height:1.5;margin:5%;font-family:serif}
img{max-width:100%;height:auto} pre{white-space:pre-wrap}
.sans{font-family:sans-serif}
.serif{font-family:serif}
.mono{font-family:monospace}
.linked-image{position:relative;display:block;max-width:100%;margin:auto}
.linked-image img{display:block;width:100%}
.linked-image a{position:absolute;display:block}
.linked-image a:focus{outline:2px solid currentColor}
.operator{font-size:1.25em;line-height:1;vertical-align:middle}
.math,.operator,math{font-family:"STIX Two Math","Cambria Math","STIXGeneral",serif}
.overline{text-decoration:overline}
.end-mark{float:right;margin-left:.5em;font-style:normal;font-family:serif}
"""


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


def inline(run, links, page, family="serif", allow_math=True):
    text = escape(run.text)
    if run.italic:
        text = f"<em>{text}</em>"
    if run.script:
        text = f"<{run.script}>{text}</{run.script}>"
    if any(word.styles or word.overlines or word.join_hyphen for _, word, _ in run.words):
        text = render_inline(run.words, family, allow_math)
    link = run.link
    if link and link.target.startswith("#p"):
        dest = link.target[1:]
        position = (int(dest[1:]), *link.position) if link.position else None
        links.append(Reference(pdf=dest, source_page=page, position=position))
        text = f'<a href="ref:">{text}</a>'
    elif link:
        text = f'<a href="{escape(link.target)}">{text}</a>'
    return run.prefix + text


def check_coverage(page, blocks, omitted=()):
    claimed = sorted([i for b in blocks for i in b.source.lines] + list(omitted))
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

    def crop(source):
        resolution, _ = tasks[source]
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
    parts = [inline(r, links, page.number, family, block.kind != "contents") for r in visible]
    text = "".join(parts)
    if block.end_mark:
        text += f'<span class="end-mark">{escape(block.end_mark)}</span>'
    tag = "h2" if block.kind == "heading" else "p"
    if block.kind == "contents":
        indent = max(0, int(block.role or 1) - 1)
        attrs += f' class="contents" style="margin-left:{indent}em"'
    return f"<{tag}{attrs}>{text}</{tag}>"


def compile_document(doc, raw, render, dpi, report, jobs=1):
    result = Compilation(
        doc.title, "urn:sha256:" + raw.digest, doc.language, (doc.author,) if doc.author else ()
    )
    family = body_family(raw.pages)
    result.style = STYLE if family == "serif" else STYLE.replace(b"font-family:serif", b"font-family:sans-serif", 1)
    destinations = Destinations(doc, raw)
    result.navigation.append(
        LogicalDocument.from_body("nav", toc(doc.outline, destinations), doc.title, doc.language)
    )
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
        runs = bind(page, blocks, report, destinations)
        for i, b in enumerate(blocks):
            attrs = destinations.attributes(result, n, i)
            body.append(block_markup(b, attrs, runs[i], links, images, page, family))
        document = result.add_document(
            LogicalDocument.from_body(key, "".join(body), doc.title, doc.language)
        )
        result.register_symbol(Symbol(key, key, key))
        refs = (
            a for a in document.root.getElementsByTagName("a") if a.getAttribute("href") == "ref:"
        )
        for node, ref in zip(refs, links, strict=True):
            result.add_reference(node, ref)
        report.records.append(dict(
            kind="layout", page=n, source_lines=len(page.lines), blocks=len(blocks), omitted=omitted,
            coverage=[dict(kind=b.kind, lines=b.source.lines, reason=b.role) for b in blocks],
        ))
    connect(result, raw, doc, report)
    return result
