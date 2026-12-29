"""Turn the generic layout into unlinked chapters and navigation."""

from html import escape

from .binding import bind
from .continuations import connect
from .destinations import Destinations
from ...api import Compilation, LogicalDocument, Reference, Resource, Symbol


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

    return '<nav epub:type="toc">' + branch(root) + "</nav>"


def inline(run, links, page):
    text = escape(run.text)
    if run.script:
        text = f"<{run.script}>{text}</{run.script}>"
    link = run.link
    if link and link.target.startswith("#p"):
        dest = link.target[1:]
        position = (int(dest[1:]), *link.position) if link.position else None
        links.append(Reference(pdf=dest, source_page=page, position=position))
        text = f'<a href="ref:">{text}</a>'
    elif link:
        text = f'<a href="{escape(link.target)}">{text}</a>'
    if run.label:
        text = f'<span class="printed-page">{text}</span>'
    return run.prefix + text


def check_coverage(page, blocks):
    claimed = sorted(i for b in blocks for i in b.source.lines)
    if claimed != list(range(len(page.lines))):
        raise ValueError(f"Page {page.number}: inconsistent line coverage")
    for b in blocks:
        if b.kind in ("image", "code"):
            continue
        expected = "".join(page.lines[i].text for i in b.source.lines)
        if "".join(expected.split()) != "".join(b.text.split()):
            raise ValueError(f"Page {page.number}: inconsistent fragment coverage")


def compile_document(doc, raw, render, dpi, report):
    result = Compilation(
        doc.title, "urn:sha256:" + raw.digest, doc.language, (doc.author,) if doc.author else ()
    )
    destinations = Destinations(doc, raw)
    result.navigation.append(
        LogicalDocument.from_body("nav", toc(doc.outline, destinations), doc.title, doc.language)
    )
    images = {}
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
        check_coverage(page, blocks)
        runs = bind(page, blocks, report)
        for i, b in enumerate(blocks):
            attrs = destinations.attributes(result, n, i)
            source = b.source
            if b.kind == "image":
                if source not in images:
                    resolution, rule = dpi(source)
                    data = render(n, source.box, resolution)
                    images[source] = result.add_resource(Resource(f"i{len(images) + 1}", data))
                    report.records.append(
                        dict(page=n, kind="image", dpi=resolution, rule=rule, rotation=page.rotation, bounds=vars(source.box))
                    )
                width = 100 * (source.box.right - source.box.left) / page.bounds.right
                body.append(
                    f'<figure{attrs}><img src="{images[source]}" alt="Page {n}" style="width:{width:.2f}%"/></figure>'
                )
                continue
            if b.kind == "code":
                body.append(
                    f"<pre{attrs}><code>" + "\n".join(escape(f.text) for f in b.fragments) + "</code></pre>"
                )
                continue
            text = "".join(inline(r, links, n) for r in runs[i])
            tag = "h2" if b.kind == "heading" else "p"
            if b.kind == "contents":
                indent = max(0, int(b.role or 1) - 1)
                attrs += f' class="contents" style="margin-left:{indent}em"'
            body.append(f"<{tag}{attrs}>{text}</{tag}>")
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
            kind="layout", page=n, source_lines=len(page.lines), blocks=len(blocks),
            coverage=[dict(kind=b.kind, lines=b.source.lines, reason=b.role) for b in blocks],
        ))
    connect(result, raw, doc, report)
    return result
