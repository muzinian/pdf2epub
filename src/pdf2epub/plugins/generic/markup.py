"""Turn the generic layout into unlinked chapters and navigation."""

from html import escape

from ...api import Compilation, LogicalDocument, Reference, Resource, Symbol


def toc(outline):
    root = []
    stack = [(0, root)]
    for level, n, title in outline:
        while len(stack) > 1 and stack[-1][0] >= level:
            stack.pop()
        children = []
        stack[-1][1].append((n, title, children))
        stack.append((level, children))

    def branch(nodes):
        content = "".join(
            f'<li><a href="symbol:p{n}">{escape(title)}</a>{branch(children)}</li>'
            for n, title, children in nodes
        )
        return f"<ol>{content}</ol>" if nodes else ""

    return '<nav epub:type="toc">' + branch(root) + "</nav>"


def compile_document(doc, raw, render, dpi, report):
    result = Compilation(
        doc.title, "urn:sha256:" + raw.digest, doc.language, (doc.author,) if doc.author else ()
    )
    result.navigation.append(
        LogicalDocument.from_body("nav", toc(doc.outline), doc.title, doc.language)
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
        claimed = sorted(i for b in blocks for i in b.source.lines)
        if claimed != list(range(len(page.lines))):
            raise ValueError(f"Page {n}: inconsistent line coverage")
        for i, b in enumerate(blocks):
            source = b.source
            if b.kind == "image":
                if source not in images:
                    resolution, rule = dpi(source)
                    data = render(n, source.box, resolution)
                    images[source] = result.add_resource(Resource(f"i{len(images) + 1}", data))
                    report.records.append(
                        dict(page=n, kind="image", dpi=resolution, rule=rule, bounds=vars(source.box))
                    )
                width = 100 * (source.box.right - source.box.left) / page.bounds.right
                body.append(
                    f'<figure><img src="{images[source]}" alt="Page {n}" style="width:{width:.2f}%"/></figure>'
                )
                continue
            if b.kind == "code":
                body.append(
                    "<pre><code>" + "\n".join(escape(f.text) for f in b.fragments) + "</code></pre>"
                )
                continue
            text = escape(b.text)
            if b.target:
                if b.target.startswith("#p"):
                    dest = b.target[1:]
                    point = next(
                        (
                            annotation.position
                            for annotation in page.links
                            if annotation.target == b.target and annotation.box.overlaps(source.box)
                        ),
                        None,
                    )
                    links.append(
                        Reference(
                            pdf=dest,
                            source_page=n,
                            position=(int(dest[1:]), *point) if point else None,
                        )
                    )
                    text = f'<a href="ref:">{text}</a>'
                else:
                    text = f'<a href="{escape(b.target)}">{text}</a>'
            tag = "h2" if b.kind == "heading" else "p"
            body.append(f"<{tag}>{text}</{tag}>")
        document = result.add_document(
            LogicalDocument.from_body(key, "".join(body), doc.title, doc.language)
        )
        result.register_symbol(Symbol(key, key, key))
        refs = (
            a for a in document.root.getElementsByTagName("a") if a.getAttribute("href") == "ref:"
        )
        for node, ref in zip(refs, links, strict=True):
            result.add_reference(node, ref)
        report.records.append(dict(page=n, source_lines=len(page.lines), blocks=len(blocks)))
    return result
